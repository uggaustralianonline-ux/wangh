#!/usr/bin/env python3
"""广告运营看板 — B-US / AI推广

数据来源：领星 ERP MCP
- ad_campaign_report  (rule_uid=10890521, profile_ids=["415169050384855"])
- ad_portfolio_report_shop (profile_ids=["415169050384855"])

输入：data/snapshots/*.json (每日快照)
输出：index.html + dashboard_data.json
"""

from __future__ import annotations

import html
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SNAPSHOT_DIR = ROOT / "data" / "snapshots"
ECHARTS_JS = ROOT / "echarts.min.js"
DASHBOARD_RUNTIME_JS = ROOT / "dashboard_runtime.js"
DASHBOARD_HTML = ROOT / "index.html"
DASHBOARD_DATA = ROOT / "dashboard_data.json"

DASHBOARD_TITLE = "广告运营看板 · B-US · AI推广"
DASHBOARD_SUBTITLE = "领星 ERP 数据源 · 近 30 天滚动快照"
TIMEZONE_LABEL = "Asia/Shanghai"
DEFAULT_RANGE = "30D"


# ---------- helpers ----------

def f(value) -> float:
    """Safely convert MCP string to float."""
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def fmt_money(value: float) -> str:
    return f"${value:,.0f}"


def fmt_pct(value: float) -> str:
    return f"{value:.2f}%"


def fmt_int(value: float) -> str:
    return f"{int(value):,}"


# ---------- snapshot load ----------

