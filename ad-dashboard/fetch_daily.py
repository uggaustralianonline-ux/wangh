#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按天拉取领星广告活动报告核心指标 -> data/daily/YYYY-MM-DD.json

数据源/口径与 data/snapshots/YYYY-MM-DD.json 完全相同：
  LingXing-MCP action: ad_campaign_report
  rule_uid=10890521, profile_ids=["415169050384855"]
注意 report_date 必须是 "YYYY-MM-DD - YYYY-MM-DD" 区间串，单日首尾日期相同
（裸 "YYYY-MM-DD" 会被接口以时间格式错误拒绝）。

特性：
- 增量：data/daily/YYYY-MM-DD.json 已存在且 complete=true、逐日对账通过则跳过；
  不完整文件会自动重拉（自愈）；--force 强制重拉区间内全部日期。
- 分页：length=1000，首页首行可能是店铺汇总行（campaign_id 为空），每页都可能出现，
  只保留第一次出现的汇总行；直到活动行数达到 recordsFiltered。
- 每日文件只存核心字段（非全 149 列），并做 summary 行 vs 活动行求和对账。
- 全部日期跑完后重建 index.json（含 7/14/30 天窗口直接求和），
  若存在锚点快照 data/snapshots/<end>.json，额外做 30 天合计 vs 快照对账。

用法（cwd 必须为本文件所在目录）：
  python fetch_daily.py
  python fetch_daily.py --start 2026-12-01 --end 2026-12-30
  python fetch_daily.py --force --start 2026-12-30 --end 2026-12-30
  python fetch_daily.py --rebuild-index
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import datetime as dt
from pathlib import Path

import requests

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
DAILY_DIR = ROOT / "data" / "daily"
SNAPSHOT_DIR = ROOT / "data" / "snapshots"
INDEX_PATH = DAILY_DIR / "index.json"

MCP_URL = "https://openmcp.lingxing.com/mcp-servers/lingxing-mcp"
PROFILE_ID = "415169050384855"
OWNER_UID = 10890521
OWNER_NAME = "AI推广"
STORE = "B-US"
TIMEZONE = "Asia/Shanghai"
PAGE_LENGTH = 1000
PAGE_SAFETY_CAP = 20
DAY_PAUSE_SECONDS = 0.3

# 活动行保留的核心字段（日期由文件级 date 承担，不落在每行）
ROW_FIELDS = [
    "campaign_id", "name", "portfolio_id", "portfolio_name",
    "sponsored_type", "state", "budget",
    "spends", "sales", "orders", "clicks", "impressions", "ad_units",
]
# 汇总行额外保留的派生指标（接口返回值，仅用于展示/对账参考）
SUMMARY_EXTRA_FIELDS = [
    "acos", "roas", "ctr", "cpc", "cvr", "cpa",
    "direct_acos", "direct_sales", "direct_orders",
]
METRIC_FIELDS = ["spends", "sales", "orders", "clicks", "impressions", "ad_units"]

CST = dt.timezone(dt.timedelta(hours=8))


# ---------- MCP ----------

def load_mcp_key() -> str:
    key = os.environ.get("LINGXING_MCP_KEY", "").strip()
    if key:
        return key
    mcp_json = Path(os.environ.get("APPDATA", "")) / "Trae CN" / "User" / "mcp.json"
    data = json.loads(mcp_json.read_text(encoding="utf-8"))
    return data["mcpServers"]["LingXing-MCP"]["headers"]["X-Mcp-Key"]


class LingXingClient:
    def __init__(self, key: str):
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "X-Mcp-Key": key,
        }
        self._id = 0

    def _rpc(self, method: str, params: dict | None = None, retries: int = 3):
        last = None
        for attempt in range(retries):
            self._id += 1
            body = {"jsonrpc": "2.0", "id": self._id, "method": method}
            if params is not None:
                body["params"] = params
            try:
                resp = requests.post(MCP_URL, headers=self.headers, json=body, timeout=180)
                resp.raise_for_status()
                payload = resp.json()
                if "error" in payload:
                    raise RuntimeError(payload["error"])
                return payload.get("result")
            except Exception as exc:  # noqa: BLE001 - 重试后抛出
                last = exc
                print(f"    [retry {attempt + 1}/{retries}] {type(exc).__name__}: {str(exc)[:160]}")
                time.sleep(2 * (attempt + 1))
        raise last  # type: ignore[misc]

    def call_action(self, tool_id: str, params: dict, tag: str) -> dict:
        result = self._rpc("tools/call", {
            "name": "action",
            "arguments": {"toolId": tool_id, "params": params},
        })
        texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        if not texts:
            raise RuntimeError(f"{tag}: MCP 响应无 text 内容: {result}")
        inner = json.loads(texts[0])
        if inner.get("success") is not True or inner.get("code") != 1:
            raise RuntimeError(f"{tag}: 业务错误: {json.dumps(inner, ensure_ascii=False)[:400]}")
        return inner


