#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_action_excel.py — 广告操作建议清单（执行闭环）

================================================================================
一、用途
================================================================================
读取仓库 ad-dashboard/data/ 下已有的 4 个数据文件，生成一份按「动作类型」分
sheet 的广告操作建议 Excel（.xlsx），把诊断结论落到可执行的逐行清单：
否定搜索词 / 否定关键词 / 暂停活动 / 降竞价 / 排查与治理 / 加预算 /
恢复投放 / 加 Exact 扩量 / Portfolio 归类。

输入（仅使用仓库内已有数据，不联网、不调用外部 MCP、不编造缺失数值）：
  1. data/diagnostics.json             —— run_diagnostics.py 产物（994 个活动的
                                          issues / positives，活动级建议直接引用）
  2. data/01_campaigns.csv             —— 活动报表（994 行，活动级指标/预算/状态）
  3. data/03_keywords_top400.csv       —— 花费 Top400 关键词（400 行，含广告组）
  4. data/04_search_terms_top400.csv   —— 搜索词/定向 Top400 导出（实际 206 行）

数据时间范围：2026-11-22 ~ 2026-12-21（30 天滚动窗口；快照日期 2026-12-21，
来源：领星 ERP MCP ad_campaign_report / 关键词报告 / 搜索词报告，店铺 B-US，
负责人 AI推广 uid=10890521，profile_id=415169050384855；见 index.html /
dashboard.py 的数据来源说明）。

输出：ad-dashboard/ad_action_plan_20261122_20261221.xlsx

运行方式（脚本使用自身绝对路径定位 data/，任意 cwd 均可）：
  python3 make_action_excel.py
依赖：openpyxl（缺失时：pip install openpyxl）

================================================================================
二、规则口径（阈值与 run_diagnostics.py 完全一致，未改动任何阈值/数值口径）
================================================================================
活动级规则 —— 直接读取 diagnostics.json 中 run_diagnostics.py 已生成的命中结果，
并按 rule id 分流到对应 sheet；指标列从 01_campaigns.csv 按 campaign_id 关联
（两份数据 campaign_id 集合完全一致，ACOS/花费等数值一致）：

  R_HIGH_ACOS  (critical)  acos >= 50 且 spends >= 100
      → 03_暂停活动：立即停投，或基础竞价下调 40%-50%，并加否定词
  R_WARN_ACOS  (warn)      未进入上一条 elif 分支，且 acos >= 40 且 spends >= 50
      （注意 if/elif 顺序：acos>=50 但 spends 在 50~100 的活动也命中本规则）
      → 04_降竞价：基础竞价下调 20%-30%，排查高 ACOS 词并否定
  R_NO_CONV    (critical)  clicks >= 20 且 orders < 1
      → 05_排查_Listing与流量
  R_LOW_CTR    (warn)      impressions >= 5000 且 ctr < 0.3 且 sponsored_type == "sp"
      → 05_排查_Listing与流量
  R_ZERO_SPENDS_ENABLED (warn) state == "enabled" 且 spends < 0.01
      → 05_排查_Listing与流量
  R_NO_PORTFOLIO (info)    portfolio_name == "(未分组)" 且 spends > 0
      → 09_Portfolio归类
  R_RESUME_OPPORTUNITY (pos) state == "paused" 且 roas >= 4 且 spends >= 30
      → 07_恢复投放
  R_GOOD_ROAS  (pos)       roas >= 5 且 spends >= 50 且 acos <= 20
      → 06_加预算：日预算 +20%-30%，或新建相似活动

关键词级（run_diagnostics.py 第 113-115 行同阈值，在 03 CSV 上逐行应用）：
  R_BAD_KEYWORDS       acos >= 60 且 spends >= 20
      → 02_否定关键词：否定该词，或竞价下调约 40%
  R_ZERO_CONV_KEYWORDS clicks >= 10 且 orders < 1 且 spends >= 5
      → 04_降竞价：下调竞价或否定
  R_GOOD_KEYWORDS      roas >= 8 且 spends >= 20
      → 08_加Exact扩量：新建 Exact Match 广告组/关键词，提价抢顶部位置

搜索词级（run_diagnostics.py 第 151-152 行同阈值，在 04 CSV 上逐行应用）：
  R_BAD_SEARCH_TERMS  acos >= 60 且 spends >= 15
      → 01_否定搜索词：在 Keyword 层加 Negative Phrase / Negative Exact
  R_GOOD_SEARCH_TERMS roas >= 8 且 spends >= 15
      → 08_加Exact扩量：转为 Exact Match 关键词

================================================================================
三、去重与口径细节（保证可复核）
================================================================================
1. 同一关键词同时命中 R_BAD_KEYWORDS 与 R_ZERO_CONV_KEYWORDS 时，只进入
   「02_否定关键词」（更强动作），不重复进入降竞价 sheet；理由列会标注双重命中。
2. diagnostics.json 中活动级聚合的 R_BAD_KEYWORDS / R_ZERO_CONV_KEYWORDS /
   R_BAD_SEARCH_TERMS / R_GOOD_KEYWORDS / R_GOOD_SEARCH_TERMS 卡片，其内容已由
   01/02/08 等 sheet 逐行下钻覆盖，不再作为活动行重复输出（运行时打印跳过计数）。
3. ACOS/CTR/CVR/ROAS/CPC 全部原样读取 CSV/JSON 既有数值，不重新计算。
   CSV 中 acos = 99999999 是源系统对「零销售额/零订单」的哨兵值（分母为 0），
   本脚本保留该数值并在理由/说明页注明，不把它当作真实 99999999% 比率。
4. 04 CSV 的 ads_object=target 行是 ASIN/商品/自动定向表达式（target_text 为
   JSON，如 [{"type":"asinSameAs","value":"B0..."}]、queryHighRelMatches），
   不是顾客实际搜索词；这些行在「01_否定搜索词」中以「商品/自动定向」对象层级
   保留，动作改为否定商品定向 / 定位真实搜索词，原始 JSON 放在末列追溯。
5. 源数据没有当前竞价（bid）绝对值字段（只有平均 CPC），故降竞价只给规则中的
   降幅比例，不编造目标出价；加预算 sheet 中的金额区间是按现行 daily_budget 的
   算术测算，单元格/理由中明确标注「测算值」。
