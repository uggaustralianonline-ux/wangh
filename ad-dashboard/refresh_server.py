#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""广告看板「单产品实时刷新」本地服务（只监听 127.0.0.1）。

为 index.html 上的 refresh_widget.js 提供按 ASIN / campaign_id / 活动名关键词
实时拉取领星 ad_campaign_report 的 JSON 接口。复用 fetch_daily.py 的 MCP 通道、
Key 加载与口径常量，不把 Key 写进仓库、不在日志/响应中打印 Key。

启动（cwd 必须为本文件所在目录）：
  python refresh_server.py
  # 可选端口：$env:AD_DASH_REFRESH_PORT="8766"; python refresh_server.py

接口：
  GET /                        极简使用说明（HTML，不含任何密钥）
  GET /api/health              存活与 Key 来源（只报来源，不报 Key 本身）
  GET /api/refresh?q=<ASIN|campaign_id|活动名>
      &start=YYYY-MM-DD&end=YYYY-MM-DD   可选，默认最近 7 个自然日（含当天）

安全：
- 硬编码绑定 127.0.0.1，不对局域网/公网开放；
- Host 头仅允许 127.0.0.1 / localhost（缓解 DNS rebinding）；
- CORS 仅放行本机看板端口（8080/8765）；
- Key 读取顺序：环境变量 LINGXING_MCP_KEY ->
  %APPDATA%\\Trae CN\\User\\mcp.json 的 LingXing-MCP.headers.X-Mcp-Key。
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.stdout.reconfigure(encoding="utf-8")

# 复用已入库的按天抓取模块：MCP client / Key 加载 / 口径常量 / 数值解析
from fetch_daily import (  # noqa: E402
    LingXingClient,
    load_mcp_key,
    num,
    now_iso,
    CST,
    PROFILE_ID,
    OWNER_UID,
    OWNER_NAME,
    STORE,
    MCP_URL,
)

