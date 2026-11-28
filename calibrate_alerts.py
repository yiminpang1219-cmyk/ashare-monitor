"""按用户要求校准预警提前量：目标为约一周（5—10 个交易日）。

背景：之前 escape_top_bottom.py 用 20 个交易日作为命中窗口，用户反馈
"提前18个交易日太早，会影响判断"。本脚本把窗口收紧，并在样本内/外
分别统计，检验收紧后哪些规则仍能在高点附近给出信号。

严格原则：
1. 信号只用截至当日的数据；
2. 顶部事件由后续价格客观识别，不人为挑选；
3. 命中分两档：
   - window10：高点前 10 个交易日内出现信号；
   - effective：高点前 10 日内且信号日价格不低于高点价格的 97%
     （避免在已经跌了 10% 的半山腰喊"逃顶"）；
4. 平均提前天数只统计命中的事件；
5. 误报数与精确率按合并后的信号区间统计，样本内外分开。
"""

import datetime as dt
import json
import statistics

from config import INDICES, INDICES_DIR, META_DIR
from escape_top_bottom import (
    ALERT_HORIZON, DEPTH, IS_START, OOS_END, OOS_START,
    TOP_RULES, build_features, identify_episodes,
)
IS_END = "2030-12-31"
from src import indicators, storage

# 用户要求的"一周左右"：主窗口 5—10 个交易日；另保留 20 日做对照。
WINDOWS = (5, 10, 20)


def evaluate_window(flags, episodes, rows, window, min_price_ratio=0.97):
    hits, misses = [], []
    for ev in episodes:
        lo = max(0, ev["peak_i"] - window)
        cand = [i for i in range(lo, ev["peak_i"] + 1) if flags[i]]
        if not cand:
            misses.append(ev["peak_date"])
            continue
        a = min(cand)  # 若窗口内多次触发，取最早一次
        price_ratio = rows[a]["close"] / rows[ev["peak_i"]]["close"]
        hits.append({
            "peak_date": ev["peak_date"],
            "alert_date": rows[a]["date"],
            "lead_days": ev["peak_i"] - a,
            "price_ratio": round(price_ratio, 4),
            "effective": price_ratio >= min_price_ratio,
            "final_drawdown": ev["drawdown_pct"],
        })
    return {
        "window": window,
        "events": len(episodes),
        "hits": len(hits),
        "misses": misses,
        "recall": round(len(hits) / len(episodes), 3) if episodes else None,
        "effective": sum(1 for h in hits if h["effective"]),
        "effective_rate": round(sum(1 for h in hits if h["effective"]) / len(episodes), 3)
        if episodes else None,
        "avg_lead": round(statistics.mean(h["lead_days"] for h in hits), 1) if hits else None,
        "median_lead": round(statistics.median(h["lead_days"] for h in hits), 1) if hits else None,
        "avg_price_ratio": round(statistics.mean(h["price_ratio"] for h in hits), 4) if hits else None,
        "detail": hits,
    }


def merged_alerts(flags, rows, start, end):
    """把连续触发合并成一次预警，避免同一波风险被重复计数。"""
    out = []
    for i, flag in enumerate(flags):
        if not flag or not (start <= rows[i]["date"] <= end):
            continue
        if out and i - out[-1] <= 5:
            continue
        out.append(i)
    return out


def alert_stats(alerts, episodes, rows):
    peaks = {e["peak_i"] for e in episodes}
    true_alerts = []
    false_alerts = []
    for a in alerts:
        if any(a <= p <= a + ALERT_HORIZON for p in peaks):
            true_alerts.append(rows[a]["date"])
        else:
            false_alerts.append(rows[a]["date"])
    precision = round(len(true_alerts) / len(alerts), 3) if alerts else None
    return {
        "alerts": len(alerts),
        "true_alerts": len(true_alerts),
        "false_alerts": len(false_alerts),
        "precision": precision,
        "false_dates": false_alerts,
    }


def main():
    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "purpose": "把逃顶预警窗口校准到约一周（5—10 个交易日），并保留 20 日对照",
        "windows": list(WINDOWS),
        "indices": {},
    }
    for index in INDICES:
        code = index["code"]
        rows = storage.read_csv(INDICES_DIR / (code + ".csv"))
        if not rows:
            continue
        ind = indicators.compute(rows)
        sig = indicators.detect_signals(rows, ind)
        feats = build_features(rows, ind, sig)
        episodes = identify_episodes(rows, DEPTH[code])
        is_eps = [e for e in episodes if IS_START <= e["peak_date"] <= IS_END]
        oos_eps = [e for e in episodes if OOS_START <= e["peak_date"] <= OOS_END]

        rules = {}
        for name, fn in TOP_RULES.items():
            flags = [bool(fn(f)) for f in feats]
            is_r = {w: evaluate_window(flags, is_eps, rows, w) for w in WINDOWS}
            oos_r = {w: evaluate_window(flags, oos_eps, rows, w) for w in WINDOWS}
            is_alerts = merged_alerts(flags, rows, IS_START, IS_END)
            oos_alerts = merged_alerts(flags, rows, OOS_START, OOS_END)
            rules[name] = {
                "is": is_r,
                "oos": oos_r,
                "is_alert_stats": alert_stats(is_alerts, is_eps, rows),
                "oos_alert_stats": alert_stats(oos_alerts, oos_eps, rows),
            }
        report["indices"][code] = {
            "name": index["short"],
            "is_events": len(is_eps),
            "oos_events": len(oos_eps),
            "is_episodes": [
                {"peak": e["peak_date"], "trough": e["trough_date"],
                 "dd": e["drawdown_pct"]} for e in is_eps
            ],
            "rules": rules,
        }

    storage.write_json(report, META_DIR / "alert_calibration.json")
    _write_html(report)
    for code, info in report["indices"].items():
        print(f"[{info['name']}] 样本内事件={info['is_events']} 样本外={info['oos_events']}")
        for name, r in info["rules"].items():
            a = r["is"][10]
            b = r["oos"][10]
            print(f"  {name:<32} 10日窗口 IS召回={a['recall']} 有效={a['effective_rate']} "
                  f"误报={r['is_alert_stats']['false_alerts']} | OOS召回={b['recall']} "
                  f"有效={b['effective_rate']} 误报={r['oos_alert_stats']['false_alerts']}")
    return 0