6. 本脚本为新增文件，不修改 run_diagnostics.py、dashboard.py 等任何既有代码；
   历史报告数字与评分口径属于已交付存档，一律不改动。
================================================================================
"""

import csv
import json
import sys
from datetime import datetime
from pathlib import Path

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover
    sys.stderr.write("缺少依赖 openpyxl，请先运行: pip install openpyxl\n")
    raise

# --------------------------------------------------------------------------- 路径
BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
F_DIAG = DATA / "diagnostics.json"
F_CAMPAIGNS = DATA / "01_campaigns.csv"
F_KEYWORDS = DATA / "03_keywords_top400.csv"
F_SEARCH_TERMS = DATA / "04_search_terms_top400.csv"

# --------------------------------------------------------------------- 常量/口径
START_DATE = "2026-11-22"
END_DATE = "2026-12-21"
SNAPSHOT_DATE = "2026-12-21"
WINDOW_DAYS = 30
OUT_XLSX = BASE / f"ad_action_plan_{START_DATE.replace('-', '')}_{END_DATE.replace('-', '')}.xlsx"

PROVENANCE = (
    f"数据来源：仓库 ad-dashboard/data/ 内 diagnostics.json、01_campaigns.csv、"
    f"03_keywords_top400.csv、04_search_terms_top400.csv（原始来源：领星 ERP MCP "
    f"ad_campaign_report/关键词报告/搜索词报告，店铺 B-US，快照日期 {SNAPSHOT_DATE}）｜"
    f"数据窗口：{START_DATE} ~ {END_DATE}（{WINDOW_DAYS} 天）｜"
    f"口径：ACOS/ROAS/CTR/CVR/CPC 原样沿用源数据，规则阈值与 run_diagnostics.py 一致，未重算｜"
    f"金额单位：美元 USD"
)

# run_diagnostics.py 中活动级聚合、本脚本已下钻为逐行 sheet 的规则（不重复成行）
AGGREGATED_RULES = {
    "R_BAD_KEYWORDS",
    "R_ZERO_CONV_KEYWORDS",
    "R_BAD_SEARCH_TERMS",
    "R_GOOD_KEYWORDS",
    "R_GOOD_SEARCH_TERMS",
}

PRIORITY_OF_LEVEL = {"critical": "P0", "warn": "P1", "info": "P2", "pos": "P2"}
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}

# 统一列定义：(行字典 key, Excel 表头, 列宽, 数字格式)
COLUMNS = [
    ("priority", "优先级", 8, None),
    ("action_type", "动作类型", 13, None),
    ("rule", "规则ID", 24, None),
    ("campaign", "活动名称", 26, None),
    ("ad_group", "广告组名称", 24, None),
    ("obj_level", "对象层级", 12, None),
    ("target", "执行对象（关键词/搜索词/定向）", 34, None),
    ("match_type", "匹配/定向类型", 14, None),
    ("triggered_kw", "触发关键词（搜索词报告）", 22, None),
    ("state", "对象状态", 10, None),
    ("spends", "花费(USD)", 11, "#,##0.00"),
    ("sales", "销售额(USD)", 12, "#,##0.00"),
    ("orders", "订单数", 8, "#,##0"),
    ("clicks", "点击", 8, "#,##0"),
    ("impr", "曝光", 10, "#,##0"),
    ("acos", "ACOS(%)", 11, "0.00"),
    ("roas", "ROAS", 8, "0.00"),
    ("ctr", "CTR(%)", 9, "0.00"),
    ("cvr", "CVR(%)", 9, "0.00"),
    ("cpc", "CPC(USD)", 10, "#,##0.00"),
    ("budget", "现行日预算(USD)", 13, "#,##0.00"),
    ("action", "建议动作（可直接执行）", 54, None),
    ("reason", "判定理由（阈值 + 实际值 + 口径）", 62, None),
    ("source", "数据来源文件", 28, None),
    ("cid", "活动ID", 16, None),
    ("agid", "广告组ID", 16, None),
    ("kid", "关键词ID", 16, None),
    ("raw", "原始 target_text（定向表达式追溯）", 42, None),
]
ROW_KEYS = [c[0] for c in COLUMNS]

# sheet 顺序与元信息：(rows 字典 key, sheet 名, 标题, 第 3 行规则说明, 动作类型)
SHEETS = [
    ("st_neg", "01_否定搜索词", "否定搜索词 / 定向清单",
     "规则 R_BAD_SEARCH_TERMS（critical/P0）：04 表 acos≥60 且 spends≥15（run_diagnostics.py L151）。"
     "ads_object=target 的 JSON 行是商品/自动定向而非顾客搜索词，动作见各行。",
     "否定搜索词"),
    ("kw_neg", "02_否定关键词", "否定关键词清单",
     "规则 R_BAD_KEYWORDS（critical/P0）：03 表 acos≥60 且 spends≥20（run_diagnostics.py L113）。"
     "规则原文：直接否定这些词，或下调竞价 40%。",
     "否定关键词"),
    ("pause", "03_暂停活动", "建议暂停的活动清单",
     "规则 R_HIGH_ACOS（critical/P0）：acos≥50 且 spends≥100（run_diagnostics.py L47）。"
     "规则原文：立即停投，或基础竞价下调 40%-50%，并加否定词。",
     "暂停活动"),
    ("bid", "04_降竞价", "建议下调竞价清单（活动 + 零转化关键词）",
     "活动 R_WARN_ACOS（warn/P1）：elif 分支 acos≥40 且 spends≥50，竞价 -20%~30%；"
     "关键词 R_ZERO_CONV_KEYWORDS（warn/P1）：clicks≥10、orders<1、spends≥5，下调竞价或否定。",
     "降竞价"),
    ("checkup", "05_排查_Listing与流量", "Listing / 流量 / 状态排查清单",
     "R_NO_CONV（P0）：clicks≥20 且 orders<1；R_LOW_CTR（P1，仅 SP）：impr≥5000 且 ctr<0.30；"
     "R_ZERO_SPENDS_ENABLED（P1）：enabled 且 spends<0.01。阈值同 run_diagnostics.py L62-84。",
     "排查治理"),
    ("budget", "06_加预算", "建议加预算扩量的优质活动",
     "规则 R_GOOD_ROAS（pos/P2）：roas≥5 且 spends≥50 且 acos≤20（run_diagnostics.py L102）。"
     "规则原文：预算 +20%-30%，或新建相似活动扩展流量。",
     "加预算"),
    ("resume", "07_恢复投放", "建议恢复投放的暂停活动",
     "规则 R_RESUME_OPPORTUNITY（pos/P2）：state=paused 且 roas≥4 且 spends≥30"
     "（run_diagnostics.py L94）。",
     "恢复投放"),
    ("expand", "08_加Exact扩量", "优质关键词/搜索词转 Exact 扩量清单",
     "R_GOOD_KEYWORDS：roas≥8 且 spends≥20（03 表）；R_GOOD_SEARCH_TERMS：roas≥8 且 spends≥15"
     "（04 表）。规则原文：新建 Exact Match 关键词/广告组，提价抢占顶部位置。",
     "加词扩量"),
    ("portfolio", "09_Portfolio归类", "未分组活动 Portfolio 归类清单",
     "规则 R_NO_PORTFOLIO（info/P2）：portfolio_name=(未分组) 且 spends>0（run_diagnostics.py L86）。",
     "Portfolio归类"),
]


# --------------------------------------------------------------------------- 工具
def fnum(v):
    """与 run_diagnostics.py 的 f() 完全一致：无法转 float 的值按 0.0 处理。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def load_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def new_row(**kw):
    row = {k: "" for k in ROW_KEYS}
    row.update(kw)
    return row


