#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_detail_data.py — 重建 ad_detail.html 运行时数据 data/ad_detail_data.json

v2（2026-12-30）：多窗口分区结构
    仓库 main 已前进到 580a7fe，看板 index.html 的数据窗口刷新为
    2026-12-01 ~ 2026-12-30（1008 活动 / 54 portfolio）。但新窗口的活动级
    全量快照（dashboard_data.json、data/snapshots/*.json）按 .gitignore 不入库，
    且当前沙箱没有领星 ERP MCP 授权，无法重新拉取。仓库内可获得的新窗口数据
    只有 index.html 内嵌的 dashboardPayload（KPI、20 个 Portfolio、3 个投放类型、
    花费 Top15 与高 ACOS 风险 30，活动并集 44 条）。

    因此本脚本输出严格分区的两个窗口，ad_detail.html 用页签分别渲染，
    绝不把两期指标混到同一张表/同一条诊断里：

    windows.new      新窗口 2026-12-01 ~ 2026-12-30
                     来源：index.html 内嵌 dashboardPayload（领星 MCP 快照
                     latestCapturedAt=2026-12-30T13:56:00+08:00 的聚合产物）
                     内容：kpis / portfolios / type_mix / campaigns(44 条 Top+风险并集)
                     不含：诊断分级、广告组、关键词、搜索词（新窗口未入库/未授权）

    windows.archive  旧窗口明细存档 2026-11-22 ~ 2026-12-21
                     来源：data/01–04 CSV + data/diagnostics.json（已交付存档）
                     内容：994 活动全字段、广告组/关键词/搜索词 Top-N、
                     392 issues / 19 positives 诊断（原样搬运，不重算）

    页面所有窗口日期均取自本脚本写入 meta.windows[].start/end，
    ad_detail.html 不再硬编码任何窗口日期。

    脚本只读取仓库内文件，不联网、不调用 MCP、不编造或估算缺失数字。

用法：
    cd ad-dashboard
    python3 build_detail_data.py
输出：
    data/ad_detail_data.json（.gitignore 第 33 行忽略，不入库）
"""

import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

CAMPAIGNS_CSV = DATA / "01_campaigns.csv"
AD_GROUPS_CSV = DATA / "02_ad_groups.csv"
KEYWORDS_CSV = DATA / "03_keywords_top400.csv"
SEARCH_TERMS_CSV = DATA / "04_search_terms_top400.csv"
DIAGNOSTICS_JSON = DATA / "diagnostics.json"
INDEX_HTML = ROOT / "index.html"
OUT_JSON = DATA / "ad_detail_data.json"

ACCOUNT_SCOPE = "B-US · AI推广（领星 ERP profile_id=415169050384855, uid=10890521）"

# 旧窗口的权威定义：CSV 不含日期列，该窗口沿用已交付报告/diagnostics.json 存档口径
# （ad_detail.html 旧页头与 dashboard.py 02cd41d 版本一致）。日期只允许在此处
# （数据生产端）显式声明，并通过 meta 传给页面；页面本身不得再写死。
ARCHIVE_WINDOW = {
    "id": "archive",
    "badge": "明细存档",
    "label": "旧窗口明细存档 · 2026-11-22 ~ 2026-12-21",
    "short_label": "旧窗口明细存档",
    "start": "2026-11-22",
    "end": "2026-12-21",
    "days": 30,
}

# 页面/导出会用到的数值列（空单元格 -> None，不填 0）
INT_FIELDS = {
    "orders", "ad_units", "impressions", "clicks",
    "direct_orders", "indirect_orders", "bn_orders",
}
FLOAT_FIELDS = {
    "spends", "sales", "acos", "roas", "cpa", "cpc", "ctr", "cvr",
    "direct_sales", "direct_acos", "indirect_sales", "indirect_acos",
    "bn_sales", "budget", "daily_budget",
}
# ID 列必须保持字符串，避免大整数精度问题，也与 diagnostics.json 的键一致。
ID_FIELDS = {"campaign_id", "ad_group_id", "keyword_id", "portfolio_id"}

PAGE_CAMPAIGN_FIELDS = [
    "campaign_id", "name", "portfolio_name", "sponsored_type", "state",
    "spends", "sales", "orders", "acos", "roas", "cpc",
]
PAGE_ADGROUP_FIELDS = ["campaign_id", "name", "spends", "acos"]

REQUIRED_FILES = [
    CAMPAIGNS_CSV, AD_GROUPS_CSV, KEYWORDS_CSV, SEARCH_TERMS_CSV, DIAGNOSTICS_JSON,
]

DATE_RANGE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s*(?:-|–|—|~|至)\s*(\d{4}-\d{2}-\d{2})"
)


def fail(msg: str) -> None:
    print(f"[build_detail_data] ❌ {msg}", file=sys.stderr)
    raise SystemExit(1)


def read_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        fail(f"缺少必需数据文件：{path.relative_to(ROOT)}")
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        fail(f"CSV 没有数据行：{path.relative_to(ROOT)}")
    cleaned = []
    for raw in rows:
        row = {}
        for key, val in raw.items():
            if key is None:
                continue
            key = key.strip()
            if val is None:
                row[key] = None
                continue
            val = val.strip()
            if val == "":
                row[key] = None if key in (INT_FIELDS | FLOAT_FIELDS) else ""
                continue
            if key in ID_FIELDS:
                row[key] = val
            elif key in INT_FIELDS:
                try:
                    row[key] = int(float(val))
                except ValueError:
                    row[key] = None
            elif key in FLOAT_FIELDS:
                try:
                    row[key] = float(val)
                except ValueError:
                    row[key] = None
            else:
                row[key] = val
        cleaned.append(row)
    return cleaned


def load_diagnostics() -> dict:
    if not DIAGNOSTICS_JSON.exists():
        fail(f"缺少必需数据文件：{DIAGNOSTICS_JSON.relative_to(ROOT)}")
    try:
        diag = json.loads(DIAGNOSTICS_JSON.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"diagnostics.json 解析失败（可能损坏）：{exc}")
    if not isinstance(diag, dict):
        fail("diagnostics.json 顶层结构应为对象（以 campaign_id 为键）")
    return diag


def file_stat(path: Path, rows: int | None = None) -> dict:
    stat = path.stat()
    info = {"file": str(path.relative_to(ROOT)), "bytes": stat.st_size}
    if rows is not None:
        info["rows"] = rows
    return info


def _to_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _to_int(v):
    x = _to_float(v)
    return int(x) if x is not None else None


def extract_dashboard_payload(html_text: str) -> dict | None:
    """从 dashboard.py 生成的 index.html 中提取 const dashboardPayload = {...};"""
    marker = "dashboardPayload"
    mi = html_text.find(marker)
    if mi < 0:
        return None
    eq = html_text.find("=", mi)
    start = html_text.find("{", eq)
    if start < 0:
        return None
    # 按花括号配对找对象结尾（感知字符串/转义），避免非贪婪正则在嵌套 } 处截断。
    depth = 0
    in_str = False
    quote = ""
    escaped = False
    end = -1
    for j in range(start, len(html_text)):
        ch = html_text[j]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_str = False
            continue
        if ch in ('"', "'", "`"):
            in_str = True
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    if end < 0:
        return None
    try:
        payload = json.loads(html_text[start:end])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def parse_range(range_text: str | None) -> dict | None:
    if not range_text or not isinstance(range_text, str):
        return None
    m = DATE_RANGE_RE.search(range_text)
    if not m:
        return None
    start, end = m.group(1), m.group(2)
    try:
        days = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days + 1
    except ValueError:
        days = None
    return {"start": start, "end": end, "days": days}


def build_new_window() -> dict | None:
    """从 index.html 内嵌 dashboardPayload 构造新窗口分区；不可用时返回 None。"""
    if not INDEX_HTML.exists():
        print("[warn] 未找到 ad-dashboard/index.html，跳过新窗口分区", file=sys.stderr)
        return None
    payload = extract_dashboard_payload(INDEX_HTML.read_text(encoding="utf-8"))
    if not payload:
        print("[warn] index.html 中未解析到 dashboardPayload，跳过新窗口分区",
              file=sys.stderr)
        return None

    rng = parse_range(payload.get("reportRange"))
    if not rng:
        print("[warn] dashboardPayload.reportRange 无法解析，跳过新窗口分区",
              file=sys.stderr)
        return None

    ds = payload.get("datasets") if isinstance(payload.get("datasets"), dict) else {}
    top = ds.get("topCampaigns") if isinstance(ds.get("topCampaigns"), list) else []
    risk = ds.get("riskCampaigns") if isinstance(ds.get("riskCampaigns"), list) else []
    portfolios = ds.get("portfolios") if isinstance(ds.get("portfolios"), list) else []
    type_mix = ds.get("typeMix") if isinstance(ds.get("typeMix"), list) else []
    kpis = payload.get("kpis") if isinstance(payload.get("kpis"), list) else []

    # Top15 与风险 30 按 campaign_id 并集；同 id 时以 Top 记录的非空字段补全
    # （Top 行带 state，风险行不带；两表同窗口同快照，指标一致）。
    merged: dict[str, dict] = {}

    def ingest(rows: list[dict], list_name: str) -> None:
        for raw in rows:
            if not isinstance(raw, dict) or not raw.get("campaign_id"):
                continue
            cid = str(raw["campaign_id"])
            rec = merged.setdefault(cid, {
                "campaign_id": cid,
                "name": None,
                "portfolio_name": None,
                "sponsored_type": None,
                "state": None,
                "spends": None,
                "sales": None,
                "orders": None,
                "acos": None,
                "roas": None,
                "cpc": None,  # 看板 payload 无 CPC，按缺口保留 null
                "in_lists": [],
            })
            if list_name not in rec["in_lists"]:
                rec["in_lists"].append(list_name)
            for key in ("name", "portfolio_name", "sponsored_type", "state"):
                if raw.get(key) is not None:
                    rec[key] = str(raw[key])
            for key in ("spends", "sales", "acos", "roas"):
                val = _to_float(raw.get(key))
                if val is not None:
                    rec[key] = val
            orders = _to_int(raw.get("orders"))
            if orders is not None:
                rec["orders"] = orders

    ingest(risk, "risk")
    ingest(top, "top_spends")
    campaigns = sorted(
        merged.values(),
        key=lambda c: c.get("spends") if c.get("spends") is not None else -1,
        reverse=True,
    )

    # KPI 第一张卡 delta 形如 “1008 活动”，解析全量活动数用于覆盖说明。
    reported_total = None
    for k in kpis:
        if isinstance(k, dict) and "活动" in str(k.get("delta", "")):
            m = re.search(r"([\d,]+)", str(k.get("delta", "")))
            if m:
                reported_total = int(m.group(1).replace(",", ""))
                break

    freshness = payload.get("freshness") if isinstance(payload.get("freshness"), dict) else {}
    generated_at = payload.get("generatedAt")

    window_meta = {
        "id": "new",
        "badge": "看板快照",
        "label": f"新窗口看板快照 · {rng['start']} ~ {rng['end']}",
        "short_label": "新窗口看板",
        "start": rng["start"],
        "end": rng["end"],
        "days": rng["days"],
    }

    gaps = [
        f"新窗口报告窗口为 {rng['start']} ~ {rng['end']}（取自 index.html 内嵌 "
        "dashboardPayload.reportRange）；KPI/类型汇总覆盖全量 "
        f"{reported_total if reported_total is not None else '（未解析到总数）'} 个活动，"
        "但仓库内没有新窗口的全量活动逐行快照（dashboard_data.json 与 "
        "data/snapshots/*.json 按 .gitignore 不入库，当前沙箱无领星 ERP MCP 授权）。",
        f"新窗口活动级明细仅 {len(campaigns)} 条，为看板“花费 Top {len(top)}”与"
        f"“高 ACOS 风险 {len(risk)}”两个榜单的并集；其余活动不在本页新窗口表格中，"
        "请勿把该子集当作全量明细。",
        "新窗口的广告组、关键词、搜索词与诊断分级（issues/positives）未随 main 提供；"
        "这些明细仅存在于“旧窗口明细存档”页签（2026-11-22 ~ 2026-12-21），"
        "两个页签数据窗口不同，页面分开渲染、不做跨期 join 或混合汇总。",
        "新窗口活动的 acos/roas 直接采用看板 payload 已计算的百分比/倍率；"
        "payload 不含 cpc、impressions、clicks 与 budget，对应字段写 null，不填估算值。",
        f"数据来源：ad-dashboard/index.html（dashboard.py 生成，generatedAt="
        f"{generated_at or '未知'}；领星快照 latestCapturedAt="
        f"{freshness.get('latestCapturedAt', '未知')}，"
        f"latestDataDate={freshness.get('latestDataDate', '未知')}）。"
        "未做领星 Key 有效性与 SIF bought_in_past_month 交叉校验。",
    ]

    return {
        "window": window_meta,
        "source": {
            "type": "dashboard_payload_embedded_in_index_html",
            "file": str(INDEX_HTML.relative_to(ROOT)),
            "bytes": INDEX_HTML.stat().st_size,
            "generated_at": generated_at,
            "report_range_text": payload.get("reportRange"),
            "freshness": freshness,
        },
        "kpis": kpis,
        "portfolios": portfolios,
        "type_mix": type_mix,
        "campaigns": campaigns,
        "campaign_lists": {
            "top_spends": [str(c.get("campaign_id")) for c in top if c.get("campaign_id")],
            "risk": [str(c.get("campaign_id")) for c in risk if c.get("campaign_id")],
        },
        "diagnostics": {},
        "ad_groups": [],
        "keywords": [],
        "search_terms": [],
        "coverage": {
            "campaign_rows": len(campaigns),
            "top_campaign_rows": len(top),
            "risk_campaign_rows": len(risk),
            "reported_total_campaigns": reported_total,
            "portfolio_rows": len(portfolios),
            "type_mix_rows": len(type_mix),
            "campaign_fields_covered": [
                "campaign_id", "name", "portfolio_name", "sponsored_type", "state",
                "spends", "sales", "orders", "acos", "roas", "in_lists",
            ],
            "campaign_fields_missing": [
                "cpc", "impressions", "clicks", "ctr", "cvr", "budget",
                "ad_groups", "keywords", "search_terms", "diagnostics",
            ],
        },
        "gaps": gaps,
    }


def build_archive_window() -> dict:
    """旧窗口：CSV + diagnostics.json 全量明细（v1 逻辑原样保留）。"""
    campaigns = read_csv_rows(CAMPAIGNS_CSV)
    ad_groups = read_csv_rows(AD_GROUPS_CSV)
    keywords = read_csv_rows(KEYWORDS_CSV)
    search_terms = read_csv_rows(SEARCH_TERMS_CSV)
    diagnostics = load_diagnostics()

    campaign_ids = {str(c.get("campaign_id")) for c in campaigns if c.get("campaign_id")}
    if len(campaign_ids) != len(campaigns):
        fail("01_campaigns.csv 中 campaign_id 存在空值或重复，停止以免错配")

    missing_c_cols = [k for k in PAGE_CAMPAIGN_FIELDS if k not in campaigns[0]]
    missing_g_cols = [k for k in PAGE_ADGROUP_FIELDS if k not in ad_groups[0]]
    if missing_c_cols:
        fail(f"01_campaigns.csv 缺少页面所需列：{missing_c_cols}")
    if missing_g_cols:
        fail(f"02_ad_groups.csv 缺少页面所需列：{missing_g_cols}")

    diag_keys = set(diagnostics.keys())
    if diag_keys != campaign_ids:
        only_csv = len(campaign_ids - diag_keys)
        only_diag = len(diag_keys - campaign_ids)
        print(f"[warn] diagnostics 键与活动表不完全一致：仅 CSV {only_csv} 个，"
              f"仅 diagnostics {only_diag} 个（仍按原样写入）")

    def join_stats(rows: list[dict]) -> dict:
        ids = {str(r.get("campaign_id")) for r in rows if r.get("campaign_id")}
        matched_ids = ids & campaign_ids
        joinable_rows = sum(1 for r in rows if str(r.get("campaign_id")) in campaign_ids)
        return {
            "rows": len(rows),
            "distinct_campaign_ids": len(ids),
            "matched_campaigns": len(matched_ids),
            "joinable_rows": joinable_rows,
            "orphan_campaign_ids": len(ids - campaign_ids),
        }

    ag_stats = join_stats(ad_groups)
    kw_stats = join_stats(keywords)
    st_stats = join_stats(search_terms)

    blank_acos = sum(1 for c in campaigns if c.get("acos") is None)
    blank_portfolio = sum(1 for c in campaigns if not c.get("portfolio_name"))
    total_spends = round(sum(c.get("spends") or 0 for c in campaigns), 2)
    total_sales = round(sum(c.get("sales") or 0 for c in campaigns), 2)
    diag_issues = sum(len(v.get("issues", [])) for v in diagnostics.values()
                      if isinstance(v, dict))
    diag_positives = sum(len(v.get("positives", [])) for v in diagnostics.values()
                         if isinstance(v, dict))

    gaps = [
        f"本页签是旧窗口存档（{ARCHIVE_WINDOW['start']} ~ {ARCHIVE_WINDOW['end']}），"
        "与“新窗口看板”页签（2026-12-01 ~ 2026-12-30）是两期数据；"
        "不要把本页的诊断/子表数字与新窗口汇总相加或对比后当作同一窗口结论。",
        f"广告组明细仅 {ag_stats['rows']} 行（Top-N 导出，按花费降序），"
        f"其中仅 {ag_stats['joinable_rows']} 行 / {ag_stats['matched_campaigns']} 个活动"
        "能与活动表关联；其余活动展开详情时不显示“广告组”区块。",
        f"关键词 CSV 仅 {kw_stats['rows']} 行、搜索词 CSV 仅 {st_stats['rows']} 行"
        "（Top-N 导出，非原始全量分页）。ad_detail.html 不展示这两类明细，"
        "JSON 中按 CSV 原样保留，供 run_diagnostics.py 复跑使用，复跑结果可能与"
        "diagnostics.json 存档不一致。",
        f"三个子表分别有 {ag_stats['orphan_campaign_ids']} / "
        f"{kw_stats['orphan_campaign_ids']} / {st_stats['orphan_campaign_ids']} 个 "
        f"campaign_id 不在 01_campaigns.csv 的 {len(campaigns)} 个活动内，且均无 "
        "diagnostics 存档，疑似导出范围不同（活动表为 AI推广负责人 B-US 口径，"
        "子表疑似店铺级 Top-N）。这些行不会在页面显示，仅原样保留在 JSON 中。",
        f"{blank_acos} 个零花费/零点击活动的 acos/roas/cpc 源数据为空，JSON 写为 null；"
        "页面沿用既有 f() 口径将空值显示为 0.0%，并非真实 ACOS 为 0。",
        f"{blank_portfolio} 个活动的 portfolio_name 源数据为空，页面按既有逻辑显示为“未分组”。",
        "原始约 8.33MB 的 ad_detail_data.json 未入库且沙箱内无副本，其全量关键词/搜索词"
        "数组及可能存在的其他顶层区块无法还原；当前页面只读取 campaigns / ad_groups / "
        "diagnostics 三个顶层键，所需字段已全部覆盖。",
        f"数据窗口 {ARCHIVE_WINDOW['start']} ~ {ARCHIVE_WINDOW['end']} 沿用已交付报告口径，"
        "CSV 本身不含日期列；本次仅使用仓库内快照重建，未调用领星/SIF/Sorftime，"
        "未做 Key 有效性与 bought_in_past_month 交叉校验。",
    ]

    return {
        "window": dict(ARCHIVE_WINDOW),
        "source": {
            "type": "tracked_csv_and_diagnostics_archive",
            "files": [
                file_stat(CAMPAIGNS_CSV, len(campaigns)),
                file_stat(AD_GROUPS_CSV, len(ad_groups)),
                file_stat(KEYWORDS_CSV, len(keywords)),
                file_stat(SEARCH_TERMS_CSV, len(search_terms)),
                file_stat(DIAGNOSTICS_JSON, len(diagnostics)),
            ],
        },
        "campaigns": campaigns,
        "ad_groups": ad_groups,
        "keywords": keywords,
        "search_terms": search_terms,
        "diagnostics": diagnostics,
        "coverage": {
            "campaigns": {
                "rows": len(campaigns),
                "page_fields_covered": PAGE_CAMPAIGN_FIELDS,
                "page_fields_missing": [],
                "total_spends": total_spends,
                "total_sales": total_sales,
                "blank_acos_rows": blank_acos,
                "blank_portfolio_rows": blank_portfolio,
            },
            "diagnostics": {
                "campaigns": len(diagnostics),
                "issues": diag_issues,
                "positives": diag_positives,
                "source_note": "原样搬运 data/diagnostics.json（run_diagnostics.py 存档），未重算",
            },
            "ad_groups": ag_stats,
            "keywords": {**kw_stats, "partial": True},
            "search_terms": {**st_stats, "partial": True},
        },
        "gaps": gaps,
    }


def main() -> None:
    for p in REQUIRED_FILES:
        if not p.exists():
            fail(f"缺少必需数据文件：{p.relative_to(ROOT)}")

    archive = build_archive_window()
    new = build_new_window()

    windows = {"archive": archive}
    meta_windows = [dict(ARCHIVE_WINDOW)]
    default_window = "archive"
    if new is not None:
        windows = {"new": new, "archive": archive}
        meta_windows = [dict(new["window"]), dict(ARCHIVE_WINDOW)]
        default_window = "new"

    payload = {
        "meta": {
            "schema_version": "multi-window-rebuilt/v2",
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "generator": "build_detail_data.py",
            "account_scope": ACCOUNT_SCOPE,
            "currency": "USD",
            "default_window": default_window,
            "windows": meta_windows,
        },
        "windows": windows,
    }

    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    size_kb = OUT_JSON.stat().st_size / 1024
    print("✅ 已生成 data/ad_detail_data.json（多窗口 v2）")
    print(f"   路径：{OUT_JSON}")
    print(f"   大小：{size_kb:.1f} KB")
    if new is not None:
        nw = new["window"]
        print(f"   [new] {nw['start']} ~ {nw['end']}："
              f"campaigns={len(new['campaigns'])}（Top"
              f"{new['coverage']['top_campaign_rows']}+风险"
              f"{new['coverage']['risk_campaign_rows']} 并集）, "
              f"portfolios={len(new['portfolios'])}, type_mix={len(new['type_mix'])}")
    else:
        print("   [new] 不可用（index.html 缺少 dashboardPayload），仅输出旧窗口存档")
    ac = archive["coverage"]
    print(f"   [archive] {ARCHIVE_WINDOW['start']} ~ {ARCHIVE_WINDOW['end']}："
          f"campaigns={len(archive['campaigns'])} ad_groups={len(archive['ad_groups'])} "
          f"keywords={len(archive['keywords'])} search_terms={len(archive['search_terms'])}")
    print(f"   金额勾稽（旧窗口）：spends=${ac['campaigns']['total_spends']:,.2f} "
          f"sales=${ac['campaigns']['total_sales']:,.2f}")
    print(f"   诊断存档（旧窗口）：issues={ac['diagnostics']['issues']} "
          f"positives={ac['diagnostics']['positives']}")
    print(f"   子表可关联行：ad_groups={ac['ad_groups']['joinable_rows']}/{ac['ad_groups']['rows']}, "
          f"keywords={ac['keywords']['joinable_rows']}/{ac['keywords']['rows']}, "
          f"search_terms={ac['search_terms']['joinable_rows']}/{ac['search_terms']['rows']}")
    print("   窗口口径与缺口已写入 meta.windows 与各窗口 gaps，页面页签与覆盖面板同步展示。")


if __name__ == "__main__":
    main()
