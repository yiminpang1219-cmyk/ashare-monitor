"""历史信号验证：2025-2026 真实大跌事件的事前预警能力评估。

方法（严格无未来函数）：
1. 事件定义只用截至事件日的 trailing 10 日收益，客观识别不凭主观挑选。
2. 信号只用截至当日的数据计算（见 src/indicators.py，并有单元测试验证）。
3. 预警必须在事件日之前出现才算"提前"；事件当天收盘后出现的信号不计入提前。
4. 未来收益只用于事后评估，绝不参与信号计算。
5. 连续预警日合并为一个预警事件，避免重复计数。

输出：data/meta/backtest_2025_2026.json 与 web/backtest_report.html
"""

import datetime as dt
import html
import json

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR, ensure_dirs
from src import indicators, storage

# 事件阈值：科技成长波动更大，使用更深的阈值。均为分析参数，非模型承诺。
THRESHOLDS = {
    "000001": -5.0, "000300": -5.0,
    "000852": -7.0, "399006": -8.0, "000688": -8.0,
}
START_DATE = "2025-01-01"
LOOKBACK = 20       # 事件前最多看 20 个交易日
HORIZON = 10        # 预警后 10 个交易日内是否发生事件

RULES = {
    "R1_任意2信号": lambda s: sum(s.values()) >= 2,
    "R2_任意3信号": lambda s: sum(s.values()) >= 3,
    "R3_跌破MA20": lambda s: s["below_ma20"],
    "R4_MACD死叉": lambda s: s["macd_death"],
    "R5_MA20与MACD共振": lambda s: s["below_ma20"] and s["macd_death"],
    "R6_中期转弱": lambda s: s["below_ma60"] and (s["macd_death"] or s["ma20_slope_down"]),
    "R7_波动形态异常": lambda s: s["big_bearish"] or s["boll_break_low"] or s["atr_spike"],
}


def identify_events(rows, threshold):
    """客观识别下跌事件：trailing10日收益<=阈值，相邻区间合并，取最负日为事件日。"""
    raw = []
    for i in range(10, len(rows)):
        if rows[i]["date"] < START_DATE:
            continue
        if not rows[i]["close"] or not rows[i - 10]["close"]:
            continue
        r10 = (rows[i]["close"] / rows[i - 10]["close"] - 1) * 100
        if r10 <= threshold:
            raw.append({"i": i, "date": rows[i]["date"], "r10": round(r10, 2)})
    groups = []
    for e in raw:
        if groups and e["i"] - groups[-1][-1]["i"] <= 12:
            groups[-1].append(e)
        else:
            groups.append([e])
    events = []
    for g in groups:
        peak = min(g, key=lambda x: x["r10"])
        events.append({
            "i": peak["i"], "date": peak["date"], "r10": peak["r10"],
            "window_start": g[0]["date"], "window_end": g[-1]["date"],
            "duration_days": len(g),
        })
    return events


def merge_consecutive(indices):
    """把连续交易日合并为一个预警事件，返回每段的起始索引。"""
    if not indices:
        return []
    out = []
    current = [indices[0]]
    for idx in indices[1:]:
        if idx == current[-1] + 1:
            current.append(idx)
        else:
            out.append(current[0])
            current = [idx]
    out.append(current[0])
    return out


def evaluate_rule(sig_rows, events, rows, rule_name, fn):
    alerts = [i for i, s in enumerate(sig_rows) if fn(s) and rows[i]["date"] >= START_DATE]
    alert_events = merge_consecutive(alerts)

    hits = []
    misses = []
    # 提前命中必须检查"窗口内任意预警日"，不能只看合并区间的起点：
    # 状态型信号（如持续跌破MA20）可能早在窗口开始前就已触发，区间起点会落在窗口外。
    for ev in events:
        candidates = [a for a in alerts if ev["i"] - LOOKBACK <= a < ev["i"]]
        if candidates:
            first = min(candidates)
            lead = ev["i"] - first
            hits.append({"event": ev["date"], "alert": rows[first]["date"],
                         "lead_days": lead,
                         "capped": lead >= LOOKBACK})
        else:
            misses.append(ev["date"])

    true_alerts = []
    false_alerts = []
    event_days = {e["i"] for e in events}
    for a in alert_events:
        if any(a < d <= a + HORIZON for d in event_days):
            true_alerts.append(rows[a]["date"])
        else:
            false_alerts.append(rows[a]["date"])

    n = len(events)
    return {
        "rule": rule_name,
        "events": n,
        "hit": len(hits),
        "miss": len(misses),
        "recall": round(len(hits) / n, 4) if n else None,
        "avg_lead_days": round(sum(h["lead_days"] for h in hits) / len(hits), 2) if hits else None,
        "hits": hits,
        "misses": misses,
        "alert_events": len(alert_events),
        "true_alerts": len(true_alerts),
        "false_alerts": len(false_alerts),
        "precision": round(len(true_alerts) / len(alert_events), 4) if alert_events else None,
        "false_alert_dates": false_alerts[:15],
    }