def load_snapshot(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


def read_sources() -> list[dict]:
    """Return all snapshots sorted by date desc."""
    paths = sorted(SNAPSHOT_DIR.glob("*.json"), reverse=True) if SNAPSHOT_DIR.exists() else []
    return [load_snapshot(p) for p in paths] if paths else []


# ---------- payload building ----------

def portfolio_stats(snapshot: dict) -> list[dict]:
    """Aggregate portfolio-level stats from campaign rows."""
    campaigns = snapshot.get("campaigns", [])
    grouped: dict[str, dict] = defaultdict(lambda: {
        "portfolio_id": "",
        "portfolio_name": "",
        "campaign_count": 0,
        "spends": 0.0,
        "sales": 0.0,
        "orders": 0,
        "acos_raw": 0.0,
    })
    for c in campaigns:
        pf_id = c.get("portfolio_id") or ""
        pf_name = c.get("portfolio_name") or "(未分组)"
        key = pf_id or pf_name
        item = grouped[key]
        item["portfolio_id"] = pf_id
        item["portfolio_name"] = pf_name
        item["campaign_count"] += 1
        item["spends"] += f(c.get("spends"))
        item["sales"] += f(c.get("sales"))
        item["orders"] += int(f(c.get("orders")))

    out = []
    for item in grouped.values():
        item["acos"] = (item["spends"] / item["sales"] * 100) if item["sales"] > 0 else 0.0
        item["roas"] = (item["sales"] / item["spends"]) if item["spends"] > 0 else 0.0
        out.append(item)
    out.sort(key=lambda x: x["spends"], reverse=True)
    return out


def type_stats(snapshot: dict) -> list[dict]:
    """Spend mix by sponsored_type."""
    campaigns = snapshot.get("campaigns", [])
    grouped: dict[str, dict] = defaultdict(lambda: {"type": "", "spends": 0.0, "sales": 0.0, "orders": 0, "count": 0})
    for c in campaigns:
        t = (c.get("sponsored_type") or "other").lower()
        item = grouped[t]
        item["type"] = t
        item["spends"] += f(c.get("spends"))
        item["sales"] += f(c.get("sales"))
        item["orders"] += int(f(c.get("orders")))
        item["count"] += 1
    out = list(grouped.values())
    out.sort(key=lambda x: x["spends"], reverse=True)
    return out


def top_campaigns(snapshot: dict, limit: int = 15) -> list[dict]:
    campaigns = snapshot.get("campaigns", [])
    rows = []
    for c in campaigns:
        spends = f(c.get("spends"))
        sales = f(c.get("sales"))
        acos = (spends / sales * 100) if sales > 0 else 0.0
        rows.append({
            "campaign_id": c.get("campaign_id") or "",
            "name": c.get("name") or "",
            "sponsored_type": (c.get("sponsored_type") or "other").lower(),
            "portfolio_name": c.get("portfolio_name") or "(未分组)",
            "spends": spends,
            "sales": sales,
            "orders": int(f(c.get("orders"))),
            "acos": acos,
            "roas": f(c.get("roas")) or 0.0,
            "state": c.get("state") or "",
        })
    rows.sort(key=lambda x: x["spends"], reverse=True)
    return rows[:limit]


def risk_campaigns(snapshot: dict, acos_threshold: float = 40.0, min_spends: float = 5.0, limit: int = 30) -> list[dict]:
    """High-ACOS campaigns that actually spend."""
    campaigns = snapshot.get("campaigns", [])
    rows = []
    for c in campaigns:
        spends = f(c.get("spends"))
        sales = f(c.get("sales"))
        acos = (spends / sales * 100) if sales > 0 else (999.0 if spends > min_spends else 0.0)
        if spends >= min_spends and acos >= acos_threshold:
            rows.append({
                "campaign_id": c.get("campaign_id") or "",
                "name": c.get("name") or "",
                "sponsored_type": (c.get("sponsored_type") or "other").lower(),
                "portfolio_name": c.get("portfolio_name") or "(未分组)",
                "spends": spends,
                "sales": sales,
                "acos": acos,
                "roas": f(c.get("roas")) or 0.0,
                "orders": int(f(c.get("orders"))),
            })
    rows.sort(key=lambda x: x["spends"], reverse=True)
    return rows[:limit]


def report_range_dates(report_range: str, fallback_date: str) -> list[str]:
    """把快照 report_range（'2026-12-01 - 2026-12-30'）展开为逐日日期列表。"""
    try:
        left, right = (part.strip() for part in report_range.split(" - ", 1))
        start = datetime.strptime(left, "%Y-%m-%d").date()
        end = datetime.strptime(right, "%Y-%m-%d").date()
        dates: list[str] = []
        cur = start
        while cur <= end:
            dates.append(cur.isoformat())
            cur += timedelta(days=1)
        return dates
    except (ValueError, AttributeError):
        return [fallback_date] if fallback_date else []


def make_dashboard_payload(snapshots: list[dict]) -> dict:
    # 当前只用最新一个快照（单次 30D 窗口快照）
    snap = snapshots[0] if snapshots else {}

    summary = snap.get("summary", {}) or {}
    campaigns = snap.get("campaigns", [])
    n_campaigns = len(campaigns)
    # 剔除汇总行（没有 campaign_id 的那条已在 load 时过滤）

    spends = f(summary.get("spends"))
    sales = f(summary.get("sales"))
    orders = int(f(summary.get("orders")))
    clicks = int(f(summary.get("clicks")))
    impressions = int(f(summary.get("impressions")))
    acos = f(summary.get("acos")) or (spends / sales * 100 if sales > 0 else 0.0)
    roas = f(summary.get("roas")) or (sales / spends if spends > 0 else 0.0)
    ctr = f(summary.get("ctr"))
    cpc = f(summary.get("cpc"))
    cvr = f(summary.get("cvr"))
    cpa = f(summary.get("cpa"))

    pf_rows = portfolio_stats(snap)
    type_rows = type_stats(snap)
    top_rows = top_campaigns(snap)
    risk_rows = risk_campaigns(snap)

    snap_date = snap.get("snapshot_date", "")
    captured_at = snap.get("captured_at", "")
    report_range = snap.get("report_range", "")

    source_snippets = {
        "portfolioAcos": """portfolio_rows = aggregate campaigns by portfolio_name
for each portfolio: sum spends, sales, orders; ACOS = spends/sales*100
sort by spends desc, filter portfolios with spends > 0""",
        "campaignTopSpends": """filter rows where campaign_id is present
sort by spends desc, take top 15
rows include portfolio_name, sponsored_type, ACOS, ROAS""",
        "typeMix": """group campaigns by sponsored_type
sum spends per type, calculate ACOS per type
types: sp (商品推广), sb/hsa (品牌/标题), sd (展示)""",
        "portfolioTable": """same aggregation as portfolioAcos
rows = portfolio_name, campaign_count, spends, sales, orders, ACOS, ROAS
sorted by spends desc, all rows (no limit)""",
        "riskCampaignTable": """filter campaigns with spends >= $5 AND ACOS >= 40%
sort by spends desc, cap at 30 rows
highlight high ACOS (>=60%)""",
    }

    available_dates = report_range_dates(report_range, snap_date)

    return {
        "title": DASHBOARD_TITLE,
        "subtitle": DASHBOARD_SUBTITLE,
        "timezone": TIMEZONE_LABEL,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "reportRange": report_range,
        "ownerName": snap.get("owner_name", "AI推广"),
        "ownerUid": snap.get("owner_uid", ""),
        "store": snap.get("store", "B-US"),
        "freshness": {
            "latestDataDate": snap_date,
            "latestCapturedAt": captured_at,
            "source": "LingXing-MCP ad_campaign_report + ad_portfolio_report_shop",
        },
        "availableDates": available_dates,
        "defaultRange": DEFAULT_RANGE,
        "kpis": [
            {
                "id": "spends",
                "label": "广告花费",
                "value": fmt_money(spends),
                "delta": f"{n_campaigns} 活动",
                "detail": f"ACOS {fmt_pct(acos)}",
            },
            {
                "id": "sales",
                "label": "广告销售额",
                "value": fmt_money(sales),
                "delta": f"ROAS {roas:.2f}",
                "detail": f"来自 {len(pf_rows)} 个 Portfolio",
            },
            {
                "id": "acos",
                "label": "ACOS",
                "value": fmt_pct(acos),
                "delta": fmt_pct(f(summary.get("direct_acos")) or 0),
                "detail": "ACOS / 直接 ACOS",
            },
            {
                "id": "roas",
                "label": "ROAS",
                "value": f"{float(roas):.2f}",
                "delta": fmt_pct(cvr),
                "detail": f"CVR {fmt_pct(cvr)}",
            },
            {
                "id": "orders",
                "label": "广告订单",
                "value": fmt_int(orders),
                "delta": f"CPC ${cpc}",
                "detail": f"CPA ${cpa}",
            },
            {
                "id": "clicks",
                "label": "点击 / 曝光",
                "value": f"{fmt_int(clicks)}",
                "delta": f"CTR {fmt_pct(ctr)}",
                "detail": f"曝光 {fmt_int(impressions)}",
            },
        ],
        "datasets": {
            "portfolios": pf_rows,
            "typeMix": type_rows,
            "topCampaigns": top_rows,
            "riskCampaigns": risk_rows,
        },
        "sourceSnippets": source_snippets,
    }


# ---------- render helpers ----------

def js_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def json_script(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def render_kpi_block(block: dict) -> str:
    return f"""
    <section class="kpi-tile" id="{html.escape(block['id'])}">
      <p>{html.escape(block['label'])}</p>
      <strong>{html.escape(block['value'])}</strong>
      <span>{html.escape(block['delta'])}</span>
      <small>{html.escape(block['detail'])}</small>
    </section>
    """


def render_panel_actions(block: dict) -> str:
    edit = ""
    edit_command = ""
    if len(block.get("allowed_types", [])) > 1:
        options = "\n".join(
            f'<option value="{html.escape(kind)}"{" selected" if kind == block.get("initial_type") else ""}>{html.escape(kind)}</option>'
            for kind in block["allowed_types"]
        )
        edit_command = f"""<button onclick="toggleEdit('{html.escape(block['chart_id'])}')">Edit</button>"""
        edit = f"""
        <div class="edit-panel" id="edit-{html.escape(block['chart_id'])}">
          <label for="select-{html.escape(block['chart_id'])}">Type</label>
          <select id="select-{html.escape(block['chart_id'])}" onchange="setChartType('{html.escape(block['chart_id'])}', this.value)">
            {options}
          </select>
        </div>
        """
    return f"""
    <div class="chart-actions">
      {edit}
      <div class="toolbox">
        <button class="tool-button" aria-label="Panel actions" onclick="toggleMenu('{html.escape(block['chart_id'])}')"><span class="dot"></span><span class="dot"></span><span class="dot"></span></button>
        <div class="menu" id="menu-{html.escape(block['chart_id'])}">
          {edit_command}
          <button onclick="viewSource('{html.escape(block['source_key'])}')">View Data Source</button>
        </div>
      </div>
    </div>
    """


def infer_panel_span(block: dict) -> int:
    if block.get("span") is not None:
        span = int(block["span"])
        return span if span in (4, 6, 12) else 6
    if block["kind"] == "table":
        return 12
    if block["kind"] == "chart":
        chart_type = str(block.get("initial_type") or "")
        dense_chart = chart_type in {"heatmap", "scatter"}
        many_categories = int(block.get("category_count") or 0) > 8
        return 12 if dense_chart or many_categories else 6
    if block["kind"] == "note":
        return 4 if block.get("compact") else 6
    return 6


def panel_span_attr(block: dict) -> str:
    return f'data-span="{infer_panel_span(block)}"'


def render_chart_block(block: dict) -> str:
    return f"""
    <section class="dashboard-panel chart-panel" {panel_span_attr(block)} id="{html.escape(block['id'])}">
      <header>
        <div>
          <h2>{html.escape(block['title'])}</h2>
          <p>{html.escape(block['subtitle'])}</p>
        </div>
        {render_panel_actions(block)}
      </header>
      <div class="chart" id="{html.escape(block['chart_id'])}" role="img" aria-label="{html.escape(block['title'])}"></div>
      <footer>{html.escape(block['unit'])} | {html.escape(block['source_context'])}</footer>
    </section>
    """


def render_table_block(block: dict) -> str:
    columns = block["columns"]
    head = "".join(f"<th>{html.escape(col['label'])}</th>" for col in columns)
    return f"""
    <section class="dashboard-panel table-panel" {panel_span_attr(block)} id="{html.escape(block['id'])}">
      <header>
        <div>
          <h2>{html.escape(block['title'])}</h2>
          <p>{html.escape(block['subtitle'])}</p>
        </div>
        <div class="toolbox">
          <button class="tool-button" aria-label="Panel actions" onclick="toggleMenu('{html.escape(block['source_key'])}')"><span class="dot"></span><span class="dot"></span><span class="dot"></span></button>
          <div class="menu" id="menu-{html.escape(block['source_key'])}">
            <button onclick="viewSource('{html.escape(block['source_key'])}')">View Data Source</button>
          </div>
        </div>
      </header>
      <div class="table-scroll">
        <table id="{html.escape(block['table_id'])}">
          <thead><tr>{head}</tr></thead>
          <tbody></tbody>
        </table>
      </div>
      <footer>{html.escape(block['source_context'])}</footer>
    </section>
    """


def render_note_block(block: dict) -> str:
    return f"""
    <section class="dashboard-note" {panel_span_attr(block)} id="{html.escape(block['id'])}">
      <strong>{html.escape(block['title'])}</strong>
      <span>{html.escape(block['body'])}</span>
    </section>
    """


def build_dashboard_blocks(payload: dict) -> list[dict]:
    blocks = []
    blocks.extend({"kind": "kpi", **kpi} for kpi in payload["kpis"])
    blocks.extend([
        {
            "kind": "chart",
            "id": "panel-portfolio-acos",
            "chart_id": "portfolioAcos",
            "source_key": "portfolioAcos",
            "title": "Portfolio ACOS 排名",
            "subtitle": "按花费排序 · 蓝色 = ACOS < 35% · 橙色 = 35–60% · 红色 = ≥ 60%",
            "unit": "USD / %",
            "source_context": "Source: LingXing campaign_report, AI推广 · 近30天",
            "allowed_types": ["bar"],
            "initial_type": "bar",
            "span": 12,
        },
        {
            "kind": "chart",
            "id": "panel-campaign-top-spends",
            "chart_id": "campaignTopSpends",
            "source_key": "campaignTopSpends",
            "title": "活动花费 Top 15",
            "subtitle": "ACOS 热力色阶 · 悬停看详细指标",
            "unit": "USD",
            "source_context": "Source: LingXing campaign_report, AI推广 · 近30天",
            "allowed_types": ["bar"],
            "initial_type": "bar",
            "span": 12,
        },
        {
            "kind": "chart",
            "id": "panel-type-mix",
            "chart_id": "typeMix",
            "source_key": "typeMix",
            "title": "广告类型花费分布",
            "subtitle": "SP = 商品推广 · HSA/SB = 品牌/标题 · SD = 展示",
            "unit": "USD",
            "source_context": "Source: LingXing campaign_report, AI推广 · 近30天",
            "allowed_types": ["pie", "bar"],
            "initial_type": "pie",
            "span": 6,
        },
        {
            "kind": "table",
            "id": "panel-portfolio-table",
            "table_id": "portfolioTable",
            "source_key": "portfolioTable",
            "title": "Portfolio 健康度汇总",
            "subtitle": "按花费排序 · 全部 Portfolio",
            "source_context": "Source: LingXing campaign_report, AI推广 · 近30天",
            "columns": [
                {"field": "portfolio_name", "label": "Portfolio"},
                {"field": "campaign_count", "label": "活动数", "numeric": True},
                {"field": "spends", "label": "花费", "numeric": True, "format": "money"},
                {"field": "sales", "label": "销售额", "numeric": True, "format": "money"},
                {"field": "orders", "label": "订单", "numeric": True},
                {"field": "acos", "label": "ACOS", "numeric": True, "format": "pct"},
                {"field": "roas", "label": "ROAS", "numeric": True, "format": "roas"},
            ],
        },
        {
            "kind": "table",
            "id": "panel-risk-table",
            "table_id": "riskCampaignTable",
            "source_key": "riskCampaignTable",
            "title": "⚠️ 高风险活动清单",
            "subtitle": "ACOS ≥ 40% 且花费 ≥ $5 · 按花费排序",
            "source_context": "Source: LingXing campaign_report, AI推广 · 近30天",
            "columns": [
                {"field": "name", "label": "活动名称", "long_text": True},
                {"field": "sponsored_type", "label": "类型"},
                {"field": "portfolio_name", "label": "Portfolio"},
                {"field": "spends", "label": "花费", "numeric": True, "format": "money"},
                {"field": "sales", "label": "销售额", "numeric": True, "format": "money"},
                {"field": "acos", "label": "ACOS", "numeric": True, "format": "pct", "warn": True},
                {"field": "roas", "label": "ROAS", "numeric": True, "format": "roas"},
                {"field": "orders", "label": "订单", "numeric": True},
            ],
        },
        {
            "kind": "note",
            "id": "source-note",
            "title": "数据源说明",
            "body": f"本看板数据来自领星 ERP MCP 的 ad_campaign_report（负责人 AI推广, uid=10890521, 店铺 B-US, profile_id=415169050384855）和 ad_portfolio_report_shop。内联兜底快照报告窗口 {payload['reportRange']}（取自快照 report_range，首尾含）。7/14/30 天切换由 fetch_daily.py 按天拉取活动级核心指标至 data/daily/（该目录已 gitignore），通过 HTTP 访问时页面端按所选窗口实时汇总；双击打开 index.html（file://）时不抓取外部 JSON，仅展示内联 30 天快照，不会白屏。注意当天分区在领星报告中可能尚未结算（花费/点击为 0），属数据时效问题，不做填数。",
            "compact": False,
        },
    ])
    return blocks


def render_dashboard_blocks(blocks: list[dict]) -> str:
    kpis = "\n".join(render_kpi_block(block) for block in blocks if block["kind"] == "kpi")
    panels = []
    for block in blocks:
        if block["kind"] == "chart":
            panels.append(render_chart_block(block))
        elif block["kind"] == "table":
            panels.append(render_table_block(block))
        elif block["kind"] == "note":
            panels.append(render_note_block(block))
    return f"""
    <section class="kpi-grid">{kpis}</section>
    <section class="panel-grid">{"".join(panels)}</section>
    """


ANALYSIS_LOGIC = """Analysis logic
- read_sources() loads all JSON snapshots from data/snapshots/, uses newest one as inline fallback payload.
- fetch_daily.py pulls per-day campaign core metrics into data/daily/YYYY-MM-DD.json (incremental,
  pagination-complete, summary-vs-rows reconciled) and builds data/daily/index.json with 7/14/30 sums.
- Over HTTP the page fetches index.json + daily files and aggregates in the browser for 7D/14D/30D;
  over file:// it keeps the inline 30D snapshot as the only available view (no white screen).
- Window aggregation: sum campaign-day rows by campaign_id, then group by portfolio / sponsored_type;
  ACOS = spends/sales*100, ROAS = sales/spends; top campaigns by spends top 15;
  risk campaigns: spends >= $5 AND ACOS >= 40%, capped at 30.
- Snapshot vs daily sums can differ because LingXing restates recent days (T+0 partition unsettled).
  Never force the numbers to match; disclose the data version and diffs."""


# 7/14/30 天真实切换的浏览器端逻辑（普通字符串，原样注入 chart_js；勿改成 f-string）。
# HTTP 下加载 data/daily/index.json + 逐日文件并在页面端汇总；
# file:// 下不发 fetch，7D/14D 禁用并提示，30D 继续使用内联 dashboardPayload 兜底。
DAILY_RUNTIME_JS = r"""
    const dailyView = { mode: "inline", docs: [], index: null, loadMs: 0, bytes: 0, cache: {} };

    function dailyNum(value) {
      const n = parseFloat(String(value == null ? 0 : value).replace(/,/g, ""));
      return Number.isFinite(n) ? n : 0;
    }
    function dailyMoney0(v) { return "$" + Math.round(v).toLocaleString("en-US"); }
    function dailyInt(v) { return Math.round(v).toLocaleString("en-US"); }
    function dailyPct2(v) { return (Math.round(v * 100) / 100).toFixed(2) + "%"; }
    function dailyRatio2(v) { return (Math.round(v * 100) / 100).toFixed(2); }
    function dailyMoney2(v) { return "$" + (Math.round(v * 100) / 100).toFixed(2); }

    function aggregateDailyWindow(start, end) {
      const cacheKey = start + "|" + end;
      if (dailyView.cache[cacheKey]) return dailyView.cache[cacheKey];

      const docs = dailyView.docs.filter((d) => d.date >= start && d.date <= end);
      const totals = { spends: 0, sales: 0, orders: 0, clicks: 0, impressions: 0, ad_units: 0 };
      const campMap = new Map();
      let rowCount = 0;

      docs.forEach((doc) => {
        (doc.rows || []).forEach((r) => {
          rowCount += 1;
          const m = {
            spends: dailyNum(r.spends), sales: dailyNum(r.sales), orders: dailyNum(r.orders),
            clicks: dailyNum(r.clicks), impressions: dailyNum(r.impressions), ad_units: dailyNum(r.ad_units)
          };
          Object.keys(totals).forEach((k) => { totals[k] += m[k]; });

          const cid = r.campaign_id || "";
          let c = campMap.get(cid);
          if (!c) {
            c = {
              campaign_id: cid, name: r.name || "",
              sponsored_type: (r.sponsored_type || "other").toLowerCase(),
              portfolio_id: r.portfolio_id || "", portfolio_name: r.portfolio_name || "(未分组)",
              state: r.state || "",
              spends: 0, sales: 0, orders: 0, clicks: 0, impressions: 0, ad_units: 0
            };
            campMap.set(cid, c);
          } else {
            // 活动名/Portfolio/类型/状态在窗口内可能变更，取窗口内最新一天（docs 按日期升序）
            if (r.name) c.name = r.name;
            if (r.portfolio_name) c.portfolio_name = r.portfolio_name;
            if (r.portfolio_id) c.portfolio_id = r.portfolio_id;
            if (r.sponsored_type) c.sponsored_type = String(r.sponsored_type).toLowerCase();
            if (r.state) c.state = r.state;
          }
          Object.keys(totals).forEach((k) => { c[k] += m[k]; });
        });
      });

      const portfolios = new Map();
      const typeMix = new Map();
      campMap.forEach((c) => {
        c.acos = c.sales > 0 ? (c.spends / c.sales) * 100 : 0;
        c.roas = c.spends > 0 ? c.sales / c.spends : 0;

        const pfKey = c.portfolio_id || c.portfolio_name;
        let p = portfolios.get(pfKey);
        if (!p) {
          p = { portfolio_id: c.portfolio_id, portfolio_name: c.portfolio_name,
                campaign_count: 0, spends: 0, sales: 0, orders: 0 };
          portfolios.set(pfKey, p);
        }
        p.campaign_count += 1;
        p.spends += c.spends; p.sales += c.sales; p.orders += c.orders;

        const tKey = c.sponsored_type || "other";
        let t = typeMix.get(tKey);
        if (!t) {
          t = { type: tKey, spends: 0, sales: 0, orders: 0, count: 0 };
          typeMix.set(tKey, t);
        }
        t.spends += c.spends; t.sales += c.sales; t.orders += c.orders; t.count += 1;
      });

      const pfRows = Array.from(portfolios.values()).map((p) => ({
        ...p,
        acos: p.sales > 0 ? (p.spends / p.sales) * 100 : 0,
        roas: p.spends > 0 ? p.sales / p.spends : 0
      })).sort((a, b) => b.spends - a.spends);

      const typeRows = Array.from(typeMix.values()).sort((a, b) => b.spends - a.spends);
      const campRows = Array.from(campMap.values());
      const topRows = campRows.slice().sort((a, b) => b.spends - a.spends).slice(0, 15);
      const riskRows = campRows
        .filter((c) => c.spends >= 5 && c.acos >= 40)
        .sort((a, b) => b.spends - a.spends)
        .slice(0, 30);

      const spends = totals.spends, sales = totals.sales, clicks = totals.clicks;
      const impressions = totals.impressions, orders = totals.orders;
      const agg = {
        start, end,
        kpi: {
          spends, sales, orders, clicks, impressions, ad_units: totals.ad_units,
          acos: sales > 0 ? (spends / sales) * 100 : 0,
          roas: spends > 0 ? sales / spends : 0,
          ctr: impressions > 0 ? (clicks / impressions) * 100 : 0,
          cpc: clicks > 0 ? spends / clicks : 0,
          cvr: clicks > 0 ? (orders / clicks) * 100 : 0,
          cpa: orders > 0 ? spends / orders : 0
        },
        datasets: { portfolios: pfRows, typeMix: typeRows, topCampaigns: topRows, riskCampaigns: riskRows },
        meta: { days: docs.length, rowCount, campaignCount: campMap.size, portfolioCount: pfRows.length }
      };
      dailyView.cache[cacheKey] = agg;
      return agg;
    }

    function setKpiTile(id, value, delta, detail) {
      const tile = document.getElementById(id);
      if (!tile) return;
      const strong = tile.querySelector("strong");
      const span = tile.querySelector("span");
      const small = tile.querySelector("small");
      if (strong) strong.textContent = value;
      if (span) span.textContent = delta;
      if (small) small.textContent = detail;
    }

    function renderDailyKpis(agg) {
      const k = agg.kpi;
      const m = agg.meta;
      setKpiTile("spends", dailyMoney0(k.spends), dailyInt(m.campaignCount) + " 活动", "ACOS " + dailyPct2(k.acos));
      setKpiTile("sales", dailyMoney0(k.sales), "ROAS " + dailyRatio2(k.roas), dailyInt(m.portfolioCount) + " 个 Portfolio");
      setKpiTile("acos", dailyPct2(k.acos), "ROAS " + dailyRatio2(k.roas), "花费 " + dailyMoney0(k.spends) + " ÷ 销售额 " + dailyMoney0(k.sales));
      setKpiTile("roas", dailyRatio2(k.roas), "ACOS " + dailyPct2(k.acos), "CVR " + dailyPct2(k.cvr));
      setKpiTile("orders", dailyInt(k.orders), "CPC " + dailyMoney2(k.cpc), "CPA " + dailyMoney2(k.cpa));
      setKpiTile("clicks", dailyInt(k.clicks), "CTR " + dailyPct2(k.ctr), "曝光 " + dailyInt(k.impressions));
    }

    function setDailyStatus(kind, text) {
      const el = document.getElementById("dailyDataStatus");
      if (!el) return;
      el.textContent = text || "";
      el.className = "daily-status" + (kind ? " " + kind : "");
    }

    async function loadDailyData() {
      if (location.protocol === "file:") {
        dailyView.mode = "inline";
        setDailyStatus("warn", "本地文件（file://）模式：仅显示内联 30 天快照；7/14 天真实切换请在 ad-dashboard 目录运行 python -m http.server 后用 http://127.0.0.1:8080 访问。");
        return;
      }
      dailyView.mode = "busy";
      setDailyStatus("busy", "正在加载 data/daily 日数据（index.json + 逐日文件）…");
      const t0 = performance.now();
      try {
        const idxResp = await fetch("data/daily/index.json", { cache: "no-store" });
        if (!idxResp.ok) throw new Error("index.json HTTP " + idxResp.status);
        const index = await idxResp.json();
        const dates = index.dates || [];
        const docs = await Promise.all(dates.map(async (d) => {
          const resp = await fetch("data/daily/" + d + ".json", { cache: "no-store" });
          if (!resp.ok) throw new Error(d + ".json HTTP " + resp.status);
          const text = await resp.text();
          dailyView.bytes += text.length;
          return JSON.parse(text);
        }));
        docs.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
        dailyView.docs = docs;
        dailyView.index = index;
        dailyView.mode = "daily";
        dailyView.loadMs = performance.now() - t0;
        dailyView.cache = {};
        if (window.setAvailableDates) window.setAvailableDates(dates, true);
        const rowCount = docs.reduce((s, d) => s + (d.rows || []).length, 0);
        setDailyStatus("ok", "日数据已就绪：" + dates.length + " 天 / " + dailyInt(rowCount) + " 活动日 / 约 "
          + (dailyView.bytes / 1048576).toFixed(1) + " MB / 加载解析 " + (dailyView.loadMs / 1000).toFixed(2)
          + " 秒（日文件为领星 T+1 口径，当天未结算日可能为 0）");
      } catch (err) {
        dailyView.mode = "inline";
        setDailyStatus("warn", "日数据加载失败（" + (err && err.message ? err.message : String(err))
          + "），已回退到内联 30 天快照；7/14 天切换暂不可用。");
      }
    }

    function dailyResolveView(state) {
      if (dailyView.mode !== "daily" || !state.start || !state.end) return null;
      return aggregateDailyWindow(state.start, state.end).datasets;
    }
    function dailyOnViewChange(state) {
      if (dailyView.mode !== "daily" || !state.start || !state.end) return;
      const agg = dailyView.cache[state.start + "|" + state.end];
      if (agg) renderDailyKpis(agg);
    }
    function dailyIsPresetEnabled(preset) {
      if (preset === "30D") return true; // 内联 30 天兜底在任何模式下可用
      return dailyView.mode === "daily";
    }
    function dailyPresetBlocked(preset) {
      if (location.protocol === "file:") {
        setDailyStatus("warn", "双击打开的文件模式只含内联 30 天快照，不能切换到 " + preset
          + "；请运行 python -m http.server 后通过 http://127.0.0.1:8080 访问。");
      } else if (dailyView.mode === "busy") {
        setDailyStatus("busy", "日数据仍在加载，请稍候再切换 " + preset + " …");
      } else {
        setDailyStatus("warn", "日数据不可用，" + preset + " 真实切换未启用；当前显示内联 30 天快照。");
      }
    }

    window.addEventListener("load", loadDailyData);
"""


def build_html(payload: dict) -> str:
    echarts = ECHARTS_JS.read_text(encoding="utf-8")
    runtime = DASHBOARD_RUNTIME_JS.read_text(encoding="utf-8")
    blocks = build_dashboard_blocks(payload)
    content = render_dashboard_blocks(blocks)

    initial_charts = [
        {"id": block["chart_id"], "type": block["initial_type"]}
        for block in blocks if block["kind"] == "chart"
    ]

    table_config = {
        "portfolioTable": {
            "dataset": "portfolios",
            "sortField": "spends",
            "sortDirection": "desc",
            "limit": 50,
            "columns": [
                {"field": "portfolio_name"},
                {"field": "campaign_count", "numeric": True},
                {"field": "spends", "numeric": True, "format": "money"},
                {"field": "sales", "numeric": True, "format": "money"},
                {"field": "orders", "numeric": True},
                {"field": "acos", "numeric": True, "format": "pct"},
                {"field": "roas", "numeric": True, "format": "roas"},
            ],
        },
        "riskCampaignTable": {
            "dataset": "riskCampaigns",
            "sortField": "spends",
            "sortDirection": "desc",
            "limit": 30,
            "columns": [
                {"field": "name", "long_text": True},
                {"field": "sponsored_type"},
                {"field": "portfolio_name"},
                {"field": "spends", "numeric": True, "format": "money"},
                {"field": "sales", "numeric": True, "format": "money"},
                {"field": "acos", "numeric": True, "format": "pct", "warn": True},
                {"field": "roas", "numeric": True, "format": "roas"},
                {"field": "orders", "numeric": True},
            ],
        },
    }
    source_map = payload["sourceSnippets"]

    css = """
    :root {
      color-scheme: light;
      --ink: #2f3437;
      --muted: #68707a;
      --faint: #8b95a3;
      --line: #e1e5ea;
      --line-strong: #cbd3dc;
      --panel: #FAFAFA;
      --page: #ffffff;
      --surface: #FAFAFA;
      --soft: #f2f3f5;
      --soft-blue: #f3f6fb;
      --control-bg: rgba(255, 255, 255, 0.94);
      --topbar-bg: rgba(255, 255, 255, 0.96);
      --menu-bg: #ffffff;
      --modal-bg: #ffffff;
      --modal-backdrop: rgba(55, 53, 47, 0.34);
      --table-head: #FAFAFA;
      --table-hover: #f1f2ff;
      --chart-bg: #FAFAFA;
      --chart-text: #2f3437;
      --chart-muted: #68707a;
      --chart-line: #e1e5ea;
      --chart-primary: #2F6BFF;
      --chart-secondary: #00BFA6;
      --chart-tertiary: #FF7A3D;
      --chart-quaternary: #F45BB3;
      --chart-1: #F45BB3;
      --chart-2: #2F6BFF;
      --chart-3: #00BFA6;
      --chart-4: #FF7A3D;
      --chart-5: #9BD82E;
      --chart-6: #7C3AED;
      --chart-7: #FFD23F;
      --brand: #6979F8;
      --brand-hover: #9EA9FF;
      --brand-end: #CDD2FD;
      --brand-text: #ffffff;
      --accent: #2F6BFF;
      --accent-2: #00BFA6;
      --warn: #E25F5F;
    }
    html[data-theme="trae-dark"] {
      color-scheme: dark;
      --ink: #f5f9fe;
      --muted: #9599a6;
      --faint: #666b75;
      --line: #2a2d31;
      --line-strong: #3a3f45;
      --panel: #1a1b1d;
      --page: #0c0c0d;
      --surface: #222427;
      --soft: #2a2d31;
      --soft-blue: #202123;
      --control-bg: #202123;
      --topbar-bg: rgba(12, 12, 13, 0.92);
      --menu-bg: #202123;
      --modal-bg: #1a1b1d;
      --modal-backdrop: rgba(0, 0, 0, 0.58);
      --table-head: #222427;
      --table-hover: #202123;
      --chart-bg: #222427;
      --chart-text: #d1d3db;
      --chart-muted: #9599a6;
      --chart-line: #2a2d31;
      --chart-primary: #28d9ff;
      --chart-secondary: #32f08c;
      --chart-tertiary: #f6c85f;
      --chart-quaternary: #ff6b9a;
      --chart-1: #32f08c;
      --chart-2: #28d9ff;
      --chart-3: #a78bfa;
      --chart-4: #f6c85f;
      --chart-5: #ff6b9a;
      --chart-6: #6ea8ff;
      --chart-7: #d1d3db;
      --brand: #32f08c;
      --brand-hover: #0fdc78;
      --brand-end: #32f08c;
      --brand-text: #0c0c0d;
      --accent: #32f08c;
      --accent-2: #0fdc78;
      --warn: #ff6b9a;
    }
    * { box-sizing: border-box; }
    html { background: var(--page); }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
      background: var(--page);
      color: var(--ink);
      font-size: 1rem;
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }
    .topbar {
      position: sticky;
      top: 0;
      z-index: 20;
      border-bottom: 1px solid var(--line);
      background: var(--topbar-bg);
      backdrop-filter: blur(12px);
    }
    .topbar-inner {
      max-width: 1320px;
      margin: 0 auto;
      padding: 14px 22px;
      display: grid;
      grid-template-columns: minmax(260px, 1fr) auto;
      gap: 18px;
      align-items: center;
    }
    h1, h2, p { margin: 0; }
    h1 { font-size: 22px; font-weight: 500; letter-spacing: 0; }
    .subtitle, .freshness, .range-label, .dashboard-panel p, footer, small {
      color: var(--muted);
      font-size: 13px;
      line-height: 1.45;
      font-weight: 400;
    }
    .controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: flex-end;
      gap: 10px;
    }
    .range-label {
      display: inline-block;
      padding: 5px 11px;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: var(--control-bg);
      color: var(--muted);
      font-size: 12px;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }
    .daily-status {
      flex-basis: 100%;
      font-size: 12px;
      line-height: 1.45;
      color: var(--muted);
    }
    .daily-status.ok { color: var(--chart-secondary); }
    .daily-status.warn { color: var(--warn); }
    .daily-status.busy { color: var(--accent); }
    .segmented button:disabled { opacity: 0.45; cursor: not-allowed; }
    .segmented {
      display: inline-flex;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
      background: var(--control-bg);
    }
    .segmented button, .menu button, .edit-panel button {
      border: 0;
      background: transparent;
      color: var(--ink);
      font: inherit;
      cursor: pointer;
    }
    .segmented button {
      min-width: 44px;
      height: 34px;
      padding: 0 10px;
      border-right: 1px solid var(--line);
      font-size: 13px;
      font-weight: 400;
    }
    .segmented button:last-child { border-right: 0; }
    .segmented button.active { background: var(--brand); color: var(--brand-text); font-weight: 500; }
    .theme-switch button.active { background: var(--brand); color: var(--brand-text); }
    .theme-switch button {
      width: 38px;
      min-width: 38px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 0;
    }
    .theme-switch svg { width: 16px; height: 16px; stroke-width: 2; }
    .date-fields { display: inline-flex; align-items: center; gap: 6px; }
    input[type="date"] {
      height: 34px;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 0 8px;
      background: var(--control-bg);
      color: var(--ink);
      font: inherit;
      font-size: 13px;
      font-weight: 400;
    }
    .dashboard-shell {
      max-width: 1320px;
      margin: 0 auto;
      padding: 18px 22px 44px;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }
    .kpi-tile {
      min-height: 126px;
      padding: 15px;
      display: grid;
      align-content: space-between;
      gap: 8px;
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 12px;
    }
    .kpi-tile:first-child {
      background: linear-gradient(135deg, var(--brand) 0%, var(--brand-hover) 58%, var(--brand-end) 100%);
      border-color: var(--brand);
    }
    .kpi-tile p { color: var(--muted); font-size: 13px; font-weight: 500; }
    .kpi-tile strong { font-size: 24px; font-weight: 500; letter-spacing: 0; }
    .kpi-tile span { color: var(--ink); font-size: 15px; font-weight: 500; line-height: 1.35; }
    .kpi-tile small { font-size: 12px; font-weight: 400; }
    .kpi-tile:first-child p,
    .kpi-tile:first-child strong,
    .kpi-tile:first-child span,
    .kpi-tile:first-child small { color: var(--brand-text); }
    .panel-grid {
      display: grid;
      grid-template-columns: repeat(12, minmax(0, 1fr));
      gap: 20px 16px;
    }
    .dashboard-panel {
      min-height: 360px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      background: transparent;
      border: 0;
      border-radius: 0;
      padding: 0;
    }
    [data-span="4"] { grid-column: span 4; }
    [data-span="6"] { grid-column: span 6; }
    [data-span="12"] { grid-column: 1 / -1; }
    .dashboard-note {
      min-height: 180px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      border: 1px solid var(--line);
      border-radius: 16px;
      background: transparent;
    }
    .dashboard-panel header {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      min-height: 42px;
    }
    .dashboard-panel h2 { font-size: 16px; font-weight: 500; letter-spacing: 0; }
    .chart {
      width: 100%;
      height: 276px;
      min-height: 276px;
      padding: 8px 0 6px;
      border: 1px solid var(--line);
      border-radius: 16px;
      background: var(--chart-bg);
    }
    .chart-actions {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 8px;
      flex: 0 0 auto;
      position: relative;
      z-index: 12;
    }
    .toolbox { position: relative; flex: 0 0 auto; }
    .tool-button {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 3px;
      width: 34px;
      height: 30px;
      border: 1px solid var(--line-strong);
      border-radius: 999px;
      background: var(--control-bg);
      color: var(--muted);
      cursor: pointer;
      font-size: 0;
      line-height: 0;
      padding: 0;
      opacity: 0;
      transition: opacity 140ms ease, background-color 140ms ease;
    }
    .tool-button .dot {
      display: block;
      width: 3px;
      height: 3px;
      border-radius: 50%;
      background: currentColor;
    }
    .dashboard-panel:hover .tool-button,
    .dashboard-panel:focus-within .tool-button,
    .dashboard-note:hover .tool-button,
    .dashboard-note:focus-within .tool-button { opacity: 1; }
    .menu {
      display: none;
      position: absolute;
      right: 0;
      top: 34px;
      z-index: 40;
      width: 188px;
      padding: 6px;
      border: 1px solid var(--line-strong);
      border-radius: 8px;
      background: var(--menu-bg);
      box-shadow: 0 8px 18px rgba(32, 33, 36, 0.12);
    }
    .menu.open { display: block; }
    .edit-panel {
      display: none;
      align-items: center;
      gap: 6px;
      height: 28px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--control-bg);
      color: var(--muted);
      font-size: 13px;
    }
    .edit-panel.open { display: flex; }
    .edit-panel label { padding-left: 8px; white-space: nowrap; }
    .edit-panel select {
      height: 26px;
      border: 0;
      border-left: 1px solid var(--line);
      border-radius: 0 5px 5px 0;
      padding: 0 24px 0 7px;
      background: transparent;
      color: var(--ink);
      font: inherit;
      font-size: 13px;
      outline: none;
      cursor: pointer;
    }
    .menu button {
      display: block;
      width: 100%;
      border: 0;
      background: transparent;
      padding: 8px 10px;
      border-radius: 6px;
      text-align: left;
      cursor: pointer;
      color: var(--ink);
      font: inherit;
      font-size: 13px;
    }
    .menu button:hover, .menu button:focus-visible {
      background: var(--soft-blue);
      outline: none;
    }
    .table-scroll {
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 16px;
      background: var(--surface);
      max-height: 480px;
    }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 10px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap; }
    th { color: var(--muted); font-weight: 500; background: var(--table-head); }
    td.num { text-align: right; font-variant-numeric: tabular-nums; }
    td.warn { color: var(--warn); font-weight: 500; }
    tbody tr:last-child td { border-bottom: 0; }
    tbody tr:hover td { background: var(--table-hover); }
    .modal-backdrop {
      position: fixed;
      inset: 0;
      display: none;
      align-items: center;
      justify-content: center;
      padding: 24px;
      background: var(--modal-backdrop);
      z-index: 50;
    }
    .modal-backdrop.open { display: flex; }
    .modal {
      width: min(860px, 100%);
      max-height: min(780px, 92vh);
      overflow: auto;
      border-radius: 16px;
      background: var(--modal-bg);
      border: 1px solid var(--line-strong);
      box-shadow: 0 18px 48px rgba(55, 53, 47, 0.18);
    }
    .modal-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      padding: 18px 20px 14px;
      border-bottom: 1px solid var(--line);
    }
    .modal-head h3 {
      margin: 0;
      font-size: 16px;
      line-height: 1.4;
      font-weight: 600;
    }
    .modal-subtitle {
      margin: 4px 0 0;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.45;
    }
    .modal-body { padding: 18px 20px 20px; }
    .source-section + .source-section { margin-top: 16px; }
    .source-section h4 {
      margin: 0 0 8px;
      color: var(--ink);
      font-size: 14px;
      line-height: 1.4;
      font-weight: 600;
    }
    .code-wrap { position: relative; }
    pre {
      margin: 0;
      padding: 14px;
      overflow: auto;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: var(--soft);
      color: var(--ink);
      font-size: 12px;
      line-height: 1.5;
    }
    .close {
      width: 32px;
      height: 32px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border: 0;
      border-radius: 999px;
      background: transparent;
      color: var(--muted);
      cursor: pointer;
      padding: 0;
    }
    .close svg { width: 18px; height: 18px; stroke-width: 2.1; }
    .close:hover, .close:focus-visible { background: var(--soft); outline: none; }
    .copy-button {
      position: absolute;
      right: 8px;
      top: 8px;
      width: 28px;
      height: 28px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--control-bg);
      color: var(--muted);
      cursor: pointer;
    }
    .copy-button svg { width: 15px; height: 15px; stroke-width: 2; }
    .copy-button:hover, .copy-button:focus-visible {
      background: var(--soft);
      color: var(--ink);
      outline: none;
    }
    @media (max-width: 900px) {
      .topbar-inner { grid-template-columns: 1fr; }
      .controls { justify-content: flex-start; }
      .kpi-grid { grid-template-columns: repeat(2, 1fr); }
      .dashboard-panel, .dashboard-note, [data-span] { grid-column: 1 / -1; }
    }
    @media (max-width: 620px) {
      .topbar-inner, .dashboard-shell { padding-left: 14px; padding-right: 14px; }
      .segmented { width: 100%; }
      .segmented button { flex: 1; min-width: 0; }
      .date-fields { width: 100%; }
      input[type="date"] { min-width: 0; width: 100%; }
      .chart { height: 240px; min-height: 240px; }
      .kpi-grid { grid-template-columns: 1fr; }
    }
    """

    chart_js = f"""
    const dashboardPayload = {json_script(payload)};
    {DAILY_RUNTIME_JS}
    function cssToken(name) {{
      return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }}
    function chartTheme() {{
      return {{
        text: cssToken("--chart-text"),
        muted: cssToken("--chart-muted"),
        line: cssToken("--chart-line"),
        primary: cssToken("--chart-primary"),
        secondary: cssToken("--chart-secondary"),
        tertiary: cssToken("--chart-tertiary"),
        quaternary: cssToken("--chart-quaternary"),
        warn: cssToken("--warn"),
        palette: [1, 2, 3, 4, 5, 6, 7].map(index => cssToken("--chart-" + index))
      }};
    }}
    function axisStyle(extra) {{
      const theme = chartTheme();
      const base = {{
        axisLabel: {{ color: theme.muted }},
        axisLine: {{ lineStyle: {{ color: theme.line }} }},
        axisTick: {{ lineStyle: {{ color: theme.line }} }},
        splitLine: {{ lineStyle: {{ color: theme.line }} }}
      }};
      const merged = Object.assign({{}}, base, extra || {{}});
      merged.axisLabel = Object.assign({{}}, base.axisLabel, (extra || {{}}).axisLabel || {{}});
      return merged;
    }}
    function chartBase(...colorKeys) {{
      const theme = chartTheme();
      return {{
        textStyle: {{ color: theme.text }},
        color: colorKeys.map(key => theme[key] || key)
      }};
    }}
    function acosColor(acos) {{
      if (!isFinite(acos) || acos >= 999) return chartTheme().warn;
      if (acos >= 60) return chartTheme().warn;
      if (acos >= 35) return chartTheme().tertiary;
      return chartTheme().primary;
    }}
    const campaignTypeColors = {{
      "sp": chartTheme => chartTheme ? null : null
    }};
    function categoricalColor(name, index) {{
      const key = String(name || "").trim().toLowerCase();
      const theme = chartTheme();
      if (key === "sp") return theme.primary;
      if (key === "hsa" || key === "sb") return theme.secondary;
      if (key === "sd") return theme.tertiary;
      if (key === "other") return theme.palette[3];
      return theme.palette[index % theme.palette.length];
    }}
    const chartFactories = {{
      portfolioAcos: function(type, filteredRows) {{
        const rows = filteredRows("portfolios").filter(r => r.spends > 0).slice(0, 18);
        return {{
          tooltip: {{ trigger: "axis", formatter: params => {{
            const r = rows[params[0].dataIndex];
            return `<strong>${{r.portfolio_name}}</strong><br/>花费: $${{r.spends.toLocaleString()}}<br/>销售额: $${{r.sales.toLocaleString()}}<br/>ACOS: ${{r.acos.toFixed(2)}}%<br/>ROAS: ${{r.roas.toFixed(2)}}<br/>活动: ${{r.campaign_count}}`;
          }} }},
          grid: {{ left: 110, right: 60, top: 12, bottom: 36 }},
          xAxis: axisStyle({{ type: "value", name: "花费 ($)", axisLabel: {{ formatter: v => "$" + Math.round(v / 1000) + "k" }} }}),
          yAxis: axisStyle({{ type: "category", data: rows.map(r => r.portfolio_name), axisLabel: {{ width: 140, overflow: "truncate" }} }}),
          series: [{{
            type: "bar",
            data: rows.map(r => ({{
              value: r.spends,
              itemStyle: {{ color: acosColor(r.acos) }},
              label: {{ show: true, position: "right", formatter: (d) => `ACOS ${{rows[d.dataIndex].acos.toFixed(1)}}%` }}
            }})),
            barMaxWidth: 22
          }}]
        }};
      }},
      campaignTopSpends: function(type, filteredRows) {{
        const rows = filteredRows("topCampaigns");
        return {{
          tooltip: {{ trigger: "axis", formatter: params => {{
            const r = rows[params[0].dataIndex];
            return `<strong>${{r.name}}</strong><br/>类型: ${{r.sponsored_type.toUpperCase()}}<br/>花费: $${{r.spends.toLocaleString()}}<br/>销售额: $${{r.sales.toLocaleString()}}<br/>ACOS: ${{r.acos.toFixed(2)}}%<br/>ROAS: ${{r.roas.toFixed(2)}}<br/>订单: ${{r.orders}}`;
          }} }},
          grid: {{ left: 180, right: 60, top: 12, bottom: 36 }},
          xAxis: axisStyle({{ type: "value", name: "花费 ($)", axisLabel: {{ formatter: v => "$" + Math.round(v / 1000) + "k" }} }}),
          yAxis: axisStyle({{ type: "category", data: rows.map(r => r.name), axisLabel: {{ width: 210, overflow: "truncate" }} }}),
          series: [{{
            type: "bar",
            data: rows.map(r => ({{
              value: r.spends,
              itemStyle: {{ color: acosColor(r.acos) }},
              label: {{ show: true, position: "right", formatter: (d) => "$" + rows[d.dataIndex].spends.toFixed(0) }}
            }})),
            barMaxWidth: 20
          }}]
        }};
      }},
      typeMix: function(type, filteredRows) {{
        const rows = filteredRows("typeMix");
        if (type === "pie") {{
          return {{
            tooltip: {{ trigger: "item", formatter: p => `${{p.name.toUpperCase()}}<br/>花费: $${{p.value.toLocaleString()}} (${{p.percent}}%)` }},
            series: [{{
              type: "pie",
              radius: ["42%", "70%"],
              data: rows.map((r, i) => ({{
                name: r.type.toUpperCase(),
                value: r.spends,
                itemStyle: {{ color: categoricalColor(r.type, i) }}
              }}))
            }}]
          }};
        }}
        return {{
          tooltip: {{ trigger: "axis" }},
          grid: {{ left: 40, right: 18, top: 24, bottom: 30 }},
          xAxis: axisStyle({{ type: "category", data: rows.map(r => r.type.toUpperCase()) }}),
          yAxis: axisStyle({{ type: "value", axisLabel: {{ formatter: v => "$" + Math.round(v / 1000) + "k" }} }}),
          series: [{{
            type: "bar",
            data: rows.map((r, i) => ({{ value: r.spends, itemStyle: {{ color: categoricalColor(r.type, i) }} }})),
            barMaxWidth: 48
          }}]
        }};
      }}
    }};
    const sourceMap = {json_script(source_map)};
    setupDashboardRuntime({{
      datasets: dashboardPayload.datasets,
      availableDates: dashboardPayload.availableDates,
      defaultRange: dashboardPayload.defaultRange,
      initialCharts: {json_script(initial_charts)},
      chartFactories,
      sourceMap,
      tables: {json_script(table_config)},
      fullScript: {js_string(ANALYSIS_LOGIC)},
      modalSubtitlePrefix: "Dashboard panel transform for ",
      resolveView: dailyResolveView,
      onViewChange: dailyOnViewChange,
      isPresetEnabled: dailyIsPresetEnabled,
      onPresetBlocked: dailyPresetBlocked
    }});
    """

    return f"""<!-- Generated by Trae Work -->
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(payload['title'])}</title>
  <style>{css}</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div>
        <h1>{html.escape(payload['title'])}</h1>
        <p class="subtitle">{html.escape(payload['subtitle'])}</p>
        <p class="freshness" id="dataFreshness">数据源: LingXing ERP · 快照日期 {html.escape(payload['freshness']['latestDataDate'])} · 捕获时间 {html.escape(payload['freshness']['latestCapturedAt'][:16])} · {html.escape(payload['timezone'])} · 报告窗口 {html.escape(payload['reportRange'])}</p>
      </div>
      <div class="controls" aria-label="Dashboard time controls">
        <span class="range-label" id="activeRangeLabel"></span>
        <div class="segmented" aria-label="时间窗口切换（7/14/30 天）">
          <button type="button" data-range-preset="7D">7天</button>
          <button type="button" data-range-preset="14D">14天</button>
          <button type="button" data-range-preset="30D">30天</button>
        </div>
        <span class="daily-status" id="dailyDataStatus" role="status" aria-live="polite"></span>
        <div class="segmented theme-switch" aria-label="Theme">
          <button data-theme-choice="light" type="button" aria-label="Light" title="Light">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
              <circle cx="12" cy="12" r="4"></circle>
              <path d="M12 2v2"></path><path d="M12 20v2"></path>
              <path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path>
              <path d="M2 12h2"></path><path d="M20 12h2"></path>
            </svg>
          </button>
          <button data-theme-choice="trae-dark" type="button" aria-label="Dark" title="Dark">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
              <path d="M20.99 13.53A8.5 8.5 0 1 1 10.47 3.01 7 7 0 0 0 20.99 13.53Z"></path>
            </svg>
          </button>
        </div>
      </div>
    </div>
  </header>
  <main class="dashboard-shell">
    {content}
  </main>
  <div id="modalBackdrop" class="modal-backdrop" role="dialog" aria-modal="true">
    <section class="modal">
      <div class="modal-head">
        <div>
          <h3 id="modalTitle">Data Source</h3>
          <p class="modal-subtitle" id="modalSubtitle"></p>
        </div>
        <button class="close" aria-label="Close" onclick="closeModal()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
            <path d="M18 6 6 18"></path><path d="m6 6 12 12"></path>
          </svg>
        </button>
      </div>
      <div class="modal-body">
        <section class="source-section">
          <h4>Panel transform</h4>
          <div class="code-wrap">
            <button class="copy-button" aria-label="Copy" onclick="copyCode('modalSnippet', this)">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
                <rect x="9" y="9" width="11" height="11" rx="2"></rect>
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
              </svg>
            </button>
            <pre><code id="modalSnippet"></code></pre>
          </div>
        </section>
        <section class="source-section">
          <h4>Analysis logic</h4>
          <div class="code-wrap">
            <button class="copy-button" aria-label="Copy" onclick="copyCode('modalCode', this)">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
                <rect x="9" y="9" width="11" height="11" rx="2"></rect>
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
              </svg>
            </button>
            <pre><code id="modalCode"></code></pre>
          </div>
        </section>
      </div>
    </section>
  </div>
  <script>{echarts}</script>
  <script>{runtime}</script>
  <script>{chart_js}</script>
  <script src="refresh_widget.js" defer></script>
</body>
</html>
"""


def main() -> None:
    snapshots = read_sources()
    if not snapshots:
        raise SystemExit("No snapshots found in data/snapshots/")
    payload = make_dashboard_payload(snapshots)
    DASHBOARD_DATA.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    DASHBOARD_HTML.write_text(build_html(payload), encoding="utf-8")
    print(f"Wrote {DASHBOARD_HTML}")
    print(f"Wrote {DASHBOARD_DATA}")


if __name__ == "__main__":
    main()
