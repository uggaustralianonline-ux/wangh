/* 广告看板 · 单产品实时刷新组件
 * 仅向 http://127.0.0.1:8765 请求领星实时区间数据，局部渲染本卡片。
 * 不整页重载、不重建 ECharts、不修改看板全局 KPI。
 * 所有动态文本均通过 textContent / DOM 节点写入，避免活动名注入。
 */
(function () {
  "use strict";

  var API_BASE = "http://127.0.0.1:8765";
  var REQUEST_TIMEOUT_MS = 180000;

  function fmtMoney(v) {
    var n = Number(v) || 0;
    return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function fmtInt(v) {
    return (Number(v) || 0).toLocaleString("en-US");
  }
  function fmtPct(v) {
    return (Number(v) || 0).toFixed(2) + "%";
  }
  function fmtRatio(v) {
    return (Number(v) || 0).toFixed(2);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function injectStyle() {
    if (document.getElementById("rw-style")) return;
    var css = [
      ".rw-card{background:var(--panel,#fafafa);border:1px solid var(--line,#e1e5ea);border-radius:14px;",
      "padding:16px 18px;margin:0 0 18px;color:var(--ink,#2f3437);box-shadow:0 1px 3px rgba(20,30,50,.05)}",
      ".rw-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:4px}",
      ".rw-title{font-size:16px;font-weight:700;margin:0}",
      ".rw-badge{font-size:12px;color:var(--accent,#2f6bff);border:1px solid var(--line-strong,#cbd3dc);",
      "border-radius:999px;padding:1px 10px;background:var(--soft-blue,#f3f6fb)}",
      ".rw-sub{font-size:12.5px;color:var(--muted,#68707a);margin:0 0 12px}",
      ".rw-form{display:flex;gap:10px;flex-wrap:wrap;align-items:center}",
      ".rw-input{flex:1 1 320px;min-width:240px;padding:9px 12px;font-size:14px;border:1px solid var(--line-strong,#cbd3dc);",
      "border-radius:9px;background:var(--page,#fff);color:var(--ink,#2f3437)}",
      ".rw-input:focus{outline:2px solid rgba(47,107,255,.25);border-color:var(--accent,#2f6bff)}",
      ".rw-btn{padding:9px 18px;font-size:14px;font-weight:600;border:0;border-radius:9px;cursor:pointer;",
      "background:var(--accent,#2f6bff);color:#fff;white-space:nowrap}",
      ".rw-btn:disabled{opacity:.6;cursor:wait}",
      ".rw-range-hint{font-size:12px;color:var(--muted,#68707a);flex-basis:100%}",
      ".rw-status{margin-top:10px;font-size:13px;min-height:18px}",
      ".rw-status.err{color:var(--warn,#e25f5f);white-space:pre-wrap;line-height:1.6}",
      ".rw-status.ok{color:var(--secondary,#00bfa6)}",
      ".rw-result{margin-top:14px;border-top:1px dashed var(--line,#e1e5ea);padding-top:12px;display:none}",
      ".rw-result.show{display:block}",
      ".rw-meta{font-size:12px;color:var(--muted,#68707a);display:flex;gap:14px;flex-wrap:wrap;margin-bottom:10px}",
      ".rw-chips{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:8px;margin-bottom:12px}",
      ".rw-chip{background:var(--soft,#f2f3f5);border:1px solid var(--line,#e1e5ea);border-radius:10px;padding:8px 10px}",
      ".rw-chip .k{display:block;font-size:11.5px;color:var(--muted,#68707a);margin-bottom:2px}",
      ".rw-chip .v{display:block;font-size:16px;font-weight:700;font-variant-numeric:tabular-nums}",
      ".rw-note{font-size:12px;color:var(--muted,#68707a);background:var(--soft,#f2f3f5);border-radius:8px;",
      "padding:8px 10px;margin:0 0 12px;line-height:1.6}",
      ".rw-table-wrap{overflow:auto;max-height:460px;border:1px solid var(--line,#e1e5ea);border-radius:10px}",
      ".rw-table{border-collapse:collapse;width:100%;font-size:12.5px;white-space:nowrap}",
      ".rw-table th,.rw-table td{padding:7px 10px;border-bottom:1px solid var(--line,#e1e5ea);text-align:right;",
      "font-variant-numeric:tabular-nums}",
      ".rw-table th{position:sticky;top:0;background:var(--table-head,#fafafa);color:var(--muted,#68707a);",
      "font-weight:600;z-index:1}",
      ".rw-table td.l,.rw-table th.l{text-align:left}",
      ".rw-table tbody tr:hover{background:var(--table-hover,#f1f2ff)}",
      ".rw-name{max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
      ".rw-empty{font-size:13px;color:var(--warn,#e25f5f);padding:8px 0}"
    ].join("");
    var style = el("style");
    style.id = "rw-style";
    style.textContent = css;
    document.head.appendChild(style);
  }

  function readRangeFromPage() {
    var label = document.getElementById("activeRangeLabel");
    var text = label ? label.textContent || "" : "";
    var m = text.match(/(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})/);
    return m ? { start: m[1], end: m[2] } : null;
  }

  function buildDatalist(datalist) {
    var seen = {};
    var groups = [];
    try {
      if (typeof dashboardPayload !== "undefined" && dashboardPayload && dashboardPayload.datasets) {
        groups = [
          dashboardPayload.datasets.topCampaigns,
          dashboardPayload.datasets.riskCampaigns
        ];
      }
    } catch (e) {
      groups = [];
    }
    groups.forEach(function (rows) {
      if (!Array.isArray(rows)) return;
      rows.forEach(function (r) {
        var id = String(r.campaign_id || r.campaignId || r.id || "");
        var name = r.name || r.campaign_name || r.campaignName || "";
        if (!id || seen[id]) return;
        seen[id] = 1;
        var opt = document.createElement("option");
        opt.value = id;
        opt.label = name;
        datalist.appendChild(opt);
      });
    });
  }

  function buildCard() {
    var card = el("section", "rw-card");
    card.id = "rwCard";

    var head = el("div", "rw-head");
    head.appendChild(el("h2", "rw-title", "单产品实时刷新"));
    head.appendChild(el("span", "rw-badge", "领星实时 · 仅更新本卡片"));
    card.appendChild(head);

    card.appendChild(el("p", "rw-sub",
      "输入 ASIN / campaign_id / 活动名关键词，实时拉取领星区间广告报告；不会重载当前看板。"));

    var form = el("form", "rw-form");
    form.autocomplete = "off";

    var input = el("input", "rw-input");
    input.type = "text";
    input.id = "rwQuery";
    input.placeholder = "例如 B07C49CWHM、75433863309820 或 02-B68X";
    input.setAttribute("list", "rwCampaignList");
    input.setAttribute("aria-label", "ASIN、campaign_id 或活动名");
    form.appendChild(input);

    var datalist = document.createElement("datalist");
    datalist.id = "rwCampaignList";
    form.appendChild(datalist);
    buildDatalist(datalist);

    var btn = el("button", "rw-btn", "刷新该产品实时数据");
    btn.type = "submit";
    form.appendChild(btn);

    var hint = el("div", "rw-range-hint");
    hint.id = "rwRangeHint";
    form.appendChild(hint);
    card.appendChild(form);

    var status = el("div", "rw-status");
    status.id = "rwStatus";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    card.appendChild(status);

    var result = el("div", "rw-result");
    result.id = "rwResult";
    card.appendChild(result);

    function refreshHint() {
      var r = readRangeFromPage();
      hint.textContent = r
        ? "将使用看板当前窗口：" + r.start + " 至 " + r.end + "（可在顶部切换 7/14/30 天）"
        : "未识别看板窗口日期，服务将默认返回最近 7 个自然日。";
    }
    refreshHint();
    try {
      var label = document.getElementById("activeRangeLabel");
      if (label && window.MutationObserver) {
        new MutationObserver(refreshHint).observe(label, { childList: true, characterData: true, subtree: true });
      }
    } catch (e) { /* 提示更新失败不影响主流程 */ }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      doRefresh();
    });

    function setStatus(kind, text) {
      status.className = "rw-status" + (kind ? " " + kind : "");
      status.textContent = text || "";
    }

    function chip(label, value) {
      var c = el("div", "rw-chip");
      c.appendChild(el("span", "k", label));
      c.appendChild(el("span", "v", value));
      return c;
    }

    function renderTotals(t) {
      var wrap = el("div", "rw-chips");
      wrap.appendChild(chip("命中活动", fmtInt(t.campaign_count)));
      wrap.appendChild(chip("花费", fmtMoney(t.spends)));
      wrap.appendChild(chip("销售额", fmtMoney(t.sales)));
      wrap.appendChild(chip("订单", fmtInt(t.orders)));
      wrap.appendChild(chip("点击", fmtInt(t.clicks)));
      wrap.appendChild(chip("曝光", fmtInt(t.impressions)));
      wrap.appendChild(chip("ACOS", fmtPct(t.acos)));
      wrap.appendChild(chip("ROAS", fmtRatio(t.roas)));
      wrap.appendChild(chip("CTR", fmtPct(t.ctr)));
      wrap.appendChild(chip("CPC", fmtMoney(t.cpc)));
      wrap.appendChild(chip("CVR", fmtPct(t.cvr)));
      wrap.appendChild(chip("CPA", fmtMoney(t.cpa)));
      return wrap;
    }

    function renderTable(matches) {
      var wrap = el("div", "rw-table-wrap");
      var table = el("table", "rw-table");
      var thead = document.createElement("thead");
      var hr = document.createElement("tr");
      ["活动ID", "活动名称", "类型", "状态", "花费", "销售额", "订单", "点击", "曝光",
       "ACOS", "ROAS", "CTR", "CPC", "CVR"].forEach(function (h, i) {
        var th = document.createElement("th");
        th.scope = "col";
        if (i <= 3) th.className = "l";
        th.textContent = h;
        hr.appendChild(th);
      });
      thead.appendChild(hr);
      table.appendChild(thead);

      var tbody = document.createElement("tbody");
      matches.forEach(function (m) {
        var tr = document.createElement("tr");
        [
          { v: m.campaign_id, l: true },
          { v: m.name, l: true, name: true },
          { v: m.sponsored_type, l: true },
          { v: m.state, l: true },
          { v: fmtMoney(m.spends) },
          { v: fmtMoney(m.sales) },
          { v: fmtInt(m.orders) },
          { v: fmtInt(m.clicks) },
          { v: fmtInt(m.impressions) },
          { v: fmtPct(m.acos) },
          { v: fmtRatio(m.roas) },
          { v: fmtPct(m.ctr) },
          { v: fmtMoney(m.cpc) },
          { v: fmtPct(m.cvr) }
        ].forEach(function (cell) {
          var td = document.createElement("td");
          if (cell.l) td.className = "l" + (cell.name ? " rw-name" : "");
          td.title = cell.name ? cell.v : "";
          td.textContent = cell.v == null ? "" : String(cell.v);
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      wrap.appendChild(table);
      return wrap;
    }

    function renderResult(data) {
      result.innerHTML = "";
      result.classList.add("show");

      var meta = el("div", "rw-meta");
      meta.appendChild(el("span", null, "查询：" + data.query + "（" + data.match_type + "）"));
      meta.appendChild(el("span", null, "窗口：" + data.range.start + " 至 " + data.range.end));
      meta.appendChild(el("span", null, "实时拉取于：" + data.fetched_at));
      meta.appendChild(el("span", null, "命中 " + data.matched + " 个活动" + (data.truncated ? "（明细表仅显示前 50 条）" : "")));
      result.appendChild(meta);

      if (data.totals) result.appendChild(renderTotals(data.totals));

      if (data.note) result.appendChild(el("p", "rw-note", data.note));

      if (Array.isArray(data.matches) && data.matches.length) {
        result.appendChild(renderTable(data.matches));
      } else {
        result.appendChild(el("div", "rw-empty",
          "该窗口内没有匹配的活动。可尝试更短的关键词（如活动名中的型号）或扩大日期窗口。"));
      }
    }

    function doRefresh() {
      var q = (input.value || "").trim();
      if (!q) {
        setStatus("err", "请先输入 ASIN / campaign_id / 活动名关键词。");
        input.focus();
        return;
      }

      var params = new URLSearchParams({ q: q });
      var range = readRangeFromPage();
      if (range) {
        params.set("start", range.start);
        params.set("end", range.end);
      }

      btn.disabled = true;
      var oldBtnText = btn.textContent;
      btn.textContent = "实时拉取中…";
      setStatus("", "正在从领星实时拉取（分页汇总，通常 3–10 秒），请稍候…");
      result.classList.remove("show");

      var controller = ("AbortController" in window) ? new AbortController() : null;
      var timer = controller ? setTimeout(function () { controller.abort(); }, REQUEST_TIMEOUT_MS) : null;

      fetch(API_BASE + "/api/refresh?" + params.toString(), controller ? { signal: controller.signal } : {})
        .then(function (resp) {
          return resp.json().catch(function () { return null; }).then(function (data) {
            if (!resp.ok || !data) {
              var msg = data && data.error ? data.error : ("服务返回 HTTP " + resp.status);
              throw new Error(msg);
            }
            return data;
          });
        })
        .then(function (data) {
          setStatus("ok", "刷新成功：" + data.matched + " 个匹配活动，数据为领星实时区间汇总（未写入看板全局图表）。");
          renderResult(data);
        })
        .catch(function (err) {
          result.classList.remove("show");
          if (err && err.name === "AbortError") {
            setStatus("err", "请求超时（超过 " + Math.round(REQUEST_TIMEOUT_MS / 1000) + " 秒），请稍后重试或缩小日期窗口。");
          } else if (err instanceof TypeError) {
            setStatus("err",
              "无法连接本地刷新服务 " + API_BASE + "。\n" +
              "请在 D:\\AI-项目\\销售业绩\\ad-dashboard 目录运行：python refresh_server.py\n" +
              "若你是通过 file:// 直接打开页面，请改用 http://127.0.0.1:8080/index.html 访问（浏览器会拒绝 file 源的跨域请求）。");
          } else {
            setStatus("err", "刷新失败：" + (err && err.message ? err.message : String(err)));
          }
        })
        .finally(function () {
          if (timer) clearTimeout(timer);
          btn.disabled = false;
          btn.textContent = oldBtnText;
        });
    }

    return card;
  }

  function init() {
    var shell = document.querySelector("main.dashboard-shell") || document.querySelector("main") || document.body;
    if (!shell || document.getElementById("rwCard")) return;
    injectStyle();
    shell.insertBefore(buildCard(), shell.firstChild);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