# ---------- helpers ----------

def num(value) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def now_iso() -> str:
    return dt.datetime.now(CST).replace(microsecond=0).isoformat()


def daterange(start: dt.date, end: dt.date):
    cur = start
    while cur <= end:
        yield cur
        cur += dt.timedelta(days=1)


def reconcile_summary(summary: dict | None, rows: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for field in METRIC_FIELDS:
        a = num((summary or {}).get(field))
        b = sum(num(r.get(field)) for r in rows)
        diff = round(a - b, 2)
        ok = abs(diff) <= max(1.0, abs(a) * 0.002)
        out[field] = {"summary": round(a, 2), "sum_rows": round(b, 2), "diff": diff, "ok": ok}
    return out


def window_totals(docs: list[dict], start: str, end: str) -> dict:
    """从日文件活动行直接求和（页面端汇总的 Python 对照基准）。"""
    totals = {k: 0.0 for k in METRIC_FIELDS}
    days = 0
    row_count = 0
    campaign_ids: set[str] = set()
    for doc in docs:
        if not (start <= doc["date"] <= end):
            continue
        days += 1
        for row in doc.get("rows", []):
            row_count += 1
            if row.get("campaign_id"):
                campaign_ids.add(row["campaign_id"])
            for k in METRIC_FIELDS:
                totals[k] += num(row.get(k))
    spends = totals["spends"]
    sales = totals["sales"]
    clicks = totals["clicks"]
    impressions = totals["impressions"]
    orders = totals["orders"]
    return {
        "start": start,
        "end": end,
        "days": days,
        "row_count": row_count,
        "campaign_count_distinct": len(campaign_ids),
        "spends": round(spends, 2),
        "sales": round(sales, 2),
        "orders": int(round(orders)),
        "clicks": int(round(clicks)),
        "impressions": int(round(impressions)),
        "ad_units": int(round(totals["ad_units"])),
        "acos": round(spends / sales * 100, 2) if sales > 0 else 0.0,
        "roas": round(sales / spends, 2) if spends > 0 else 0.0,
        "ctr": round(clicks / impressions * 100, 2) if impressions > 0 else 0.0,
        "cpc": round(spends / clicks, 2) if clicks > 0 else 0.0,
        "cvr": round(orders / clicks * 100, 2) if clicks > 0 else 0.0,
        "cpa": round(spends / orders, 2) if orders > 0 else 0.0,
    }


# ---------- fetch ----------

def fetch_day(client: LingXingClient, day: dt.date, force: bool) -> tuple[str, dict]:
    iso = day.isoformat()
    path = DAILY_DIR / f"{iso}.json"

    if path.exists() and not force:
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("complete") and all(
                v.get("ok") for v in existing.get("reconciliation", {}).values()
            ):
                return "skipped", existing
        except (json.JSONDecodeError, OSError):
            pass  # 文件损坏则重拉

    date_param = f"{iso} - {iso}"
    campaigns: list[dict] = []
    summary: dict | None = None
    records_filtered = None
    page = 1
    while True:
        params = {
            "report_date": date_param,
            "profile_ids": [PROFILE_ID],
            "rule_uid": [OWNER_UID],
            "page": page,
            "length": PAGE_LENGTH,
            "sort_field": "spends",
            "sort_type": "desc",
        }
        inner = client.call_action("ad_campaign_report", params, f"daily_{iso}_p{page}")
        data = inner["data"]
        records_filtered = data.get("recordsFiltered")
        rows = data.get("data", []) or []
        n_id = 0
        for row in rows:
            cid = row.get("campaign_id")
            if cid in (None, "", "null"):
                if summary is None:
                    summary = row
            else:
                campaigns.append(row)
                n_id += 1
        print(f"  {iso} page {page}: rows={len(rows)} campaign_rows={n_id} "
              f"accumulated={len(campaigns)} recordsFiltered={records_filtered}")
        if records_filtered is not None and len(campaigns) >= records_filtered:
            break
        if not rows or n_id == 0:
            break
        page += 1
        if page > PAGE_SAFETY_CAP:
            raise RuntimeError(f"{iso}: 分页超过安全上限 {PAGE_SAFETY_CAP}")

    ids = [c.get("campaign_id") for c in campaigns]
    if len(ids) != len(set(ids)):
        raise RuntimeError(f"{iso}: 跨页出现重复 campaign_id")
    if summary is None:
        raise RuntimeError(f"{iso}: 未找到汇总行")
    if records_filtered != len(campaigns):
        raise RuntimeError(f"{iso}: 活动行数 {len(campaigns)} != recordsFiltered {records_filtered}")

    reconciliation = reconcile_summary(summary, campaigns)
    bad = [k for k, v in reconciliation.items() if not v["ok"]]
    if bad:
        raise RuntimeError(f"{iso}: 汇总对账失败字段 {bad}: "
                           + json.dumps({k: reconciliation[k] for k in bad}, ensure_ascii=False))

    doc = {
        "date": iso,
        "fetched_at": now_iso(),
        "source": "LingXing-MCP ad_campaign_report",
        "timezone": TIMEZONE,
        "store": STORE,
        "profile_id": PROFILE_ID,
        "owner_uid": OWNER_UID,
        "owner_name": OWNER_NAME,
        "report_date": date_param,
        "records_filtered": records_filtered,
        "campaign_rows": len(campaigns),
        "summary": {k: summary.get(k) for k in (METRIC_FIELDS + SUMMARY_EXTRA_FIELDS)
                    if k in summary},
        "rows": [{k: c.get(k) for k in ROW_FIELDS} for c in campaigns],
        "reconciliation": reconciliation,
        "complete": True,
    }

    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return "fetched", doc


# ---------- index / reconciliation ----------

def load_all_docs() -> list[dict]:
    docs = []
    for path in sorted(DAILY_DIR.glob("*.json")):
        if path.name == "index.json":
            continue
        docs.append(json.loads(path.read_text(encoding="utf-8")))
    docs.sort(key=lambda d: d["date"])
    return docs


def compare_snapshot(docs30: list[dict], start: str, end: str) -> dict | None:
    snapshot_path = SNAPSHOT_DIR / f"{end}.json"
    if not snapshot_path.exists():
        print(f"\n[快照对账] 跳过：{snapshot_path} 不存在")
        return None
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    summary = snap.get("summary", {}) or {}
    win = window_totals(docs30, start, end)
    print(f"\n== 30 天日数据求和 vs 快照 {snapshot_path.name} "
          f"(快照 report_range={snap.get('report_range')}, captured_at={snap.get('captured_at')}) ==")
    result = {"snapshot": snapshot_path.name,
              "snapshot_report_range": snap.get("report_range"),
              "snapshot_captured_at": snap.get("captured_at"),
              "metrics": {}}
    all_ok = True
    pairs = [
        ("spends", "spends"), ("sales", "sales"), ("orders", "orders"),
        ("clicks", "clicks"), ("impressions", "impressions"), ("ad_units", "ad_units"),
    ]
    for label, key in pairs:
        a = num(summary.get(key))
        b = win[key]
        diff = round(b - a, 2)
        ok = abs(diff) <= max(1.0, abs(a) * 0.002)
        all_ok = all_ok and ok
        result["metrics"][label] = {
            "snapshot": round(a, 2), "daily_sum": round(b, 2), "diff_daily_minus_snapshot": diff, "ok": ok,
        }
        flag = "OK " if ok else "DIFF"
        print(f"  [{flag}] {label:12s} snapshot={a:>14.2f} daily_sum={b:>14.2f} diff={diff:>10.2f}")
    result["all_ok"] = all_ok
    return result


def rebuild_index(docs: list[dict], snapshot_check: dict | None = None) -> dict:
    dates = [d["date"] for d in docs]
    anchor = dates[-1]
    anchor_day = dt.date.fromisoformat(anchor)

    def shift(n_days: int) -> str:
        return (anchor_day - dt.timedelta(days=n_days - 1)).isoformat()

    windows = {
        "7D": window_totals(docs, shift(7), anchor),
        "14D": window_totals(docs, shift(14), anchor),
        "30D": window_totals(docs, shift(30), anchor),
    }
    index = {
        "schema_version": 1,
        "generated_at": now_iso(),
        "generator": "fetch_daily.py",
        "source": "LingXing-MCP ad_campaign_report",
        "account_scope": {
            "store": STORE, "profile_id": PROFILE_ID,
            "owner_uid": OWNER_UID, "owner_name": OWNER_NAME,
            "timezone": TIMEZONE, "currency": "USD",
        },
        "anchor_date": anchor,
        "dates": dates,
        "days": [
            {
                "date": d["date"],
                "file": f"{d['date']}.json",
                "fetched_at": d.get("fetched_at"),
                "campaign_rows": d.get("campaign_rows"),
                "records_filtered": d.get("records_filtered"),
                "complete": d.get("complete"),
                "reconcile_ok": all(v.get("ok") for v in d.get("reconciliation", {}).values()),
                "totals": {k: d.get("summary", {}).get(k) for k in METRIC_FIELDS},
            }
            for d in docs
        ],
        "windows": windows,
        "snapshot_check": snapshot_check,
    }
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INDEX_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, INDEX_PATH)
    return index


