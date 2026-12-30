#!/usr/bin/env python3
"""广告活动诊断引擎 — 对每个活动跑规则生成优化建议"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
payload = json.loads(open(OUT / "data/ad_detail_data.json", encoding="utf-8").read())

def f(v):
    try: return float(v)
    except: return 0.0

campaigns = payload["campaigns"]
keywords = payload["keywords"]
search_terms = payload["search_terms"]

kw_by_campaign = {}
for k in keywords:
    cid = k.get("campaign_id")
    if cid: kw_by_campaign.setdefault(cid, []).append(k)
st_by_campaign = {}
for s in search_terms:
    cid = s.get("campaign_id")
    if cid: st_by_campaign.setdefault(cid, []).append(s)


def diagnose_campaign(c):
    cid = c.get("campaign_id")
    stype = (c.get("sponsored_type") or "").lower()
    spends = f(c.get("spends"))
    sales = f(c.get("sales"))
    orders = f(c.get("orders"))
    impr = f(c.get("impressions"))
    clicks = f(c.get("clicks"))
    ctr = f(c.get("ctr"))
    acos = f(c.get("acos"))
    roas = f(c.get("roas"))
    cpc = f(c.get("cpc"))
    cvr = f(c.get("cvr"))
    state = c.get("state")
    portfolio = c.get("portfolio_name") or "(未分组)"

    issues = []
    positives = []

    # === 活动级规则 ===
    if acos >= 50 and spends >= 100:
        issues.append({
            "level": "critical",
            "rule": "R_HIGH_ACOS",
            "title": "ACOS 严重超标，建议停投或大幅减竞价",
            "detail": f"ACOS {acos:.1f}% > 50%，花费 ${spends:.0f}。建议立即停投该活动，或把基础竞价下调 40-50%，并加否定词。",
        })
    elif acos >= 40 and spends >= 50:
        issues.append({
            "level": "warn",
            "rule": "R_WARN_ACOS",
            "title": "ACOS 偏高，建议下调竞价或加否定",
            "detail": f"ACOS {acos:.1f}% > 40%，花费 ${spends:.0f}。建议把基础竞价下调 20-30%，排查高 ACOS 关键词并否定。",
        })

    if state == "enabled" and spends < 0.01:
        issues.append({
            "level": "warn",
            "rule": "R_ZERO_SPENDS_ENABLED",
            "title": "活动处于启用状态但无花费",
            "detail": "活动 enabled 但近30天花费为 0。可能原因：预算耗尽、所有关键词被暂停、竞价低于底价、Listing 下架。请在领星后台检查活动详情。",
        })

    if clicks >= 20 and orders < 1:
        issues.append({
            "level": "critical",
            "rule": "R_NO_CONV",
            "title": "有点击但零转化，Listing/竞价有问题",
            "detail": f"{clicks:.0f} 次点击 → 0 订单。排查方向：(1) Listing 页面加载/价格是否有竞争力；(2) 关键词是否精准匹配目标人群；(3) 差评/QA 是否有硬伤。",
        })

    if impr >= 5000 and ctr < 0.3 and stype == "sp":
        issues.append({
            "level": "warn",
            "rule": "R_LOW_CTR",
            "title": "CTR 偏低，主图/标题/价格需优化",
            "detail": f"曝光 {impr:.0f} 但 CTR 仅 {ctr:.2f}%（行业均值 ~0.5-0.8%）。建议：换主图 A/B test、标题前置核心卖点、对比竞品价格。",
        })

    if portfolio == "(未分组)" and spends > 0:
        issues.append({
            "level": "info",
            "rule": "R_NO_PORTFOLIO",
            "title": "未归入 Portfolio，建议归类方便管理",
            "detail": f"花费 ${spends:.0f} 的活动未归入任何 Portfolio。建议按品类/季节性归类，便于预算分配和绩效评估。",
        })

    if state == "paused" and roas >= 4 and spends >= 30:
        positives.append({
            "level": "pos",
            "rule": "R_RESUME_OPPORTUNITY",
            "title": "活动表现优秀但被暂停，值得重启",
            "detail": f"暂停活动历史 ROAS {roas:.2f}、ACOS {acos:.1f}%、花费 ${spends:.0f}，值得恢复投放。",
        })

    if roas >= 5 and spends >= 50 and acos <= 20:
        positives.append({
            "level": "pos",
            "rule": "R_GOOD_ROAS",
            "title": "ROAS 表现优秀，建议加预算扩投",
            "detail": f"ROAS {roas:.2f}、ACOS {acos:.1f}%，属于优质活动。建议预算 +20-30%，或新建相似活动扩展流量。",
        })

    # === 关键词级 ===
    kws = kw_by_campaign.get(cid, [])
    if kws:
        bad_kw = [k for k in kws if f(k.get("acos")) >= 60 and f(k.get("spends")) >= 20]
        zero_conv_kw = [k for k in kws if f(k.get("clicks")) >= 10 and f(k.get("orders")) < 1 and f(k.get("spends")) >= 5]
        good_kw = [k for k in kws if f(k.get("roas")) >= 8 and f(k.get("spends")) >= 20]

        if bad_kw:
            issues.append({
                "level": "critical",
                "rule": "R_BAD_KEYWORDS",
                "title": f"{len(bad_kw)} 个关键词 ACOS >= 60%，建议加入否定词",
                "detail": "高 ACOS 关键词（ACOS>=60%，花费>=$20）：" +
                          "、".join(f"{k.get('keyword_text','?')} (ACOS {f(k.get('acos')):.0f}%, ${f(k.get('spends')):.0f})" for k in bad_kw[:5]) +
                          (" 等" if len(bad_kw) > 5 else "") +
                          "。直接否定这些词，或下调竞价 40%。",
            })
        if zero_conv_kw:
            issues.append({
                "level": "warn",
                "rule": "R_ZERO_CONV_KEYWORDS",
                "title": f"{len(zero_conv_kw)} 个关键词有点击无转化，价值低",
                "detail": "零转化关键词（点击>=10、花费>=$5、订单=0）：" +
                          "、".join(f"{k.get('keyword_text','?')} ({f(k.get('clicks')):.0f} 点击, ${f(k.get('spends')):.0f})" for k in zero_conv_kw[:5]) +
                          (" 等" if len(zero_conv_kw) > 5 else "") +
                          "。建议下调竞价或否定。",
            })
        if good_kw:
            positives.append({
                "level": "pos",
                "rule": "R_GOOD_KEYWORDS",
                "title": f"{len(good_kw)} 个关键词 ROAS >= 8，建议转 exact 匹配扩投",
                "detail": "优质关键词（ROAS>=8、花费>=$20）：" +
                          "、".join(f"{k.get('keyword_text','?')} (ROAS {f(k.get('roas')):.1f}, ${f(k.get('spends')):.0f})" for k in good_kw[:5]) +
                          (" 等" if len(good_kw) > 5 else "") +
                          "。建议：(1) 新建 exact 匹配广告组只投这些词；(2) 提升竞价抢占顶部位置。",
            })

    # === 搜索词级 ===
    sts = st_by_campaign.get(cid, [])
    if sts:
        bad_st = [s for s in sts if f(s.get("acos")) >= 60 and f(s.get("spends")) >= 15]
        good_st = [s for s in sts if f(s.get("roas")) >= 8 and f(s.get("spends")) >= 15]

        if bad_st:
            issues.append({
                "level": "critical",
                "rule": "R_BAD_SEARCH_TERMS",
                "title": f"{len(bad_st)} 个搜索词高 ACOS，建议加入否定词",
                "detail": "高 ACOS 搜索词（ACOS>=60%，花费>=$15）：" +
                          "、".join(f"{s.get('target_text','?')} (ACOS {f(s.get('acos')):.0f}%, ${f(s.get('spends')):.0f})" for s in bad_st[:5]) +
                          (" 等" if len(bad_st) > 5 else "") +
                          "。立即在对应 Keyword 层加 Negative Phrase/Negative Exact。",
            })
        if good_st:
            positives.append({
                "level": "pos",
                "rule": "R_GOOD_SEARCH_TERMS",
                "title": f"{len(good_st)} 个搜索词表现极佳，建议转成 exact 关键词",
                "detail": "优质搜索词（ROAS>=8、花费>=$15）：" +
                          "、".join(f"{s.get('target_text','?')} (ROAS {f(s.get('roas')):.1f}, ${f(s.get('spends')):.0f})" for s in good_st[:5]) +
                          (" 等" if len(good_st) > 5 else "") +
                          "。在广告组里新建 Exact Match 关键词，锁定这些高转化搜索词。",
            })

    level_pri = {"critical": 0, "warn": 1, "info": 2}
    issues.sort(key=lambda x: level_pri.get(x["level"], 9))
    return issues, positives


# 跑诊断
diagnostics = {}
critical_count = warn_count = info_count = pos_count = 0

for c in campaigns:
    issues, positives = diagnose_campaign(c)
    diagnostics[c["campaign_id"]] = {
        "name": c.get("name"),
        "portfolio_name": c.get("portfolio_name") or "(未分组)",
        "sponsored_type": c.get("sponsored_type"),
        "state": c.get("state"),
        "spends": f(c.get("spends")),
        "sales": f(c.get("sales")),
        "acos": f(c.get("acos")),
        "roas": f(c.get("roas")),
        "issues": issues,
        "positives": positives,
    }
    critical_count += sum(1 for i in issues if i["level"] == "critical")
    warn_count += sum(1 for i in issues if i["level"] == "warn")
    info_count += sum(1 for i in issues if i["level"] == "info")
    pos_count += len(positives)

print("诊断完成 ✅")
print(f"  诊断活动总数: {len(diagnostics)}")
print(f"  Critical: {critical_count}")
print(f"  Warning:  {warn_count}")
print(f"  Info:     {info_count}")
print(f"  Positives (机会): {pos_count}")
print()

print("=== Top 15 最需优化的活动 ===")
scored = sorted(diagnostics.items(), key=lambda kv: (
    sum(3 for i in kv[1]["issues"] if i["level"] == "critical") +
    sum(2 for i in kv[1]["issues"] if i["level"] == "warn") +
    sum(1 for i in kv[1]["issues"] if i["level"] == "info")
), reverse=True)
for cid, d in scored[:15]:
    severity = "🔴" if any(i["level"] == "critical" for i in d["issues"]) else "🟠" if any(i["level"] == "warn" for i in d["issues"]) else "🔵"
    print(f"{severity} [{d['portfolio_name']}] {d['name']} | ACOS {d['acos']:.1f}% | ${d['spends']:.0f} | {len(d['issues'])} issue / {len(d['positives'])} pos")
    for i in d["issues"][:2]:
        print(f"   → {i['title']}")
    print()

# 保存
json.dump(diagnostics, open(OUT / "data/diagnostics.json", "w", encoding="utf-8"), ensure_ascii=False)
print(f"\n✅ diagnostics.json ({(OUT / 'data/diagnostics.json').stat().st_size/1024:.1f} KB)")