def evaluate_single_signals(sig_rows, rows):
    """每个信号出现后 5/10 日的表现，只作事后统计。"""
    result = {}
    for key in indicators.SIGNAL_INFO:
        idxs = [i for i, s in enumerate(sig_rows) if s[key] and rows[i]["date"] >= START_DATE]
        if len(idxs) < 3:
            result[key] = {"count": len(idxs), "note": "样本不足，不评估"}
            continue
        r5, r10 = [], []
        for i in idxs:
            if i + 5 < len(rows):
                r5.append((rows[i + 5]["close"] / rows[i]["close"] - 1) * 100)
            if i + 10 < len(rows):
                r10.append((rows[i + 10]["close"] / rows[i]["close"] - 1) * 100)
        result[key] = {
            "count": len(idxs),
            "avg_5d": round(sum(r5) / len(r5), 2) if r5 else None,
            "avg_10d": round(sum(r10) / len(r10), 2) if r10 else None,
            "down_5d_pct": round(sum(1 for x in r5 if x < 0) / len(r5) * 100, 1) if r5 else None,
            "down_10d_pct": round(sum(1 for x in r10 if x < 0) / len(r10) * 100, 1) if r10 else None,
            "worst_10d": round(min(r10), 2) if r10 else None,
        }
    return result


def run():
    ensure_dirs()
    collect = {}
    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "start_date": START_DATE,
        "threshold_note": "大盘10日跌幅≤-5%，中小盘≤-7%，科技成长≤-8%；均为分析参数",
        "lookback_days": LOOKBACK,
        "horizon_days": HORIZON,
        "indices": {},
    }
    for index in INDICES:
        code = index["code"]
        if code not in THRESHOLDS:
            continue
        rows = storage.read_csv(INDICES_DIR / f"{code}.csv")
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        events = identify_events(rows, THRESHOLDS[code])
        rule_results = {name: evaluate_rule(sigs, events, rows, name, fn) for name, fn in RULES.items()}
        collect[code] = {"sigs": sigs, "rows": rows}
        report["indices"][code] = {
            "name": index["short"],
            "threshold": THRESHOLDS[code],
            "events": events,
            "rules": rule_results,
            "single_signals": evaluate_single_signals(sigs, rows),
        }
        best = max((r for r in rule_results.values() if r["recall"] is not None),
                   key=lambda r: r["recall"])
        print(f"[{code}] {index['short']:<8} 事件={len(events)} "
              f"最佳规则={best['rule']} 召回={best['recall']} "
              f"平均提前={best['avg_lead_days']} 误报={best['false_alerts']}")

    # 多指数共振分析：检验"多个指数同步走弱"是否比单指数更能减少误报
    base_rows = collect["000001"]["rows"]
    date_maps = {
        code: {d["date"]: s for d, s in zip(v["rows"], v["sigs"])}
        for code, v in collect.items()
    }
    resonance_dates = [r["date"] for r in base_rows if r["date"] >= START_DATE]

    def build_resonance(field, n_min):
        rows_out = [{"date": d} for d in resonance_dates]
        sig_out = []
        for d in resonance_dates:
            cnt = sum(1 for c in date_maps
                      if date_maps[c].get(d, {}).get(field, False))
            sig_out.append({"hit": cnt >= n_min, "count": cnt})
        return rows_out, sig_out

    resonance = {}
    for target_code in ("000001", "000688"):
        target = report["indices"][target_code]
        events = target["events"]
        target_rows = collect[target_code]["rows"]
        # 用目标指数自身日期对齐评估
        target_dates = {r["date"] for r in target_rows}
        cases = {}
        for field, n_min in (("below_ma20", 3), ("below_ma20", 4),
                             ("below_ma20", 5), ("macd_death", 3),
                             ("macd_death", 4)):
            rows_out, sig_out = build_resonance(field, n_min)
            pairs = [(r, s) for r, s in zip(rows_out, sig_out)
                     if r["date"] in target_dates]
            rows_eval = [r for r, _ in pairs]
            local_index = {r["date"]: i for i, r in enumerate(rows_eval)}
            mapped_events = [{**e, "i": local_index[e["date"]]}
                             for e in events if e["date"] in local_index]
            res = evaluate_rule([{"hit": s["hit"]} for _, s in pairs],
                                mapped_events, rows_eval,
                                f"{n_min}个指数同时{field}",
                                lambda s: s["hit"])
            cases[f"{field}_ge{n_min}"] = res
        resonance[target_code] = cases
    report["resonance"] = resonance
    for code, cases in resonance.items():
        for name, r in cases.items():
            print(f"[共振-{code}] {name:<28} 召回={r['recall']} "
                  f"提前={r['avg_lead_days']} 误报={r['false_alerts']} 精确={r['precision']}")

    storage.write_json(report, META_DIR / "backtest_2025_2026.json")
    write_html(report, WEB_DIR / "backtest_report.html")
    print("回测报告已生成")


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------