def print_windows(index: dict) -> None:
    print("\n== 区间汇总（直接从日数据活动行求和，Python 基准） ==")
    for name in ("7D", "14D", "30D"):
        w = index["windows"][name]
        print(f"  {name:3s} {w['start']} ~ {w['end']} ({w['days']} 天, {w['row_count']} 行, "
              f"{w['campaign_count_distinct']} 个活动)")
        print(f"       spends=${w['spends']:,.2f} sales=${w['sales']:,.2f} orders={w['orders']:,} "
              f"clicks={w['clicks']:,} impr={w['impressions']:,} units={w['ad_units']:,}")
        print(f"       ACOS={w['acos']}% ROAS={w['roas']} CTR={w['ctr']}% "
              f"CPC=${w['cpc']} CVR={w['cvr']}% CPA=${w['cpa']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="按天拉取领星活动报告核心指标")
    today = dt.datetime.now(CST).date()
    parser.add_argument("--start", type=dt.date.fromisoformat, default=today - dt.timedelta(days=29))
    parser.add_argument("--end", type=dt.date.fromisoformat, default=today)
    parser.add_argument("--force", action="store_true", help="强制重拉区间内全部日期")
    parser.add_argument("--rebuild-index", action="store_true", help="不抓数据，仅重建 index.json 与对账")
    args = parser.parse_args()

    DAILY_DIR.mkdir(parents=True, exist_ok=True)

    if not args.rebuild_index:
        client = LingXingClient(load_mcp_key())
        days = list(daterange(args.start, args.end))
        print(f"拉取区间 {args.start} ~ {args.end}，共 {len(days)} 天，增量模式={'关闭' if args.force else '开启'}")
        for i, day in enumerate(days):
            action, doc = fetch_day(client, day, args.force)
            totals = doc.get("summary", {})
            print(f"[{i + 1}/{len(days)}] {day} {action}: "
                  f"rows={doc['campaign_rows']} spends={totals.get('spends')} "
                  f"sales={totals.get('sales')} orders={totals.get('orders')}")
            if action == "fetched" and i < len(days) - 1:
                time.sleep(DAY_PAUSE_SECONDS)

    docs = load_all_docs()
    if not docs:
        raise SystemExit("data/daily/ 下没有可用日文件")

    anchor = docs[-1]["date"]
    first = docs[0]["date"]
    snapshot_check = compare_snapshot(docs, first, anchor)
    index = rebuild_index(docs, snapshot_check)
    print_windows(index)
    print(f"\nWROTE {INDEX_PATH} ({INDEX_PATH.stat().st_size:,} bytes)")
    if snapshot_check and not snapshot_check["all_ok"]:
        print("\n[警告] 30 天日数据合计与现有快照存在超容差差异，详见 index.json 的 snapshot_check；"
              "不得在前端/报告中把两者强行对齐。")


if __name__ == "__main__":
    main()