HOST = "127.0.0.1"  # 强制环回，不提供改为 0.0.0.0 的开关
PORT = int(os.environ.get("AD_DASH_REFRESH_PORT", "8765"))
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
ALLOWED_ORIGINS = {
    "http://127.0.0.1:8080",
    "http://localhost:8080",
    f"http://127.0.0.1:{PORT}",
    f"http://localhost:{PORT}",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
Q_MAX_LEN = 64
MAX_SPAN_DAYS = 31
PAGE_LENGTH = 1000
PAGE_SAFETY_CAP = 20

KEY_SOURCE_ENV = "环境变量 LINGXING_MCP_KEY"
KEY_SOURCE_FILE = r"%APPDATA%\Trae CN\User\mcp.json -> mcpServers.LingXing-MCP.headers.X-Mcp-Key"

_KEY = os.environ.get("LINGXING_MCP_KEY", "").strip()
if _KEY:
    KEY_SOURCE = KEY_SOURCE_ENV
else:
    KEY_SOURCE = KEY_SOURCE_FILE
    try:
        _KEY = load_mcp_key()
    except Exception as exc:  # noqa: BLE001 - 启动不退出，health 报告未加载
        _KEY = ""
        print(f"[启动警告] 未能从本机配置加载领星 Key：{type(exc).__name__}: {exc}")

_CLIENT = LingXingClient(_KEY) if _KEY else None


# ---------- 领星区间报告 ----------

def fetch_range_campaigns(start: str, end: str) -> tuple[list[dict], dict | None, int | None]:
    """拉取任意区间（含单日 'YYYY-MM-DD - YYYY-MM-DD'）的全部活动行。

    与 fetch_daily.fetch_day 同口径：首页首行可能是店铺汇总行，每页都可能出现，
    只保留第一条；分页直到活动行数达到 recordsFiltered。
    """
    date_param = f"{start} - {end}"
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
        inner = _CLIENT.call_action("ad_campaign_report", params, f"refresh_{date_param}_p{page}")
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
        if records_filtered is not None and len(campaigns) >= records_filtered:
            break
        if not rows or n_id == 0:
            break
        page += 1
        if page > PAGE_SAFETY_CAP:
            raise RuntimeError(f"区间 {date_param} 分页超过安全上限 {PAGE_SAFETY_CAP}")

    ids = [str(c.get("campaign_id")) for c in campaigns]
    if len(ids) != len(set(ids)):
        raise RuntimeError(f"区间 {date_param} 跨页出现重复 campaign_id")
    return campaigns, summary, records_filtered


def project_row(row: dict) -> dict:
    spends = num(row.get("spends"))
    sales = num(row.get("sales"))
    clicks = num(row.get("clicks"))
    impressions = num(row.get("impressions"))
    orders = num(row.get("orders"))
    units = num(row.get("ad_units"))
    return {
        "campaign_id": str(row.get("campaign_id") or ""),
        "name": row.get("name") or "",
        "portfolio_id": str(row.get("portfolio_id") or ""),
        "portfolio_name": row.get("portfolio_name") or "",
        "sponsored_type": row.get("sponsored_type") or "",
        "state": row.get("state") or "",
        "budget": row.get("budget") or "",
        "spends": round(spends, 2),
        "sales": round(sales, 2),
        "orders": int(round(orders)),
        "clicks": int(round(clicks)),
        "impressions": int(round(impressions)),
        "ad_units": int(round(units)),
        "acos": round(spends / sales * 100, 2) if sales > 0 else 0.0,
        "roas": round(sales / spends, 2) if spends > 0 else 0.0,
        "ctr": round(clicks / impressions * 100, 2) if impressions > 0 else 0.0,
        "cpc": round(spends / clicks, 2) if clicks > 0 else 0.0,
        "cvr": round(orders / clicks * 100, 2) if clicks > 0 else 0.0,
        "cpa": round(spends / orders, 2) if orders > 0 else 0.0,
    }


def aggregate(rows: list[dict]) -> dict:
    total = {k: 0.0 for k in ("spends", "sales", "orders", "clicks", "impressions", "ad_units")}
    for r in rows:
        total["spends"] += r["spends"]
        total["sales"] += r["sales"]
        total["orders"] += r["orders"]
        total["clicks"] += r["clicks"]
        total["impressions"] += r["impressions"]
        total["ad_units"] += r["ad_units"]
    sp, sa, cl, im, od = total["spends"], total["sales"], total["clicks"], total["impressions"], total["orders"]
    return {
        "campaign_count": len(rows),
        "spends": round(sp, 2),
        "sales": round(sa, 2),
        "orders": int(round(total["orders"])),
        "clicks": int(round(cl)),
        "impressions": int(round(im)),
        "ad_units": int(round(total["ad_units"])),
        "acos": round(sp / sa * 100, 2) if sa > 0 else 0.0,
        "roas": round(sa / sp, 2) if sp > 0 else 0.0,
        "ctr": round(cl / im * 100, 2) if im > 0 else 0.0,
        "cpc": round(sp / cl, 2) if cl > 0 else 0.0,
        "cvr": round(od / cl * 100, 2) if cl > 0 else 0.0,
        "cpa": round(sp / od, 2) if od > 0 else 0.0,
    }


def resolve_range(qs: dict) -> tuple[str, str]:
    today = dt.datetime.now(CST).date()
    start = (qs.get("start", [""])[0] or "").strip()
    end = (qs.get("end", [""])[0] or "").strip()
    if not start and not end:
        return (today - dt.timedelta(days=6)).isoformat(), today.isoformat()
    if not start or not end or not DATE_RE.match(start) or not DATE_RE.match(end):
        raise ValueError("start/end 必须是 YYYY-MM-DD，且需要同时提供")
    d0 = dt.date.fromisoformat(start)
    d1 = dt.date.fromisoformat(end)
    if d0 > d1:
        raise ValueError("start 不能晚于 end")
    if (d1 - d0).days + 1 > MAX_SPAN_DAYS:
        raise ValueError(f"区间最多 {MAX_SPAN_DAYS} 天")
    return start, end


def match_campaigns(rows: list[dict], q: str) -> tuple[list[dict], str]:
    if any(str(r.get("campaign_id") or "") == q for r in rows):
        return [r for r in rows if str(r.get("campaign_id") or "") == q], "campaign_id 精确匹配"
    upper = q.upper()
    hits = [r for r in rows if upper in str(r.get("name") or "").upper()]
    kind = "ASIN/活动名包含匹配"
    if re.fullmatch(r"[A-Z0-9]{10}", upper):
        kind = "ASIN 包含于活动名（一个 ASIN 可能命中多个活动）"
    return hits, kind


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "AdDashRefresh/1.0"

    def log_message(self, fmt, *args):  # 访问日志只记方法/路径/状态；URL 不含 Key
        sys.stderr.write("[%s] %s\n" % (now_iso(), fmt % args))

    def _cors(self, origin: str | None) -> None:
        if origin and origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")

    def _json(self, status: int, payload: dict, origin: str | None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors(origin)
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip().lower()
        return host in ALLOWED_HOSTS

    def do_OPTIONS(self) -> None:  # noqa: N802
        origin = self.headers.get("Origin")
        if not self._host_ok():
            self._json(403, {"ok": False, "error": "Host not allowed"}, origin)
            return
        self.send_response(204)
        self._cors(origin)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        origin = self.headers.get("Origin")
        if not self._host_ok():
            self._json(403, {"ok": False, "error": "仅允许通过 127.0.0.1 / localhost 访问"}, origin)
            return

        if parsed.path == "/api/health":
            self._json(200, {
                "ok": _CLIENT is not None,
                "service": "ad-dashboard-refresh",
                "bind": f"{HOST}:{PORT}",
                "time": now_iso(),
                "key_loaded": _CLIENT is not None,
                "key_source": KEY_SOURCE,
                "mcp_endpoint": MCP_URL,
            }, origin)
            return

        if parsed.path == "/api/refresh":
            if _CLIENT is None:
                self._json(503, {"ok": False, "error": "领星 Key 未加载，请检查本机 mcp.json 或设置 LINGXING_MCP_KEY 后重启服务"}, origin)
                return
            qs = parse_qs(parsed.query)
            q = (qs.get("q", [""])[0] or "").strip()
            if not q:
                self._json(400, {"ok": False, "error": "缺少参数 q（ASIN / campaign_id / 活动名关键词）"}, origin)
                return
            if len(q) > Q_MAX_LEN:
                self._json(400, {"ok": False, "error": f"q 长度不能超过 {Q_MAX_LEN}"}, origin)
                return
            try:
                start, end = resolve_range(qs)
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)}, origin)
                return
            try:
                rows, _summary, records_filtered = fetch_range_campaigns(start, end)
                matched_raw, match_type = match_campaigns(rows, q)
                matches = [project_row(r) for r in matched_raw]
                payload = {
                    "ok": True,
                    "query": q,
                    "match_type": match_type,
                    "range": {"start": start, "end": end, "date_param": f"{start} - {end}"},
                    "fetched_at": now_iso(),
                    "source": "LingXing-MCP ad_campaign_report（实时拉取，未经 data/daily 缓存）",
                    "account": {"store": STORE, "profile_id": PROFILE_ID,
                                "owner_uid": OWNER_UID, "owner_name": OWNER_NAME},
                    "records_filtered": records_filtered,
                    "matched": len(matches),
                    "totals": aggregate(matches) if matches else None,
                    "matches": matches[:50],
                    "truncated": len(matches) > 50,
                    "note": "返回为领星实时区间汇总；当天(T+0)数据可能尚未结算（花费/订单为 0 属正常）。"
                            "实时值与页面已加载的 data/daily 日文件可能存在抓取时刻的数据版本差，请勿强行对齐。",
                }
                self._json(200, payload, origin)
            except Exception as exc:  # noqa: BLE001 - 接口把错误回给页面
                self._json(502, {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}, origin)
            return

        if parsed.path == "/":
            html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>广告看板本地刷新服务</title>