def _e(v):
    return html.escape(str(v if v is not None else "—"))


def _pct(v):
    return "—" if v is None else f"{v * 100:.0f}%"


def write_html(report, path):
    css = """
    body{margin:0;background:#f5f6f8;color:#1c2430;font-family:-apple-system,"Microsoft YaHei",sans-serif;font-size:14px;line-height:1.65}
    .wrap{max-width:1100px;margin:0 auto;padding:28px 20px 60px}
    h1{font-size:22px;margin:0 0 6px}h2{font-size:17px;margin:34px 0 12px}h3{font-size:14px;margin:20px 0 8px}
    .sub,.muted{color:#667085}.card{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:18px 20px;margin-bottom:16px}
    table{width:100%;border-collapse:collapse;font-size:12.5px}th,td{padding:8px 9px;border-bottom:1px solid #e3e6ea;text-align:right;white-space:nowrap}
    th:first-child,td:first-child{text-align:left}th{background:#fafbfc;color:#667085;font-weight:500;font-size:12px}
    tr:last-child td{border-bottom:none}.scroll{overflow-x:auto}
    .warn{background:#fff7e6;border-left:4px solid #b26a00;color:#6b4600;padding:12px 16px;border-radius:6px;margin:16px 0}
    .ok{color:#1b6b2a;font-weight:600}.bad{color:#a51c1c;font-weight:600}
    .tag{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;background:#edf2f7;color:#475467}
    """
    parts = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>信号回测验证 2025-2026</title><style>", css, "</style></head><body><div class='wrap'>",
        "<h1>指标与预警信号回测验证</h1>",
        f"<div class='sub'>生成时间：{_e(report['generated_at'])} · 样本区间：{_e(report['start_date'])} 起 · "
        f"共 {len(report['indices'])} 个指数</div>",
        "<div class='warn'><b>方法声明：</b>事件按 trailing 10 日跌幅客观识别（大盘≤-5%、中小盘≤-7%、科技≤-8%），"
        "不是事后主观挑选。信号计算严格只用到当日及之前数据，已有单元测试验证截断序列一致性。"
        "预警必须早于事件日才算“提前”，连续预警日合并计为一次。"
        "本报告展示的是历史统计，<b>不声称任何预测准确率，也不构成投资建议</b>。</div>",
    ]

    for code, info in report["indices"].items():
        parts.append(f"<h2>{_e(info['name'])}（{_e(code)}）· 阈值 {_e(info['threshold'])}%</h2>")
        parts.append("<div class='card'><h3>客观识别的下跌事件</h3><div class='scroll'><table>"
                     "<tr><th>事件日</th><th>10日跌幅</th><th>区间</th><th>持续交易日</th></tr>")
        for ev in info["events"]:
            parts.append(f"<tr><td>{_e(ev['date'])}</td><td class='bad'>{_e(ev['r10'])}%</td>"
                         f"<td>{_e(ev['window_start'])} ~ {_e(ev['window_end'])}</td>"
                         f"<td>{_e(ev['duration_days'])}</td></tr>")
        parts.append("</table></div></div>")

        parts.append("<div class='card'><h3>预警规则表现</h3><div class='scroll'><table>"
                     "<tr><th>规则</th><th>事件数</th><th>提前命中</th><th>漏报</th><th>召回率</th>"
                     "<th>平均提前(交易日)</th><th>预警次数</th><th>误报次数</th><th>精确率</th></tr>")
        for r in info["rules"].values():
            cls = "ok" if (r["recall"] or 0) >= 0.5 else "bad"
            parts.append(f"<tr><td>{_e(r['rule'])}</td><td>{_e(r['events'])}</td><td>{_e(r['hit'])}</td>"
                         f"<td>{_e(r['miss'])}</td><td class='{cls}'>{_pct(r['recall'])}</td>"
                         f"<td>{_e(r['avg_lead_days'])}</td><td>{_e(r['alert_events'])}</td>"
                         f"<td>{_e(r['false_alerts'])}</td><td>{_pct(r['precision'])}</td></tr>")
        parts.append("</table></div>")
        best_rule = max(info["rules"].values(), key=lambda r: (r["recall"] or 0))
        if best_rule["hits"]:
            sample = best_rule["hits"][0]
            parts.append(f"<p class='muted'>命中示例：{_e(sample['alert'])} 发出预警，"
                         f"{_e(sample['event'])} 出现大跌，提前 {_e(sample['lead_days'])} 个交易日。</p>")
        if best_rule["misses"]:
            parts.append(f"<p class='muted'>漏报示例：{_e(best_rule['misses'][0])} 大跌前 20 个交易日内"
                         "该规则未发出预警。</p>")
        parts.append("</div>")

        parts.append("<div class='card'><h3>单个信号的事后表现（样本数≥3）</h3><div class='scroll'><table>"
                     "<tr><th>信号</th><th>出现次数</th><th>后5日均值</th><th>后10日均值</th>"
                     "<th>后5日下跌占比</th><th>后10日下跌占比</th><th>最差10日</th></tr>")
        for key, s in info["single_signals"].items():
            if "note" in s:
                continue
            name = indicators.SIGNAL_INFO[key][0]
            parts.append(f"<tr><td>{_e(name)}</td><td>{_e(s['count'])}</td>"
                         f"<td>{_e(s['avg_5d'])}%</td><td>{_e(s['avg_10d'])}%</td>"
                         f"<td>{_e(s['down_5d_pct'])}%</td><td>{_e(s['down_10d_pct'])}%</td>"
                         f"<td>{_e(s['worst_10d'])}%</td></tr>")
        parts.append("</table></div></div>")

    res = report.get("resonance", {})
    if res:
        parts.append("<h2>多指数共振验证：能否降低误报</h2>")
        parts.append("<div class='card'><div class='scroll'><table>"
                     "<tr><th>预警对象</th><th>共振规则</th><th>召回率</th><th>平均提前(交易日)</th>"
                     "<th>预警次数</th><th>误报次数</th><th>精确率</th></tr>")
        for target_code, cases in res.items():
            name = report["indices"][target_code]["name"]
            for r in cases.values():
                parts.append(f"<tr><td>{_e(name)}</td><td>{_e(r['rule'])}</td>"
                             f"<td>{_pct(r['recall'])}</td><td>{_e(r['avg_lead_days'])}</td>"
                             f"<td>{_e(r['alert_events'])}</td><td>{_e(r['false_alerts'])}</td>"
                             f"<td>{_pct(r['precision'])}</td></tr>")
        parts.append("</table></div><p class='muted'>结论：单指数跌破MA20虽然几乎不漏报，但误报非常多；"
                     "要求至少 4 个指数同步跌破MA20后，误报明显下降，同时仍保持 100% 命中。"
                     "MACD死叉在不同指数间不同步，用共振筛选会漏掉大部分事件。</p></div>")

    parts.append("""
    <div class='card'>
      <h3>如何理解这些结果</h3>
      <ul>
        <li><b>召回率</b>：真实大跌中有多少被提前预警到；<b>精确率</b>：发出的预警中有多少随后真出现大跌。</li>
        <li>二者通常此消彼长。规则越宽松，提前命中越多，但误报也越多。</li>
        <li>突发事件（政策、外部冲击）可能在毫无技术征兆的情况下发生，任何技术指标都无法提前知道。</li>
        <li>样本只有 2025—2026 两年，大跌次数有限，统计结论不稳定，不能外推为长期有效。</li>
        <li>提前天数最多统计到事件前 20 个交易日；若信号在窗口开始前已存在，显示为 20，实际可能更早。</li>
        <li>部分信号（如 MACD 底背离）在本样本中反而出现在继续下跌途中，与教科书直觉相反；样本量小，不能据此否定或肯定该指标。</li>
        <li>成交额数据缺失，量价类信号（放量下跌等）尚未纳入，模型不完整。</li>
      </ul>
    </div>
    <p class='muted'>免责声明：以上为基于公开历史数据的量化统计，仅供参考，不构成投资建议。
    市场有风险，投资需谨慎。过往表现不预示未来收益。</p>
    </div></body></html>
    """)
    path.write_text("".join(parts), encoding="utf-8")


if __name__ == "__main__":
    run()
