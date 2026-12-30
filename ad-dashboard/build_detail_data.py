#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_detail_data.py — 用仓库内现有快照重建 ad_detail.html 运行时数据
data/ad_detail_data.json

为什么需要这个脚本：
    ad_detail.html 运行时 fetch('data/ad_detail_data.json')。原始文件约 8.33MB，
    是领星 ERP MCP 抓取结果，按 .gitignore 规则不入库；新环境 clone 后页面报
    “数据加载失败”。本脚本只用仓库 data/ 目录下已入库的 4 个 CSV 与
    diagnostics.json（run_diagnostics.py 已交付的诊断存档）重建页面所需 JSON，
    不联网、不调用 MCP、不编造或估算任何缺失数字。

数据来源（均为仓库内快照，数据窗口 2026-11-22 ~ 2026-12-21，口径沿用
ad_detail.html 顶部与 dashboard.py 既有说明：B-US · AI推广 · profile_id
415169050384855）：
    data/01_campaigns.csv            994 条活动，31 列（页面活动表/KPI/导出全量字段）
    data/02_ad_groups.csv            400 行广告组导出（按花费降序，Top-N）
    data/03_keywords_top400.csv      400 行关键词 Top-N
    data/04_search_terms_top400.csv  206 行搜索词 Top-N
    data/diagnostics.json            994 个活动的诊断 issues/positives 存档
                                     （run_diagnostics.py 基于原始全量 JSON 生成，
                                      本脚本原样搬运，不重新计算、不改口径）

页面（ad_detail.html）实际读取的契约：
    campaigns[]   : campaign_id, name, portfolio_name, sponsored_type, state,
                    spends, sales, orders, acos, roas, cpc（导出还含其余列）
    ad_groups[]   : campaign_id, name, spends, acos
    diagnostics{} : 以 campaign_id 为键，值含 issues[] / positives[]
    meta          : 本脚本新增，数据来源、覆盖率与缺口说明，供页面“覆盖说明”渲染

已知覆盖缺口（脚本会动态核对并写入 meta.gaps，页面同步展示）：
    1. 02/03/04 三个子表是 Top-N 导出，且包含大量不在 01 活动表内的 campaign_id
       （疑似导出范围差异：活动表为 AI推广负责人 B-US 口径，子表疑似店铺级
       Top-N 导出）。页面只按 campaign_id 关联展示匹配行，未匹配行原样保留在
       JSON 的 ad_groups/keywords/search_terms 中，但不会在页面出现。
    2. 608 个零花费/零点击活动的 acos/roas/cpc 在源 CSV 中为空，写为 null
       （语义为“无数据”而非 0）；页面沿用既有 f() 数值转换显示为 0.0%。
    3. 原始 8.33MB JSON 中 keywords/search_terms 的全量分页数据、以及可能存在
       的其他顶层区块无法从现有快照还原；ad_detail.html 不读取这些区块，
       run_diagnostics.py 所需的 keywords/search_terms 用 CSV 行填充（标注 partial）。

用法：
    cd ad-dashboard
    python3 build_detail_data.py
输出：
    data/ad_detail_data.json