def _fmt(value, suffix=""):
    if value is None:
        return "—"
    if isinstance(value, float) and 0 <= value <= 1:
        return f"{value * 100:.0f}%{suffix}"
    return f"{value}{suffix}"


def _write_html(report):
    p = []
    p.append("""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>预警提前量校准：一周尺度</title>
<style>
body{font-family:-apple-system,"Microsoft YaHei",sans-serif;background:#f6f7f9;color:#1c2430;margin:0;padding:24px}
.wrap{max-width:1200px;margin:auto}h1{font-size:24px}h2{font-size:19px;margin-top:32px}
.card{background:#fff;border:1px solid #dfe3e8;border-radius:10px;padding:18px;margin:14px 0}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #e8ebef;padding:8px;text-align:left;white-space:nowrap}
th{background:#f2f4f7}tr:hover td{background:#fafbfc}.scroll{overflow-x:auto}
.good{color:#c62828;font-weight:700}.bad{color:#2e7d32}.muted{color:#68717d;font-size:13px;line-height:1.7}
.tag{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;background:#edf1f5;margin-right:6px}
</style></head><body><div class="wrap">""")
    p.append("<h1>预警提前量校准：从 20 个交易日收窄到一周</h1>")
    p.append(f"<p class='muted'>生成时间：{report['generated_at']} ｜ 目标窗口：5—10 个交易日 ｜ "
             "20 日窗口仅作对照。所有信号只用截至当日的数据计算，不存在未来函数。</p>")
    p.append("<div class='card'><h2>怎么读这张表</h2><p class='muted'>"
             "「召回」= 深跌前指定窗口内出现过信号的事件比例；"
             "「有效」= 信号出现在高点前 10 日内、且信号日价格仍在高点 97% 以上；"
             "「误报」= 之后 20 个交易日内没有任何高点的一段独立预警。"
             "样本内为 2025—2026，样本外为 2014—2024。窗口越窄，命中越难但越有用。</p></div>")
    for code, info in report["indices"].items():
        p.append(f"<div class='card'><h2>{info['name']}（{code}）</h2>")
        p.append(f"<p class='muted'>样本内事件 {info['is_events']} 次，样本外事件 {info['oos_events']} 次。"
                 f"深跌阈值与 escape_top_bottom.py 一致。</p>")
        p.append("<div class='scroll'><table><tr><th>规则</th><th>窗口</th>"
                 "<th>样本内召回</th><th>有效</th><th>平均提前</th><th>中位提前</th>"
                 "<th>样本外召回</th><th>有效</th><th>误报(内/外)</th></tr>")
        for name, r in info["rules"].items():
            for w in (10, 5, 20):
                a, b = r["is"][w], r["oos"][w]
                fa = r["is_alert_stats"]["false_alerts"]
                fb = r["oos_alert_stats"]["false_alerts"]
                cls = "good" if (a["effective_rate"] or 0) >= 0.3 and w == 10 else ""
                p.append(f"<tr><td>{name}</td><td>{w}日</td>"
                         f"<td class='{cls}'>{_fmt(a['recall'])}</td><td>{_fmt(a['effective_rate'])}</td>"
                         f"<td>{_fmt(a['avg_lead'], '日')}</td><td>{_fmt(a['median_lead'], '日')}</td>"
                         f"<td>{_fmt(b['recall'])}</td><td>{_fmt(b['effective_rate'])}</td>"
                         f"<td>{fa}/{fb}</td></tr>")
        p.append("</table></div></div>")
    p.append("<div class='card'><h2>结论与局限</h2><p class='muted'>"
             "收窄到一周后，若某规则的有效逃顶率明显下降，说明它此前只是提前很久发出警示，"
             "并不适合作为「减仓时点」；若样本内外都保持稳定，才值得放进日常预警。"
             "深跌事件本身数量有限（尤其科技指数），误报依然常见，任何规则都不能当作确定预测。"
             "</p></div>")
    p.append("<p class='muted'>免责声明：以上基于公开历史数据的量化统计，仅供参考，不构成投资建议。"
             "市场有风险，投资需谨慎；过往表现不预示未来收益。</p></div></body></html>")
    from config import WEB_DIR
    (WEB_DIR / "alert_calibration.html").write_text("".join(p), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