<style>body{{font-family:Segoe UI,Microsoft YaHei,sans-serif;max-width:820px;margin:40px auto;padding:0 20px;color:#2f3437;line-height:1.7}}
code,pre{{background:#f2f3f5;border-radius:6px;padding:2px 6px}}pre{{padding:14px;overflow:auto}}
h1{{font-size:22px}} .muted{{color:#68707a}}</style></head><body>
<h1>广告看板 · 单产品实时刷新服务</h1>
<p>仅绑定 <code>{HOST}:{PORT}</code>，不对外网开放。看板地址：<a href="http://127.0.0.1:8080/index.html">http://127.0.0.1:8080/index.html</a></p>
<h3>接口</h3>
<pre>GET /api/health
GET /api/refresh?q=B07C49CWHM&amp;start=2026-12-23&amp;end=2026-12-29
GET /api/refresh?q=75433863309820   (campaign_id，日期默认最近 7 天)</pre>
<h3>Key 存放位置（本服务不打印、不入库）</h3>
<p class="muted">当前来源：<b>{KEY_SOURCE}</b></p>
<p class="muted">环境变量 <code>LINGXING_MCP_KEY</code> 优先；未设置时读取
<code>%APPDATA%\\Trae CN\\User\\mcp.json</code> 中
<code>mcpServers.LingXing-MCP.headers.X-Mcp-Key</code>。</p>
<p class="muted">数据源：{MCP_URL} · 账号 {STORE} / {OWNER_NAME}({OWNER_UID}) / profile {PROFILE_ID}</p>
</body></html>"""
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors(origin)
            self.end_headers()
            self.wfile.write(body)
            return

        self._json(404, {"ok": False, "error": "not found"}, origin)


def main() -> None:
    if not _KEY:
        print("[警告] 未加载到领星 Key，/api/refresh 暂不可用；请配置后重启。")
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True
    print(f"广告看板刷新服务已启动: http://{HOST}:{PORT}")
    print(f"  健康检查: http://{HOST}:{PORT}/api/health")
    print(f"  Key 来源: {KEY_SOURCE}")
    print("  停止: Ctrl+C 或结束该后台进程")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止刷新服务 ...")
        httpd.shutdown()


if __name__ == "__main__":
    main()