def csv_metrics(r):
    """从 01/03/04 CSV 行抽取统一指标字段（原样数值，不重算）。"""
    return {
        "spends": fnum(r.get("spends")),
        "sales": fnum(r.get("sales")),
        "orders": fnum(r.get("orders")),
        "clicks": fnum(r.get("clicks")),
        "impr": fnum(r.get("impressions")),
        "acos": fnum(r.get("acos")),
        "roas": fnum(r.get("roas")),
        "ctr": fnum(r.get("ctr")),
        "cvr": fnum(r.get("cvr")),
        "cpc": fnum(r.get("cpc")),
    }


def fmt_acos(v):
    """理由列中的 ACOS 文本；对 99999999 哨兵值加口径说明。"""
    if v >= 99999999:
        return f"{v:.0f}（源哨兵值=零销售，ACOS 分母为 0 不可计算，按 ≥60 命中）"
    return f"{v:.2f}"


def parse_target_expr(raw):
    """把 04 表 target_text 的 JSON 定向表达式转成可读文本；非 JSON 原样返回。"""
    s = (raw or "").strip()
    if not s:
        return ""
    try:
        arr = json.loads(s)
    except (ValueError, TypeError):
        return s
    if isinstance(arr, list):
        parts = []
        for item in arr:
            if isinstance(item, dict):
                t = item.get("type", "?")
                v = item.get("value")
                parts.append(f"{t}:{v}" if v is not None else str(t))
            else:
                parts.append(str(item))
        return " | ".join(parts)
    if isinstance(arr, dict):
        t = arr.get("type", "?")
        v = arr.get("value")
        return f"{t}:{v}" if v is not None else str(t)
    return s