"""

import csv
import json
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
OUT_JSON = DATA / "ad_detail_data.json"

# 数据窗口与账号口径：沿用 ad_detail.html 顶部硬编码文案与 dashboard.py 第 499 行
# 的既有说明，本脚本不重新推断日期。
WINDOW = {"start": "2026-11-22", "end": "2026-12-21", "days": 30}
ACCOUNT_SCOPE = "B-US · AI推广（领星 ERP profile_id=415169050384855, uid=10890521）"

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


def main() -> None:
    for p in REQUIRED_FILES:
        if not p.exists():
            fail(f"缺少必需数据文件：{p.relative_to(ROOT)}")

    campaigns = read_csv_rows(CAMPAIGNS_CSV)
    ad_groups = read_csv_rows(AD_GROUPS_CSV)
    keywords = read_csv_rows(KEYWORDS_CSV)
    search_terms = read_csv_rows(SEARCH_TERMS_CSV)
    diagnostics = load_diagnostics()

    campaign_ids = {str(c.get("campaign_id")) for c in campaigns if c.get("campaign_id")}
    if len(campaign_ids) != len(campaigns):
        fail("01_campaigns.csv 中 campaign_id 存在空值或重复，停止以免错配")

    # 页面契约校验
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

    # ---- 覆盖率/口径核对（全部由真实数据计算，不写死数字） ----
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
        f"广告组明细仅 {ag_stats['rows']} 行（Top-N 导出，按花费降序），"
        f"其中仅 {ag_stats['joinable_rows']} 行 / {ag_stats['matched_campaigns']} 个活动"
        "能与活动表关联；其余活动展开详情时不显示“广告组”区块。",
        f"关键词 CSV 仅 {kw_stats['rows']} 行、搜索词 CSV 仅 {st_stats['rows']} 行"
        "（Top-N 导出，非原始全量分页）。ad_detail.html 不展示这两类明细，"
        "JSON 中按 CSV 原样保留，供 run_diagnostics.py 复跑使用，复跑结果可能与"
        "diagnostics.json 存档不一致。",
        f"三个子表分别有 {ag_stats['orphan_campaign_ids']} / "
        f"{kw_stats['orphan_campaign_ids']} / {st_stats['orphan_campaign_ids']} 个 "
        "campaign_id 不在 01_campaigns.csv 的 994 个活动内，且均无 diagnostics 存档，"
        "疑似导出范围不同（活动表为 AI推广负责人 B-US 口径，子表疑似店铺级 Top-N）。"
        "这些行不会在页面显示，仅原样保留在 JSON 中。",
        f"{blank_acos} 个零花费/零点击活动的 acos/roas/cpc 源数据为空，JSON 写为 null；"
        "页面沿用既有 f() 口径将空值显示为 0.0%，并非真实 ACOS 为 0。",
        f"{blank_portfolio} 个活动的 portfolio_name 源数据为空，页面按既有逻辑显示为“未分组”。",
        "原始约 8.33MB 的 ad_detail_data.json 未入库且沙箱内无副本，其全量关键词/搜索词"
        "数组及可能存在的其他顶层区块无法还原；当前页面只读取 campaigns / ad_groups / "
        "diagnostics 三个顶层键，所需字段已全部覆盖。",
        f"数据窗口 {WINDOW['start']} ~ {WINDOW['end']} 沿用页面与 dashboard.py 既有口径，"
        "CSV 本身不含日期列；本次仅使用仓库内快照重建，未调用领星/SIF/Sorftime，"
        "未做 Key 有效性与 bought_in_past_month 交叉校验。",
    ]

    payload = {
        "meta": {
            "schema_version": "rebuilt-from-repo-snapshots/v1",
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "generator": "build_detail_data.py",
            "account_scope": ACCOUNT_SCOPE,
            "window": WINDOW,
            "currency": "USD",
            "data_cutoff_note": "仓库内快照，数据截止 2026-12-21（沿用既有口径），未在线复核",
            "sources": [
                file_stat(CAMPAIGNS_CSV, len(campaigns)),
                file_stat(AD_GROUPS_CSV, len(ad_groups)),
                file_stat(KEYWORDS_CSV, len(keywords)),
                file_stat(SEARCH_TERMS_CSV, len(search_terms)),
                file_stat(DIAGNOSTICS_JSON, len(diagnostics)),
            ],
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
        },
        "campaigns": campaigns,
        "ad_groups": ad_groups,
        "keywords": keywords,
        "search_terms": search_terms,
        "diagnostics": diagnostics,
    }

    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    size_kb = OUT_JSON.stat().st_size / 1024
    print("✅ 已生成 data/ad_detail_data.json")
    print(f"   路径：{OUT_JSON}")
    print(f"   大小：{size_kb:.1f} KB")
    print(f"   campaigns={len(campaigns)} ad_groups={len(ad_groups)} "
          f"keywords={len(keywords)} search_terms={len(search_terms)} "
          f"diagnostics={len(diagnostics)}")
    print(f"   金额勾稽：spends=${total_spends:,.2f} sales=${total_sales:,.2f}")
    print(f"   诊断存档：issues={diag_issues} positives={diag_positives}")
    print(f"   子表可关联行：ad_groups={ag_stats['joinable_rows']}/{ag_stats['rows']}, "
          f"keywords={kw_stats['joinable_rows']}/{kw_stats['rows']}, "
          f"search_terms={st_stats['joinable_rows']}/{st_stats['rows']}")
    print("   缺口提示已写入 meta.gaps，页面顶部“字段覆盖与缺口”可查看。")


if __name__ == "__main__":
    main()