# --------------------------------------------------------------------------- 加载
def main():
    for p in (F_DIAG, F_CAMPAIGNS, F_KEYWORDS, F_SEARCH_TERMS):
        if not p.exists():
            raise FileNotFoundError(f"缺少必需数据文件: {p}")

    campaigns = load_csv(F_CAMPAIGNS)
    keywords = load_csv(F_KEYWORDS)
    search_terms = load_csv(F_SEARCH_TERMS)
    diagnostics = json.loads(F_DIAG.read_text(encoding="utf-8"))
    camp_by_id = {r["campaign_id"]: r for r in campaigns}

    rows_by_sheet = {key: [] for key, *_ in SHEETS}
    skipped_aggregated = {}

    # ============================================================ 搜索词级（04）
    bad_st = [s for s in search_terms
              if fnum(s.get("acos")) >= 60 and fnum(s.get("spends")) >= 15]
    good_st = [s for s in search_terms
               if fnum(s.get("roas")) >= 8 and fnum(s.get("spends")) >= 15]

    for s in bad_st:
        m = csv_metrics(s)
        ag = s.get("ad_group_name", "") or ""
        target_raw = s.get("target_text", "") or ""
        is_target = s.get("ads_object") == "target"
        if is_target:
            obj_level = "商品/自动定向"
            target = parse_target_expr(target_raw)
            action = (
                f"【定向行，非顾客搜索词】在广告组「{ag}」核对定向 {target}："
                "若为 ASIN/商品定向（asinSameAs 等），在后台添加否定商品投放"
                "（Negative Product Targeting）屏蔽该 ASIN/商品；若为 "
                "queryHighRelMatches/queryBroadRelMatches 等自动查询定向，先到搜索词报告"
                "定位其真实顾客查询词，再对真实查询加 Negative Phrase/Exact。"
                "切勿把 JSON 表达式直接当作搜索词否定。"
            )
        else:
            obj_level = "搜索词"
            target = target_raw
            action = (
                f"进入广告组「{ag}」的否定关键词设置：对搜索词「{target}」添加 "
                "Negative Exact（精准屏蔽该查询）；若需一并屏蔽同词根的其他变体，"
                "再添加 Negative Phrase（否定词组）。"
            )
        reason = (
            f"ACOS {fmt_acos(m['acos'])} ≥ 60% 且花费 ${m['spends']:.2f} ≥ $15"
            "（R_BAD_SEARCH_TERMS，critical；阈值同 run_diagnostics.py 搜索词级规则）。"
            f"窗口内：{m['clicks']:.0f} 点击、{m['orders']:.0f} 订单、"
            f"销售额 ${m['sales']:.2f}、ROAS {m['roas']:.2f}、CTR {m['ctr']:.2f}%、CVR {m['cvr']:.2f}%。"
        )
        rows_by_sheet["st_neg"].append(new_row(
            priority="P0", action_type="否定搜索词", rule="R_BAD_SEARCH_TERMS",
            campaign=s.get("campaign_name", ""), ad_group=ag, obj_level=obj_level,
            target=target, match_type=s.get("target_match_type", ""),
            triggered_kw=s.get("keyword_text", ""), state=s.get("target_state", ""),
            action=action, reason=reason,
            source="04_search_terms_top400.csv（阈值同 run_diagnostics.py）",
            cid=s.get("campaign_id", ""), agid=s.get("ad_group_id", ""),
            kid=s.get("keyword_id", ""), raw=target_raw, **m))

    for s in good_st:
        m = csv_metrics(s)
        ag = s.get("ad_group_name", "") or ""
        target_raw = s.get("target_text", "") or ""
        is_target = s.get("ads_object") == "target"
        target = parse_target_expr(target_raw) if is_target else target_raw
        if is_target:
            obj_level = "商品/自动定向（机会）"
            action = (
                f"【定向行，非顾客搜索词】将高效定向 {target} 从自动/广告组中拆出，"
                "单独建立商品投放/精准广告组并提高竞价与预算扩量；若是 ASIN 定向，"
                "可对该 ASIN 加大商品投放出价。"
            )
        else:
            obj_level = "搜索词（机会）"
            action = (
                f"在广告组「{ag}」内新建 Exact Match 关键词「{target}」锁定该高转化搜索词；"
                "建议放入单独精准广告组并适度提高竞价，抢占搜索结果顶部位置"
                "（源数据无当前出价字段，不提供绝对目标出价）。"
            )
        reason = (
            f"ROAS {m['roas']:.2f} ≥ 8 且花费 ${m['spends']:.2f} ≥ $15"
            "（R_GOOD_SEARCH_TERMS，pos；阈值同 run_diagnostics.py L152）。"
            f"窗口内：ACOS {fmt_acos(m['acos'])}、{m['orders']:.0f} 订单、"
            f"销售额 ${m['sales']:.2f}、{m['clicks']:.0f} 点击。"
        )
        rows_by_sheet["expand"].append(new_row(
            priority="P2", action_type="加词扩量", rule="R_GOOD_SEARCH_TERMS",
            campaign=s.get("campaign_name", ""), ad_group=ag, obj_level=obj_level,
            target=target, match_type=s.get("target_match_type", ""),
            triggered_kw=s.get("keyword_text", ""), state=s.get("target_state", ""),
            action=action, reason=reason,
            source="04_search_terms_top400.csv（阈值同 run_diagnostics.py）",
            cid=s.get("campaign_id", ""), agid=s.get("ad_group_id", ""),
            kid=s.get("keyword_id", ""), raw=target_raw, **m))

    # ============================================================ 关键词级（03）
    bad_kw = [k for k in keywords
              if fnum(k.get("acos")) >= 60 and fnum(k.get("spends")) >= 20]
    zero_conv_kw = [k for k in keywords
                    if fnum(k.get("clicks")) >= 10 and fnum(k.get("orders")) < 1
                    and fnum(k.get("spends")) >= 5]
    good_kw = [k for k in keywords
               if fnum(k.get("roas")) >= 8 and fnum(k.get("spends")) >= 20]
    bad_kw_ids = {k.get("keyword_id") for k in bad_kw}
    zc_kw_ids = {k.get("keyword_id") for k in zero_conv_kw}

    for k in bad_kw:
        m = csv_metrics(k)
        ag = k.get("ad_group_name", "") or ""
        kw_text = k.get("keyword_text", "") or ""
        overlap = k.get("keyword_id") in zc_kw_ids
        action = (
            f"在广告组「{ag}」对关键词「{kw_text}」（{k.get('match_type', '')}）执行否定："
            "添加 Negative Exact / Negative Phrase；若希望保留该词的流量，可改为将该关键词"
            "竞价下调约 40%（源数据无当前竞价绝对值字段，不提供目标出价）。"
        )
        if k.get("state") == "paused":
            action += " 该关键词当前 state=paused（已暂停）：可维持暂停或直接否定；若计划重启，请先下调竞价。"
        reason = (
            f"ACOS {fmt_acos(m['acos'])} ≥ 60% 且花费 ${m['spends']:.2f} ≥ $20"
            "（R_BAD_KEYWORDS，critical；阈值同 run_diagnostics.py L113）。"
            f"窗口内：{m['clicks']:.0f} 点击、{m['orders']:.0f} 订单、"
            f"销售额 ${m['sales']:.2f}、ROAS {m['roas']:.2f}。"
        )
        if overlap:
            reason += (" 该词同时命中 R_ZERO_CONV_KEYWORDS（点击≥10、订单=0、花费≥$5），"
                       "按更强的否定动作仅在本 sheet 输出一次，不重复进入「04_降竞价」。")
        rows_by_sheet["kw_neg"].append(new_row(
            priority="P0", action_type="否定关键词", rule="R_BAD_KEYWORDS",
            campaign=k.get("campaign_name", ""), ad_group=ag, obj_level="关键词",
            target=kw_text, match_type=k.get("match_type", ""),
            triggered_kw="", state=k.get("state", ""),
            action=action, reason=reason,
            source="03_keywords_top400.csv（阈值同 run_diagnostics.py）",
            cid=k.get("campaign_id", ""), agid=k.get("ad_group_id", ""),
            kid=k.get("keyword_id", ""), **m))

    # 零转化关键词：与高 ACOS 否定重叠的已在 02 表输出，此处去重
    for k in zero_conv_kw:
        if k.get("keyword_id") in bad_kw_ids:
            continue
        m = csv_metrics(k)
        ag = k.get("ad_group_name", "") or ""
        kw_text = k.get("keyword_text", "") or ""
        action = (
            f"下调广告组「{ag}」中关键词「{kw_text}」（{k.get('match_type', '')}）的竞价；"
            "若下调后仍无转化，再添加 Negative Exact/Phrase 否定"
            "（R_ZERO_CONV_KEYWORDS 规则原文：建议下调竞价或否定）。"
        )
        if k.get("state") == "paused":
            action += " 该关键词当前已暂停：维持暂停即可，重启前先下调竞价。"
        reason = (
            f"点击 {m['clicks']:.0f} ≥ 10、订单 {m['orders']:.0f} < 1 且花费 "
            f"${m['spends']:.2f} ≥ $5（R_ZERO_CONV_KEYWORDS，warn；阈值同 "
            "run_diagnostics.py L114）。"
        )
        rows_by_sheet["bid"].append(new_row(
            priority="P1", action_type="降竞价", rule="R_ZERO_CONV_KEYWORDS",
            campaign=k.get("campaign_name", ""), ad_group=ag, obj_level="关键词",
            target=kw_text, match_type=k.get("match_type", ""),
            triggered_kw="", state=k.get("state", ""),
            action=action, reason=reason,
            source="03_keywords_top400.csv（阈值同 run_diagnostics.py）",
            cid=k.get("campaign_id", ""), agid=k.get("ad_group_id", ""),
            kid=k.get("keyword_id", ""), **m))

    for k in good_kw:
        m = csv_metrics(k)
        ag = k.get("ad_group_name", "") or ""
        kw_text = k.get("keyword_text", "") or ""
        action = (
            f"将关键词「{kw_text}」（{k.get('match_type', '')}，广告组「{ag}」）新建为 "
            "Exact Match 关键词，或放入新建的精准广告组单独投放；适度提高竞价以抢占搜索"
            "结果顶部位置（源数据无当前出价字段，不提供绝对目标出价）。"
        )
        reason = (
            f"ROAS {m['roas']:.2f} ≥ 8 且花费 ${m['spends']:.2f} ≥ $20"
            "（R_GOOD_KEYWORDS，pos；阈值同 run_diagnostics.py L115）。"
            f"窗口内：ACOS {fmt_acos(m['acos'])}、{m['orders']:.0f} 订单、"
            f"销售额 ${m['sales']:.2f}。"
        )
        rows_by_sheet["expand"].append(new_row(
            priority="P2", action_type="加词扩量", rule="R_GOOD_KEYWORDS",
            campaign=k.get("campaign_name", ""), ad_group=ag, obj_level="关键词（机会）",
            target=kw_text, match_type=k.get("match_type", ""),
            triggered_kw="", state=k.get("state", ""),
            action=action, reason=reason,
            source="03_keywords_top400.csv（阈值同 run_diagnostics.py）",
            cid=k.get("campaign_id", ""), agid=k.get("ad_group_id", ""),
            kid=k.get("keyword_id", ""), **m))

    # ============================================================ 活动级（JSON）
    def campaign_base(cid, d):
        c = camp_by_id.get(cid, {})
        m = csv_metrics(c) if c else {
            "spends": fnum(d.get("spends")), "sales": fnum(d.get("sales")),
            "orders": "", "clicks": "", "impr": "", "acos": fnum(d.get("acos")),
            "roas": fnum(d.get("roas")), "ctr": "", "cvr": "", "cpc": "",
        }
        budget_raw = str(c.get("daily_budget", "") or "").strip()
        budget = fnum(budget_raw) if budget_raw else ""
        return new_row(
            campaign=c.get("name") or d.get("name", ""),
            ad_group="—（活动级）", obj_level="活动", target="—",
            match_type=(c.get("sponsored_type") or d.get("sponsored_type") or "").upper(),
            state=c.get("state") or d.get("state", ""),
            cid=cid, budget=budget,
            source="diagnostics.json + 01_campaigns.csv", **m)

    def add_campaign_row(sheet_key, action_type, priority, rule, base, action, reason):
        row = dict(base)
        row["priority"] = priority
        row["action_type"] = action_type
        row["rule"] = rule
        row["action"] = action
        row["reason"] = reason
        rows_by_sheet[sheet_key].append(row)

    for cid, d in diagnostics.items():
        base = campaign_base(cid, d)
        name = base["campaign"]
        state = base["state"]
        acos, roas = base["acos"], base["roas"]
        spend, clicks, orders = base["spends"], base["clicks"], base["orders"]
        impr, ctr, cpc = base["impr"], base["ctr"], base["cpc"]
        budget = base["budget"]

        # issues（warn/critical/info）
        for issue in d.get("issues", []):
            rule = issue.get("rule", "")
            level = issue.get("level", "")
            detail = issue.get("detail", "")
            pri = PRIORITY_OF_LEVEL.get(level, "P2")

            if rule in AGGREGATED_RULES:
                skipped_aggregated[rule] = skipped_aggregated.get(rule, 0) + 1
                continue

            if rule == "R_HIGH_ACOS":
                if state == "paused":
                    action = (
                        f"活动「{name}」当前已为 paused：建议维持暂停并复核（触发时 "
                        f"ACOS {fmt_acos(acos)}、花费 ${spend:.2f}）；若计划重启，先将基础竞价"
                        "下调 40%-50%，并按 01/02 工作表添加否定词后小预算观察。"
                    )
                else:
                    action = (
                        f"立即暂停活动「{name}」；若选择继续投放，则将活动基础竞价下调 "
                        "40%-50%，并按 01_否定搜索词 / 02_否定关键词 工作表添加否定词，"
                        "调整后观察 ACOS 与花费变化。"
                    )
                reason = (
                    f"ACOS {fmt_acos(acos)} ≥ 50% 且花费 ${spend:.2f} ≥ $100"
                    "（R_HIGH_ACOS，critical；run_diagnostics.py L47）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("pause", "暂停活动", "P0", rule, base, action, reason)

            elif rule == "R_WARN_ACOS":
                action = (
                    f"将活动「{name}」的基础竞价下调 20%-30%（规则给定降幅比例；01 表无活动"
                    f"当前竞价绝对值，仅有平均 CPC ${cpc:.2f}，不编造目标出价），"
                    "并按 01/02 工作表排查高 ACOS 搜索词与关键词、添加否定。"
                )
                reason = (
                    f"未进入 R_HIGH_ACOS 分支，且 ACOS {fmt_acos(acos)} ≥ 40%、"
                    f"花费 ${spend:.2f} ≥ $50（R_WARN_ACOS，warn；run_diagnostics.py L54。"
                    "注意 if/elif 顺序：ACOS≥50 但花费在 $50~100 的活动也命中本规则）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("bid", "降竞价", "P1", rule, base, action, reason)

            elif rule == "R_NO_CONV":
                action = (
                    "先控制该活动预算或暂停高花费无转化词，再逐项排查："
                    "(1) Listing 是否正常可售、价格/优惠券是否有竞争力、购物车是否丢失；"
                    "(2) 关键词与搜索词是否匹配目标人群（对照 01/02 工作表）；"
                    "(3) Listing 差评与 QA 是否存在影响转化的硬伤。"
                )
                reason = (
                    f"点击 {clicks:.0f} ≥ 20 且订单 {orders:.0f} < 1"
                    "（R_NO_CONV，critical；run_diagnostics.py L70）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("checkup", "排查治理", "P0", rule, base, action, reason)

            elif rule == "R_LOW_CTR":
                action = (
                    "优化主图并安排 A/B test、将核心卖点前置到标题、对比竞品价格与评分；"
                    "规则参考的 SP 行业 CTR 区间约为 0.5%-0.8%。"
                )
                reason = (
                    f"曝光 {impr:.0f} ≥ 5000 且 CTR {ctr:.2f}% < 0.30%，sponsored_type=sp"
                    "（R_LOW_CTR，warn；run_diagnostics.py L78）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("checkup", "排查治理", "P1", rule, base, action, reason)

            elif rule == "R_ZERO_SPENDS_ENABLED":
                action = (
                    "在 Amazon / 领星后台逐项检查：日预算是否已耗尽、广告组或关键词是否被"
                    "暂停、竞价是否低于广告位建议底价、Listing 是否下架或丢失购物车。"
                )
                reason = (
                    f"活动状态 enabled 但窗口花费 ${spend:.2f} < $0.01"
                    "（R_ZERO_SPENDS_ENABLED，warn；run_diagnostics.py L62）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("checkup", "排查治理", "P1", rule, base, action, reason)

            elif rule == "R_NO_PORTFOLIO":
                action = (
                    f"在领星/广告后台将活动「{name}」归入对应 Portfolio（当前为未分组），"
                    "建议按品类或季节分组，便于预算分配与绩效评估。"
                )
                reason = (
                    f"portfolio_name=(未分组) 且窗口花费 ${spend:.2f} > $0"
                    "（R_NO_PORTFOLIO，info；run_diagnostics.py L86）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("portfolio", "Portfolio归类", "P2", rule, base, action, reason)

            else:
                # 未识别的新规则：保留到排查 sheet，避免静默丢弃
                action = f"按 diagnostics.json 规则 {rule} 的诊断原文人工处理：{detail}"
                reason = f"未在 make_action_excel.py 中配置分流的规则（level={level}），原样保留。"
                add_campaign_row("checkup", "排查治理", pri, rule, base, action, reason)

        # positives（机会）
        for pos in d.get("positives", []):
            rule = pos.get("rule", "")
            detail = pos.get("detail", "")

            if rule in AGGREGATED_RULES:
                skipped_aggregated[rule] = skipped_aggregated.get(rule, 0) + 1
                continue

            if rule == "R_GOOD_ROAS":
                if isinstance(budget, float) and budget > 0:
                    budget_hint = (
                        f"该活动现行日预算 ${budget:.2f}；按 +20%~30% 算术测算约为 "
                        f"${budget * 1.2:.2f} ~ ${budget * 1.3:.2f}/日（测算值，非源数据）。"
                    )
                else:
                    budget_hint = "01 表 daily_budget 缺失或为 0，不做绝对金额测算。"
                action = (
                    f"将活动「{name}」日预算上调 20%-30%。{budget_hint}"
                    "也可新建相似活动扩展流量；扩量期间以当前 ACOS/ROAS 为基线逐日监控，"
                    "若 ACOS 明显抬升则放缓加预算节奏。"
                )
                reason = (
                    f"ROAS {roas:.2f} ≥ 5、花费 ${spend:.2f} ≥ $50 且 ACOS {fmt_acos(acos)} ≤ 20%"
                    "（R_GOOD_ROAS，pos；run_diagnostics.py L102）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("budget", "加预算", "P2", rule, base, action, reason)

            elif rule == "R_RESUME_OPPORTUNITY":
                action = (
                    f"在广告后台将暂停活动「{name}」恢复为 enabled；恢复后先沿用原竞价与预算，"
                    "检查广告组/关键词状态是否齐备，再按 ACOS 表现决定是否加预算。"
                )
                reason = (
                    f"state=paused 但历史 ROAS {roas:.2f} ≥ 4 且花费 ${spend:.2f} ≥ $30"
                    "（R_RESUME_OPPORTUNITY，pos；run_diagnostics.py L94）。"
                    f"diagnostics.json 诊断原文：{detail}"
                )
                add_campaign_row("resume", "恢复投放", "P2", rule, base, action, reason)

            else:
                action = f"按 diagnostics.json 机会规则 {rule} 的诊断原文人工处理：{detail}"
                reason = "未在 make_action_excel.py 中配置分流的机会规则，原样保留。"
                add_campaign_row("expand", "加词扩量", "P2", rule, base, action, reason)

    # 排序：优先级 P0→P2，同优先级按花费降序
    for key, *_ in SHEETS:
        rows_by_sheet[key].sort(
            key=lambda r: (PRIORITY_RANK.get(r["priority"], 9), -fnum(r.get("spends"))))

    # ============================================================ 写 Excel
    wb = Workbook()
    ws_cover = wb.active
    ws_cover.title = "00_说明与汇总"

    # 样式
    title_font = Font(name="Microsoft YaHei", size=14, bold=True, color="1F4E78")
    banner_font = Font(name="Microsoft YaHei", size=9, color="595959")
    note_font = Font(name="Microsoft YaHei", size=9, italic=True, color="7F6000")
    note_fill = PatternFill("solid", fgColor="FFF2CC")
    header_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F4E78")
    data_font = Font(name="Microsoft YaHei", size=10)
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    top_wrap = Alignment(vertical="top", wrap_text=True)
    center = Alignment(horizontal="center", vertical="top", wrap_text=True)
    pri_fills = {
        "P0": (PatternFill("solid", fgColor="FFC7CE"), Font(name="Microsoft YaHei", size=10, bold=True, color="9C0006")),
        "P1": (PatternFill("solid", fgColor="FFEB9C"), Font(name="Microsoft YaHei", size=10, bold=True, color="9C6500")),
        "P2": (PatternFill("solid", fgColor="C6EFCE"), Font(name="Microsoft YaHei", size=10, bold=True, color="006100")),
    }

    # ---------- 封面
    cover_widths = [22, 96, 16, 16, 16, 40]
    for i, w in enumerate(cover_widths, 1):
        ws_cover.column_dimensions[get_column_letter(i)].width = w

    ws_cover.merge_cells("A1:F1")
    ws_cover["A1"] = "广告操作建议清单 · 执行闭环（否定词 / 降竞价 / 暂停 / 加预算 / 恢复 / 扩量 / 归类）"
    ws_cover["A1"].font = title_font
    ws_cover.row_dimensions[1].height = 26

    ws_cover.merge_cells("A2:F2")
    ws_cover["A2"] = PROVENANCE
    ws_cover["A2"].font = banner_font
    ws_cover["A2"].alignment = top_wrap
    ws_cover.row_dimensions[2].height = 44

    row = 4
    ws_cover.cell(row, 1, "一、交付说明").font = Font(name="Microsoft YaHei", size=12, bold=True, color="1F4E78")
    row += 1
    intro_lines = [
        ("生成脚本", "ad-dashboard/make_action_excel.py（新增脚本，未修改 run_diagnostics.py、dashboard.py 等任何既有代码；在 ad-dashboard/ 目录或任意目录执行 python3 make_action_excel.py 均可重新生成）"),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "（脚本运行本机时间）"),
        ("数据窗口", f"{START_DATE} 至 {END_DATE}，共 {WINDOW_DAYS} 天；快照日期 {SNAPSHOT_DATE}；index.html 记录捕获时间 2026-12-21T22:14（Asia/Shanghai）"),
        ("数据来源", "data/diagnostics.json（run_diagnostics.py 产物，994 个活动）、01_campaigns.csv（994 行）、03_keywords_top400.csv（400 行）、04_search_terms_top400.csv（206 行）；原始来源为领星 ERP MCP（ad_campaign_report 等，负责人 AI推广 uid=10890521，店铺 B-US，profile_id=415169050384855）"),
        ("口径声明", "ACOS/ROAS/CTR/CVR/CPC 全部直接读取上述文件的既有数值，未重新计算、未改变口径；规则阈值与 run_diagnostics.py 完全一致（见下方规则表及各 sheet 第 3 行）。CSV 中 acos=99999999 是源系统对零销售额/零订单的哨兵值（ACOS 分母为 0），本清单保留原值并在理由中标注。"),
        ("金额单位", "美元（USD）；ACOS/CTR/CVR 列单位为百分数数值（如 27.61 表示 27.61%），沿用 CSV 原始格式，未做 ×100 转换。"),
    ]
    for label, text in intro_lines:
        ws_cover.cell(row, 1, label).font = Font(name="Microsoft YaHei", size=10, bold=True)
        ws_cover.cell(row, 1).alignment = top_wrap
        ws_cover.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        c = ws_cover.cell(row, 2, text)
        c.font = data_font
        c.alignment = top_wrap
        ws_cover.row_dimensions[row].height = max(30, 15 * (1 + len(text) // 90))
        row += 1

    row += 1
    ws_cover.cell(row, 1, "二、规则口径与 sheet 分流（阈值与 run_diagnostics.py 一致，可复核）").font = Font(name="Microsoft YaHei", size=12, bold=True, color="1F4E78")
    row += 1
    rule_header = ["规则ID", "级别/优先级", "适用对象与阈值", "建议动作（run_diagnostics.py 原文口径）", "落点 sheet"]
    for j, h in enumerate(rule_header, 1):
        c = ws_cover.cell(row, j, h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = center
        c.border = border
    row += 1
    rule_table = [
        ("R_HIGH_ACOS", "critical / P0", "活动：acos≥50 且 spends≥100（L47）", "立即停投，或基础竞价下调 40%-50%，并加否定词", "03_暂停活动"),
        ("R_WARN_ACOS", "warn / P1", "活动：elif 分支 acos≥40 且 spends≥50（L54；含 acos≥50 但花费 50~100 者）", "基础竞价下调 20%-30%，排查高 ACOS 关键词并否定", "04_降竞价"),
        ("R_NO_CONV", "critical / P0", "活动：clicks≥20 且 orders<1（L70）", "排查 Listing 可售/价格、词与人的匹配、差评 QA，控预算", "05_排查_Listing与流量"),
        ("R_LOW_CTR", "warn / P1", "SP 活动：impr≥5000 且 ctr<0.30（L78）", "主图 A/B test、标题前置卖点、对比竞品价格", "05_排查_Listing与流量"),
        ("R_ZERO_SPENDS_ENABLED", "warn / P1", "活动：state=enabled 且 spends<0.01（L62）", "检查预算耗尽/词暂停/竞价底价/Listing 下架或购物车", "05_排查_Listing与流量"),
        ("R_NO_PORTFOLIO", "info / P2", "活动：未分组 Portfolio 且 spends>0（L86）", "按品类/季节归入 Portfolio", "09_Portfolio归类"),
        ("R_RESUME_OPPORTUNITY", "pos / P2", "暂停活动：state=paused、roas≥4、spends≥30（L94）", "恢复投放", "07_恢复投放"),
        ("R_GOOD_ROAS", "pos / P2", "活动：roas≥5、spends≥50、acos≤20（L102）", "日预算 +20%-30%，或新建相似活动扩量", "06_加预算"),
        ("R_BAD_KEYWORDS", "critical / P0", "关键词（03）：acos≥60 且 spends≥20（L113）", "否定该词，或下调竞价约 40%", "02_否定关键词"),
        ("R_ZERO_CONV_KEYWORDS", "warn / P1", "关键词（03）：clicks≥10、orders<1、spends≥5（L114）", "下调竞价或否定", "04_降竞价"),
        ("R_GOOD_KEYWORDS", "pos / P2", "关键词（03）：roas≥8 且 spends≥20（L115）", "新建 Exact 广告组/关键词，提价抢顶部位置", "08_加Exact扩量"),
        ("R_BAD_SEARCH_TERMS", "critical / P0", "搜索词（04）：acos≥60 且 spends≥15（L151）", "加 Negative Phrase / Negative Exact 否定", "01_否定搜索词"),
        ("R_GOOD_SEARCH_TERMS", "pos / P2", "搜索词（04）：roas≥8 且 spends≥15（L152）", "转成 Exact Match 关键词", "08_加Exact扩量"),
    ]
    for rec in rule_table:
        for j, v in enumerate(rec, 1):
            c = ws_cover.cell(row, j, v)
            c.font = data_font
            c.alignment = top_wrap
            c.border = border
        ws_cover.row_dimensions[row].height = 30
        row += 1

    row += 1
    ws_cover.cell(row, 1, "三、Sheet 目录与数据行数").font = Font(name="Microsoft YaHei", size=12, bold=True, color="1F4E78")
    row += 1
    for j, h in enumerate(["Sheet 名", "内容", "数据行数"], 1):
        c = ws_cover.cell(row, j, h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = center
        c.border = border
    row += 1
    for key, sheet_name, title, note, _at in SHEETS:
        ws_cover.cell(row, 1, sheet_name).font = data_font
        ws_cover.cell(row, 2, title).font = data_font
        ws_cover.cell(row, 3, len(rows_by_sheet[key])).font = data_font
        for j in (1, 2, 3):
            ws_cover.cell(row, j).border = border
            ws_cover.cell(row, j).alignment = top_wrap
        row += 1

    row += 1
    ws_cover.cell(row, 1, "四、已知局限与数据质量说明").font = Font(name="Microsoft YaHei", size=12, bold=True, color="1F4E78")
    row += 1
    limitations = [
        "1. 仅使用仓库内已有快照，未调用领星/SIF/Sorftime 外部 MCP（当前运行时未授权）；未做 SIF bought_in_past_month 交叉校验，结论按快照原样交付，数据截止 2026-12-21。",
        "2. 行级清单仅覆盖 Top400 导出：03 文件 400 个关键词、04 文件实际 206 行（其中 113 行 ads_object=keyword 的顾客搜索词、93 行 ads_object=target 的 ASIN/自动定向表达式），不代表账户全量关键词/搜索词；活动级覆盖 01 文件全量 994 个活动。",
        "3. diagnostics.json 由 run_diagnostics.py 读取 data/ad_detail_data.json 生成；该原始 JSON 当前不在仓库 data/ 目录，本次未重跑诊断。活动级建议直接引用 diagnostics.json 已交付结果；行级建议由本脚本按相同阈值在 CSV 上逐行计算。两者覆盖的数据集合不同（全量原始 JSON vs Top400 CSV），聚合卡片数与逐行条数不要求相等。",
        "4. 源数据没有关键词/活动当前竞价（bid）绝对值字段，只有平均 CPC；因此降竞价只给规则中的降幅比例（20%-30% / 约40% / 40%-50%），不编造目标出价。加预算金额区间为按现行 daily_budget 的算术测算，已标注「测算值」。",
        "5. 04 表 ads_object=target 的行是商品/自动定向表达式而非顾客实际搜索词，已在对象层级标注并改写动作，执行时需人工到 Amazon 后台核对，不能把 JSON 表达式直接作为搜索词否定。",
        "6. 同一关键词同时命中 R_BAD_KEYWORDS 与 R_ZERO_CONV_KEYWORDS 时只进入 02_否定关键词（去重）；diagnostics.json 中已下钻为逐行清单的 5 个聚合规则不再作为活动行重复输出。",
        "7. 本脚本只新增文件，不修改 run_diagnostics.py、dashboard.py、既有 HTML 报告及历史存档数字；生成的 xlsx 为新产物。",
    ]
    for text in limitations:
        ws_cover.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        c = ws_cover.cell(row, 1, text)
        c.font = data_font
        c.alignment = top_wrap
        ws_cover.row_dimensions[row].height = max(28, 15 * (1 + len(text) // 95))
        row += 1

    # ---------- 各动作 sheet
    for key, sheet_name, title, note, _at in SHEETS:
        ws = wb.create_sheet(sheet_name)
        ncol = len(COLUMNS)
        last_col_letter = get_column_letter(ncol)

        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
        c = ws.cell(1, 1, f"{title}（共 {len(rows_by_sheet[key])} 行）")
        c.font = title_font
        ws.row_dimensions[1].height = 24

        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncol)
        c = ws.cell(2, 1, PROVENANCE)
        c.font = banner_font
        c.alignment = top_wrap
        ws.row_dimensions[2].height = 42

        ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=ncol)
        c = ws.cell(3, 1, note)
        c.font = note_font
        c.fill = note_fill
        c.alignment = top_wrap
        ws.row_dimensions[3].height = 32

        header_row = 4
        for j, (ck, label, width, numfmt) in enumerate(COLUMNS, 1):
            c = ws.cell(header_row, j, label)
            c.font = header_font
            c.fill = header_fill
            c.alignment = center
            c.border = border
            ws.column_dimensions[get_column_letter(j)].width = width
        ws.row_dimensions[header_row].height = 30

        for i, row_data in enumerate(rows_by_sheet[key], start=header_row + 1):
            for j, (ck, label, width, numfmt) in enumerate(COLUMNS, 1):
                v = row_data.get(ck, "")
                c = ws.cell(i, j, v if v != "" else None)
                c.font = data_font
                c.border = border
                if ck in ("action", "reason", "campaign", "ad_group", "target",
                          "triggered_kw", "raw", "rule", "source"):
                    c.alignment = top_wrap
                elif ck == "priority":
                    pf, pfont = pri_fills.get(v, (None, data_font))
                    if pf:
                        c.fill = pf
                        c.font = pfont
                    c.alignment = center
                else:
                    c.alignment = Alignment(vertical="top")
                if numfmt and isinstance(v, (int, float)):
                    c.number_format = numfmt

        last_row = header_row + len(rows_by_sheet[key])
        ws.freeze_panes = "A5"
        ws.auto_filter.ref = f"A{header_row}:{last_col_letter}{last_row}"

    wb.properties.title = "广告操作建议清单 2026-11-22_2026-12-21"
    wb.properties.creator = "ad-dashboard/make_action_excel.py"
    wb.save(OUT_XLSX)

    # ============================================================ 控制台摘要
    print("=" * 78)
    print(f"已生成: {OUT_XLSX}")
    print(f"文件大小: {OUT_XLSX.stat().st_size / 1024:.1f} KB")
    print(f"数据窗口: {START_DATE} ~ {END_DATE}（{WINDOW_DAYS} 天）")
    print("-" * 78)
    total = 0
    for key, sheet_name, title, _note, _at in SHEETS:
        n = len(rows_by_sheet[key])
        total += n
        print(f"\n【{sheet_name}】{n} 行 —— {title}")
        for r in rows_by_sheet[key][:3]:
            target = r["target"]
            if len(str(target)) > 34:
                target = str(target)[:34] + "…"
            action = str(r["action"])
            if len(action) > 70:
                action = action[:70] + "…"
            print(f"  [{r['priority']}] {r['campaign']} | {r['ad_group']} | {target}")
            print(f"        → {action}")
    print("-" * 78)
    print(f"动作清单总行数: {total}")
    if skipped_aggregated:
        print("活动级聚合规则下钻跳过计数（已由逐行 sheet 覆盖）: "
              + ", ".join(f"{k}×{v}" for k, v in sorted(skipped_aggregated.items())))
    print("=" * 78)


if __name__ == "__main__":
    main()
