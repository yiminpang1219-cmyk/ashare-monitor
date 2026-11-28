"""逃顶组合信号与底部金叉/买入信号的客观验证。

方法要点：
1. 下跌事件只用历史价格客观识别（滚动最高点回撤达到阈值），事后标注，不主观挑案例。
2. 所有信号特征只用截至当日的 OHLC 与指标；已用截断历史单元测试验证无未来函数。
3. 事件标注使用未来数据，但只用于事后评价，绝不进入信号计算。
4. 样本内 2025-01-01 起（用户关注的两年），样本外 2014-2024，用同一套固定参数检验。
5. 所有胜率、提前量都是历史统计，不声称预测能力，不构成投资建议。

输出：data/meta/escape_top_bottom.json 与 web/escape_top_bottom_report.html
"""

import datetime as dt
import html
import json
import statistics

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR, ensure_dirs
from src import indicators, storage

IS_START = "2025-01-01"
OOS_START = "2014-01-01"
OOS_END = "2024-12-31"
LOOKBACK = 20          # 事件高点前最多看 20 个交易日
ALERT_HORIZON = 20     # 预警后 20 个交易日内出现高点才算有效预警
TROUGH_WINDOW = 15     # 底部信号与事后低点允许偏离的交易日数

# 深跌阈值：科技成长波动更大，用更深的阈值；均为分析参数，不是模型承诺。
DEPTH = {
    "000001": -8.0, "000300": -10.0, "000905": -10.0,
    "000852": -12.0, "399006": -15.0, "000688": -15.0,
}

TOP_WEIGHTS = {
    "below_ma20": 10, "below_ma20_3d": 8, "ma20_slope_down": 12,
    "ma5_death_recent3": 8, "macd_death_above_recent3": 12,
    "macd_top_div_recent5": 8, "rsi_break": 8, "kdj_high_death_recent3": 6,
    "bear_align": 12, "below_ma60": 8, "high_zone": 8,
    "bearish_recent3": 8, "res_below": 10, "res_slope": 10,
}


# --------------------------------------------------------------------------
# 事件标注（事后）
# --------------------------------------------------------------------------

def identify_episodes(rows, threshold, look=60, rebound=0.05):
    """滚动最高点回撤达阈值 -> 记录高点与后续最低点。

    重要修正：一次深跌后的二次探底若没有先反弹超过 rebound，视为同一轮下跌，
    不另算新顶部事件，避免把下跌中途的预警误记为新一轮的“提前逃顶”。
    """
    out = []
    if not rows:
        return out
    peak_i = 0
    i = 1
    trough_close = None     # 在反弹达标前不允许触发新事件
    while i < len(rows):
        close = rows[i]["close"]
        if trough_close is not None:
            if close <= trough_close * (1 + rebound):
                if close > rows[peak_i]["close"]:
                    peak_i = i
                i += 1
                continue
            trough_close = None   # 反弹已确认，永久解锁，后续可以识别新的顶部
        if close > rows[peak_i]["close"]:
            peak_i = i
            i += 1
            continue
        dd = (close / rows[peak_i]["close"] - 1) * 100
        if dd <= threshold:
            end = min(len(rows), i + look + 1)
            trough_i = min(range(i, end), key=lambda j: rows[j]["close"])
            out.append({
                "peak_i": peak_i, "trough_i": trough_i,
                "peak_date": rows[peak_i]["date"], "trough_date": rows[trough_i]["date"],
                "peak_close": round(rows[peak_i]["close"], 2),
                "trough_close": round(rows[trough_i]["close"], 2),
                "drawdown_pct": round((rows[trough_i]["close"] / rows[peak_i]["close"] - 1) * 100, 2),
                "days_peak_to_trough": trough_i - peak_i,
            })
            peak_i = trough_i
            trough_close = rows[trough_i]["close"]
            i = trough_i + 1
            continue
        i += 1
    return out


# --------------------------------------------------------------------------
# 信号特征（严格时点）
# --------------------------------------------------------------------------

def _recent_any(sigs, key, i, n):
    return any(sigs[t].get(key, False) for t in range(max(0, i - n + 1), i + 1))


def build_features(rows, ind, sigs, resonance=None):
    """resonance: {date: {'below':bool,'slope':bool}}，可选；不传时共振项为 False。"""
    n = len(rows)
    resonance = resonance or {}
    feats = []
    below_days = 0
    for i in range(n):
        x, s = ind[i], sigs[i]
        close = x["close"]
        below = s["below_ma20"]
        below_days = below_days + 1 if below else 0

        w = rows[max(0, i - 59):i + 1]
        hi = max(r["high"] for r in w)
        lo = min(r["low"] for r in w)
        pos = 50.0 if hi == lo else (close - lo) / (hi - lo) * 100

        r6 = [x["rsi6"], ind[i - 1]["rsi6"] if i >= 1 else None,
              ind[i - 2]["rsi6"] if i >= 2 else None,
              ind[i - 3]["rsi6"] if i >= 3 else None]
        rsi_break = (all(v is not None for v in r6)
                     and max(r6[1:]) >= 65 and r6[0] <= 45)

        macd_death_above = False
        for t in range(max(0, i - 2), i + 1):
            if sigs[t]["macd_death"] and ind[t]["dif"] is not None and ind[t]["dif"] > 0:
                macd_death_above = True
                break

        res = resonance.get(rows[i]["date"], {})
        flags = {
            "below_ma20": below,
            "below_ma20_3d": below_days >= 3,
            "below_ma60": s["below_ma60"],
            "ma20_slope_down": s["ma20_slope_down"],
            "ma5_death_recent3": _recent_any(sigs, "ma5_death_ma10", i, 3),
            "macd_death_above_recent3": macd_death_above,
            "macd_death_recent3": _recent_any(sigs, "macd_death", i, 3),
            "macd_top_div_recent5": _recent_any(sigs, "macd_top_div", i, 5),
            "rsi_break": rsi_break,
            "kdj_high_death_recent3": _recent_any(sigs, "kdj_high_death", i, 3),
            "bear_align": s["bear_align"],
            "high_zone": pos >= 70,
            "bottom_zone": pos <= 25,
            "bearish_recent3": (_recent_any(sigs, "big_bearish", i, 3)
                                or _recent_any(sigs, "gap_down", i, 3)),
            "res_below": bool(res.get("below", False)),
            "res_slope": bool(res.get("slope", False)),
        }
        flags["top_score"] = min(100, sum(w for k, w in TOP_WEIGHTS.items() if flags.get(k)))
        flags.update({
            "date": rows[i]["date"], "close": close, "pos60": round(pos, 1),
            "rsi6": x["rsi6"], "rsi12": x["rsi12"],
            "dif": x["dif"], "dea": x["dea"], "macd_hist": x["macd_hist"],
            "ma5": x["ma5"], "ma10": x["ma10"], "ma20": x["ma20"], "ma60": x["ma60"],
            "below_ma20_days": below_days,
        })
        feats.append(flags)
    return feats


TOP_RULES = {
    "T1_MA5死叉MA10+MA20走平下行": lambda f: f["ma5_death_recent3"] and f["ma20_slope_down"],
    "T2_连续3日跌破MA20且MA20下行": lambda f: f["below_ma20_3d"] and f["ma20_slope_down"],
    "T3_零轴上MACD死叉+跌破MA20": lambda f: f["macd_death_above_recent3"] and f["below_ma20"],
    "T4_顶部评分≥45": lambda f: f["top_score"] >= 45,
    "T5_顶部评分≥55": lambda f: f["top_score"] >= 55,
    "T6_多指数共振跌破MA20+本指数MA20下行": lambda f: f["res_below"] and f["ma20_slope_down"],
    "T7_MACD顶背离+RSI急转弱": lambda f: f["macd_top_div_recent5"] and f["rsi_break"],
    "T8_空头排列+跌破MA60": lambda f: f["bear_align"] and f["below_ma60"],
    "T9_高位区MACD顶背离": lambda f: f["macd_top_div_recent5"] and f["pos60"] >= 95,
    "T10_高位区RSI超买": lambda f: f["pos60"] >= 95 and f["rsi6"] is not None and f["rsi6"] >= 75,
    "T11_高位顶背离+RSI偏热": lambda f: (f["macd_top_div_recent5"] and f["pos60"] >= 90
                                        and f["rsi6"] is not None and f["rsi6"] >= 70),
}


def _golden(series_a, series_b, i, threshold=None):
    if i < 1 or series_a[i] is None or series_b[i] is None:
        return False
    if series_a[i - 1] is None or series_b[i - 1] is None:
        return False
    if not (series_a[i - 1] <= series_b[i - 1] and series_a[i] > series_b[i]):
        return False
    return threshold is None or (series_a[i] is not None and series_a[i] < threshold)


def bottom_signals(rows, ind, feats):
    """返回与 rows 等长的底部信号字典；全部只使用截至当日数据。"""
    difs = [x["dif"] for x in ind]
    deas = [x["dea"] for x in ind]
    ks = [x["k"] for x in ind]
    ds = [x["d"] for x in ind]
    ma5s = [x["ma5"] for x in ind]
    ma10s = [x["ma10"] for x in ind]
    mas20 = [x["ma20"] for x in ind]
    out = []
    for i, f in enumerate(feats):
        macd_g = _golden(difs, deas, i)
        ma_g = _golden(ma5s, ma10s, i)
        kdj_g = _golden(ks, ds, i, threshold=25)
        reclaim = (i >= 1 and mas20[i] is not None and mas20[i - 1] is not None
                   and rows[i - 1]["close"] < mas20[i - 1] and rows[i]["close"] > mas20[i])
        above_ma5 = ma5s[i] is not None and rows[i]["close"] > ma5s[i]
        above_ma20 = mas20[i] is not None and rows[i]["close"] > mas20[i]
        above_ma20_2d = (above_ma20 and i >= 1 and mas20[i - 1] is not None
                         and rows[i - 1]["close"] > mas20[i - 1])
        ma20_up = (i >= 5 and mas20[i] is not None and mas20[i - 5] is not None
                   and mas20[i] > mas20[i - 5])
        r6_now = f["rsi6"]
        r6_prev3 = ind[i - 3]["rsi6"] if i >= 3 else None
        rsi_recover = (r6_now is not None and r6_prev3 is not None
                       and r6_prev3 < 30 and r6_now > 40)
        macd_persist = (i >= 2 and all(difs[t] is not None and deas[t] is not None
                                       and difs[t] > deas[t] for t in (i, i - 1, i - 2))
                        and any(_golden(difs, deas, t) for t in range(max(0, i - 2), i + 1)))
        s = {
            "macd_golden": macd_g,
            "ma5_golden_ma10": ma_g,
            "kdj_low_golden": kdj_g,
            "reclaim_ma20": reclaim,
            "B1_底部区+MACD金叉": f["bottom_zone"] and macd_g,
            "B2_底部区+MA5金叉MA10": f["bottom_zone"] and ma_g,
            "B3_底部区+KDJ低位金叉": f["bottom_zone"] and kdj_g,
            "B4_底部区+金叉且站上MA5": f["bottom_zone"] and (macd_g or ma_g) and above_ma5,
            "B5_底部区+RSI超卖+MACD金叉": f["bottom_zone"] and macd_g and f["rsi6"] is not None and f["rsi6"] < 30,
            "B6_底部区+站回MA20": f["bottom_zone"] and reclaim,
            "B7_底部区+站回MA20且MA20转上": f["bottom_zone"] and above_ma20 and ma20_up,
            "B8_底部区+MACD金叉且站回MA20": f["bottom_zone"] and macd_g and above_ma20,
            "B9_底部区+RSI超卖回升+MACD金叉": f["bottom_zone"] and macd_g and rsi_recover,
            "B10_底部区+连续2日站上MA20": f["bottom_zone"] and above_ma20_2d,
            "B11_底部区+MACD金叉持续3日": f["bottom_zone"] and macd_persist,
        }
        s["any_buy"] = any(s[k] for k in s if k.startswith("B"))
        out.append(s)
    return out


# --------------------------------------------------------------------------
# 评价
# --------------------------------------------------------------------------

def merge_consecutive(indices):
    if not indices:
        return []
    out, cur = [], [indices[0]]
    for x in indices[1:]:
        if x == cur[-1] + 1:
            cur.append(x)
        else:
            out.append(cur[0])
            cur = [x]
    out.append(cur[0])
    return out


def eval_top(feats, rows, episodes, rule_fn, start, end):
    idxs = [i for i, f in enumerate(feats)
            if start <= f["date"] <= end and rule_fn(f)]
    merged = merge_consecutive(idxs)
    eps = [e for e in episodes if start <= e["peak_date"] <= end]
    hits, misses = [], []
    for e in eps:
        cand = [a for a in idxs if e["peak_i"] - LOOKBACK <= a < e["peak_i"]]
        if cand:
            a = min(cand)
            # 有效逃顶看窗口内“最好的一次”预警：价格最接近（或高于）事后的高点。
            # 只看首次预警会把「下跌途中喊话、之后又涨回去」误记为逃顶失败。
            best = max(cand, key=lambda t: rows[t]["close"] / rows[e["peak_i"]]["close"])
            best_dd = round((rows[best]["close"] / rows[e["peak_i"]]["close"] - 1) * 100, 2)
            hits.append({
                "peak_date": e["peak_date"], "alert_date": rows[a]["date"],
                "lead_days": e["peak_i"] - a,
                "drawdown_at_alert": round((rows[a]["close"] / rows[e["peak_i"]]["close"] - 1) * 100, 2),
                "best_alert_date": rows[best]["date"],
                "best_lead_days": e["peak_i"] - best,
                "best_drawdown_at_alert": best_dd,
                "escape_alert": rows[best]["date"] if best_dd >= -3 else None,
                "escape_lead": e["peak_i"] - best if best_dd >= -3 else None,
                "final_drawdown": e["drawdown_pct"],
            })
        else:
            misses.append(e["peak_date"])
    true_alerts, false_alerts = [], []
    peak_by_i = {e["peak_i"]: e for e in eps}
    for a in merged:
        if any(a < p <= a + ALERT_HORIZON for p in peak_by_i):
            true_alerts.append(rows[a]["date"])
        else:
            false_alerts.append(rows[a]["date"])
    # 更严格的“有效逃顶”：窗口内存在一次预警，价格在高点价格的 97% 以上（可高于高点）。
    escapes = [h for h in hits if h["escape_alert"]]
    return {
        "sample": {"start": start, "end": end, "events": len(eps)},
        "hit": len(hits), "miss": len(misses),
        "recall": round(len(hits) / len(eps), 3) if eps else None,
        "escape_hit": len(escapes),
        "escape_rate": round(len(escapes) / len(eps), 3) if eps else None,
        "escape_dates": [h["escape_alert"] for h in escapes],
        "avg_escape_lead_days": round(statistics.mean(h["escape_lead"] for h in escapes), 1) if escapes else None,
        "avg_lead_days": round(statistics.mean(h["lead_days"] for h in hits), 1) if hits else None,
        "median_lead_days": round(statistics.median(h["lead_days"] for h in hits), 1) if hits else None,
        "avg_drawdown_at_alert": round(statistics.mean(h["drawdown_at_alert"] for h in hits), 2) if hits else None,
        "alert_events": len(merged), "true_alerts": len(true_alerts), "false_alerts": len(false_alerts),
        "precision": round(len(true_alerts) / len(merged), 3) if merged else None,
        "hits": hits, "misses": misses,
        "false_alert_dates": false_alerts[:12],
    }


def eval_bottom(buy, rows, key, start, end, horizons=(5, 10, 20, 40)):
    idxs = [i for i, s in enumerate(buy)
            if s[key] and start <= rows[i]["date"] <= end]
    res = {"signal": key, "count": len(idxs), "sample": f"{start}~{end}"}
    for h in horizons:
        vals = [(rows[i + h]["close"] / rows[i]["close"] - 1) * 100
                for i in idxs if i + h < len(rows)]
        if vals:
            res[f"r{h}"] = {
                "n": len(vals),
                "avg": round(statistics.mean(vals), 2),
                "median": round(statistics.median(vals), 2),
                "win_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1),
                "worst": round(min(vals), 2),
            }
    return res


def eval_bottom_vs_trough(buy, rows, episodes, key, start, end):
    idxs = [i for i, s in enumerate(buy) if s[key] and start <= rows[i]["date"] <= end]
    lags = []
    for e in episodes:
        if not (start <= e["peak_date"] <= end):
            continue
        cand = [i for i in idxs if e["trough_i"] - TROUGH_WINDOW <= i <= e["trough_i"] + TROUGH_WINDOW]
        if cand:
            nearest = min(cand, key=lambda i: abs(i - e["trough_i"]))
            lags.append({"trough": e["trough_date"], "signal": rows[nearest]["date"],
                         "lag": nearest - e["trough_i"]})
    return {"signal": key, "events": len([e for e in episodes if start <= e["peak_date"] <= end]),
            "matched": len(lags),
            "avg_lag": round(statistics.mean(x["lag"] for x in lags), 1) if lags else None,
            "detail": lags}


# 全局行索引映射，仅供 eval_bottom_vs_trough 使用，避免重复传参
_ROWS_MAP = {}


def rows_date(i):
    return _ROWS_MAP["date"][i]


def run():
    ensure_dirs()
    collect = {}
    resonance = {}
    for index in INDICES:
        code = index["code"]
        rows = storage.read_csv(INDICES_DIR / f"{code}.csv")
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        collect[code] = {"rows": rows, "ind": ind, "sig": sigs,
                         "feat": build_features(rows, ind, sigs)}
        _ROWS_MAP[code] = {"date": [r["date"] for r in rows]}
        for r, f in zip(rows, collect[code]["feat"]):
            resonance.setdefault(r["date"], {"below_n": 0, "slope_n": 0, "total": 0})
            resonance[r["date"]]["total"] += 1
            resonance[r["date"]]["below_n"] += int(f["below_ma20"])
            resonance[r["date"]]["slope_n"] += int(f["ma20_slope_down"])
    for d, v in resonance.items():
        v["below"] = v["total"] >= 4 and v["below_n"] / v["total"] >= 0.6
        v["slope"] = v["total"] >= 4 and v["slope_n"] / v["total"] >= 0.6

    # 重新生成带共振的特征
    for code, c in collect.items():
        c["feat"] = build_features(c["rows"], c["ind"], c["sig"], resonance)
        c["buy"] = bottom_signals(c["rows"], c["ind"], c["feat"])

    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "method": {
            "event": "滚动最高点回撤达阈值后60个交易日内最低点；阈值：上证-8%/沪深300、中证500 -10%/中证1000 -12%/创业板、科创50 -15%",
            "signal": "仅用截至当日数据；共振跨指数按当日可得指数计算；无未来函数",
            "in_sample": f"{IS_START} 起", "out_of_sample": f"{OOS_START}~{OOS_END}",
            "disclaimer": "历史统计，不声称预测能力，不构成投资建议",
        },
        "indices": {},
    }

    for index in INDICES:
        code, short = index["code"], index["short"]
        c = collect[code]
        _ROWS_MAP["current"] = _ROWS_MAP[code]
        episodes = identify_episodes(c["rows"], DEPTH[code])
        for e in episodes:
            f_peak = c["feat"][e["peak_i"]]
            e["pos60_at_peak"] = f_peak["pos60"]
            e["rsi6_at_peak"] = round(f_peak["rsi6"], 1) if f_peak["rsi6"] is not None else None
        top = {}
        for name, fn in TOP_RULES.items():
            top[name] = {
                "is": eval_top(c["feat"], c["rows"], episodes, fn, IS_START, "2030-12-31"),
                "oos": eval_top(c["feat"], c["rows"], episodes, fn, OOS_START, OOS_END),
            }
        buy_keys = [k for k in c["buy"][-1] if k.startswith("B")]
        bottoms = {}
        for k in buy_keys:
            bottoms[k] = {
                "is": eval_bottom(c["buy"], c["rows"], k, IS_START, "2030-12-31"),
                "oos": eval_bottom(c["buy"], c["rows"], k, OOS_START, OOS_END),
                "timing_is": eval_bottom_vs_trough(c["buy"], c["rows"], episodes, k, IS_START, "2030-12-31"),
            }
        baseline = {}
        for label, pred in (("全样本", lambda i: True),
                            ("仅底部区域", lambda i: c["feat"][i]["bottom_zone"])):
            idxs = [i for i in range(len(c["rows"]))
                    if IS_START <= c["rows"][i]["date"] and pred(i)]
            r10 = [(c["rows"][i + 10]["close"] / c["rows"][i]["close"] - 1) * 100
                   for i in idxs if i + 10 < len(c["rows"])]
            baseline[label] = {
                "days": len(idxs),
                "avg_r10": round(statistics.mean(r10), 2) if r10 else None,
                "win_r10": round(sum(1 for v in r10 if v > 0) / len(r10) * 100, 1) if r10 else None,
            }
        recent = c["feat"][-1]
        recent_buy = [k for k in buy_keys if any(c["buy"][t][k] for t in range(max(0, len(c["rows"]) - 5), len(c["rows"])))]
        report["indices"][code] = {
            "name": short, "threshold": DEPTH[code],
            "episodes": episodes, "top": top, "bottoms": bottoms, "baseline": baseline,
            "current": {
                "date": recent["date"], "close": round(recent["close"], 2),
                "pos60": recent["pos60"], "top_score": recent["top_score"],
                "below_ma20_days": recent["below_ma20_days"],
                "rsi6": round(recent["rsi6"], 1) if recent["rsi6"] is not None else None,
                "macd_hist": round(recent["macd_hist"], 2) if recent["macd_hist"] is not None else None,
                "buy_signals_last_5d": recent_buy,
            },
        }
        best = max(top.items(), key=lambda kv: (kv[1]["is"]["recall"] or 0, -(kv[1]["is"]["false_alerts"])))
        print(f"[{short}] 深跌事件 IS={top['T4_顶部评分≥45']['is']['sample']['events']} "
              f"最高召回规则={best[0]} 召回={best[1]['is']['recall']} "
              f"提前={best[1]['is']['avg_lead_days']} 误报={best[1]['is']['false_alerts']}")

    storage.write_json(report, META_DIR / "escape_top_bottom.json")
    write_html(report, WEB_DIR / "escape_top_bottom_report.html")
    print("逃顶/底部信号报告已生成")


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------

def _e(v):
    return html.escape(str(v if v is not None else "—"))


def _line(r, label, cls=""):
    return f"<tr><td>{_e(label)}</td><td>{_e(r.get('hit'))}</td><td>{_e(r.get('miss'))}</td>" \
           f"<td class='{cls}'>{_e(r.get('recall')) if r.get('recall') is None else f"{r['recall']*100:.0f}%"}</td>" \
           f"<td>{_e(r.get('escape_rate')) if r.get('escape_rate') is None else f"{r['escape_rate']*100:.0f}%"}</td>" \
           f"<td>{_e(r.get('avg_lead_days'))}</td><td>{_e(r.get('avg_drawdown_at_alert'))}%</td>" \
           f"<td>{_e(r.get('alert_events'))}</td><td>{_e(r.get('false_alerts'))}</td>" \
           f"<td>{_e(r.get('precision')) if r.get('precision') is None else f"{r['precision']*100:.0f}%"}</td></tr>"


def write_html(report, path):
    css = """
    body{margin:0;background:#f5f6f8;color:#1c2430;font-family:-apple-system,"Microsoft YaHei",sans-serif;font-size:14px;line-height:1.65}
    .wrap{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
    h1{font-size:22px;margin:0 0 6px}h2{font-size:17px;margin:34px 0 12px}h3{font-size:14px;margin:20px 0 8px}
    .sub,.muted{color:#667085}.card{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:18px 20px;margin-bottom:16px}
    table{width:100%;border-collapse:collapse;font-size:12.5px}th,td{padding:8px 9px;border-bottom:1px solid #e3e6ea;text-align:right;white-space:nowrap}
    th:first-child,td:first-child{text-align:left}th{background:#fafbfc;color:#667085;font-weight:500;font-size:12px}
    tr:last-child td{border-bottom:none}.scroll{overflow-x:auto}
    .warn{background:#fff7e6;border-left:4px solid #b26a00;color:#6b4600;padding:12px 16px;border-radius:6px;margin:16px 0}
    .info{background:#eef4ff;border-left:4px solid #2b5cad;color:#244273;padding:12px 16px;border-radius:6px;margin:16px 0}
    .ok{color:#1b6b2a;font-weight:600}.bad{color:#a51c1c;font-weight:600}
    .tag{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;background:#edf2f7;color:#475467;margin-right:4px}
    """
    p = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>逃顶组合与底部金叉信号验证</title><style>", css, "</style></head><body><div class='wrap'>",
        "<h1>逃顶组合信号与底部金叉买入信号验证</h1>",
        f"<div class='sub'>生成时间：{_e(report['generated_at'])} · 样本内 {_e(report['method']['in_sample'])} · "
        f"样本外 {_e(report['method']['out_of_sample'])}</div>",
        "<div class='warn'><b>先说清楚：</b>下面是历史统计，不是预测承诺。事件由事后数据定义，"
        "信号计算严格只用当日及之前数据；我在 2025–2026 上比较规则，再用 2014–2024 的固定参数结果交叉检验。"
        "任何规则都有误报和漏报，<b>不构成投资建议</b>。</div>",
    ]

    # 案例聚焦
    p.append("<h2>一、你关心的两段下跌，真实数据怎么说</h2>")
    focus = [("000688", "科创50"), ("399006", "创业板指")]
    p.append("<div class='card'><div class='scroll'><table><tr><th>指数</th><th>高点</th><th>高点收盘</th>"
             "<th>低点</th><th>低点收盘</th><th>最大回撤</th><th>历时(交易日)</th></tr>")
    for code, name in focus:
        eps = [e for e in report["indices"][code]["episodes"] if e["peak_date"] >= "2025-01-01"]
        for e in eps:
            p.append(f"<tr><td>{_e(name)}</td><td>{_e(e['peak_date'])}</td><td>{_e(e['peak_close'])}</td>"
                     f"<td>{_e(e['trough_date'])}</td><td>{_e(e['trough_close'])}</td>"
                     f"<td class='bad'>{_e(e['drawdown_pct'])}%</td><td>{_e(e['days_peak_to_trough'])}</td></tr>")
    p.append("</table></div><p class='muted'>口径：从滚动最高点回撤达到阈值（科技 -15%）后，"
             "取后续 60 个交易日内的最低点作为低点。你记忆中的「6月底开始」在数据里对应 "
             "2026-05-25/06-25 高点起跌；「9月到11月底」对应 2026-08 中旬高点→11月初低点，"
             "以及 11月中旬的二次探底。两段被分别标注，没有合并成一段。</p></div>")

    # 两类顶部
    p.append("<h2>二、两类完全不同的顶部：超买顶 vs 反弹失败顶</h2>")
    p.append("<div class='card'><p>同样是「大跌前的高点」，形成方式不同，适用的信号也不同：</p><ul>"
             "<li><b>超买顶</b>：价格创 60 日新高、RSI6 ≥ 75，常出现 MACD 顶背离。这是真正可以在高位附近减仓的场景。</li>"
             "<li><b>反弹失败顶</b>：价格只是前期下跌后的反弹高点，位置仍在 60 日区间中下部、RSI 不高。"
             "它不会触发超买信号，只能靠趋势破位（MA20 下行 + 连续跌破 MA20）提示，预警时价格通常已比这个反弹高点低几个点。</li>"
             "</ul></div>")
    p.append("<div class='card'><div class='scroll'><table><tr><th>案例</th><th>高点日期</th><th>高点时60日位置</th>"
             "<th>高点时RSI6</th><th>类型</th><th>最有效的提前信号</th></tr>")
    cases = [
        ("000688", "2026-05-25", "科创50 五月高点", "趋势破位（T4 顶部评分≥45）在 5 月中下旬已触发，但价格已低于高点"),
        ("000688", "2026-08-18", "科创50 八月反弹高点", "趋势破位（T4）在 8 月上旬触发；高点位置仅 34/100，不是超买顶"),
        ("399006", "2026-06-25", "创业板 六月高点", "T9/T10/T11 于 2026-06-22 同步触发，距高点 3 个交易日、价格仅差 0.29%"),
    ]
    for code, d, label, note in cases:
        e = next((x for x in report["indices"][code]["episodes"] if x["peak_date"] == d), None)
        if not e:
            continue
        typ = "超买顶" if e["pos60_at_peak"] >= 95 and (e["rsi6_at_peak"] or 0) >= 75 else "反弹失败顶"
        p.append(f"<tr><td>{_e(label)}</td><td>{_e(d)}</td><td>{_e(e['pos60_at_peak'])}/100</td>"
                 f"<td>{_e(e['rsi6_at_peak'])}</td><td>{_e(typ)}</td><td>{_e(note)}</td></tr>")
    p.append("</table></div></div>")

    # 逃顶规则
    p.append("<h2>三、哪些组合能更早提示顶部风险</h2>")
    for code, name in focus:
        info = report["indices"][code]
        p.append(f"<h3>{_e(name)}（深跌阈值 {_e(info['threshold'])}%）</h3>")
        p.append("<div class='card'><div class='scroll'><table>"
                 "<tr><th>规则</th><th>命中/事件</th><th>漏报</th><th>召回</th><th>有效逃顶率</th>"
                 "<th>平均提前(交易日)</th><th>预警时相对高点</th><th>预警次数</th><th>误报</th><th>精确率</th></tr>")
        for rname, r in info["top"].items():
            p.append(_line(r["is"], rname, "ok" if (r["is"]["recall"] or 0) >= 0.7 else ""))
        p.append("</table></div>")
        best = max(info["top"].items(), key=lambda kv: ((kv[1]["is"]["recall"] or 0), -kv[1]["is"]["false_alerts"]))
        if best[1]["is"]["hits"]:
            hits = best[1]["is"]["hits"]
            h = next((x for x in hits if x["escape_alert"]), hits[0])
            ad = h["escape_alert"] or h["alert_date"]
            ld = h["escape_lead"] if h["escape_alert"] else h["lead_days"]
            dd = h["best_drawdown_at_alert"] if h["escape_alert"] else h["drawdown_at_alert"]
            p.append(f"<p class='muted'>样本内命中示例：<b>{_e(ad)}</b> 触发「{_e(best[0])}」，"
                     f"{_e(h['peak_date'])} 出现高点，提前 {_e(ld)} 个交易日；"
                     f"该次预警价格距高点 {_e(dd)}%，随后最大回撤 {_e(h['final_drawdown'])}%。</p>")
        if best[1]["is"]["misses"]:
            p.append(f"<p class='muted'>样本内漏报高点：{_e('、'.join(best[1]['is']['misses'][:6]))}</p>")
        p.append("</div>")

    p.append("<div class='info'><b>样本外检验（2014–2024）：</b>同一套规则、同一套阈值，不重新调参。"
             "如果某条规则在样本内很漂亮、样本外召回掉到很低或误报暴涨，就说明它只是拟合了这两年，不宜依赖。</div>")
    p.append("<div class='card'><div class='scroll'><table><tr><th>指数</th><th>规则</th>"
             "<th>样本内召回</th><th>样本内有效逃顶</th><th>样本内误报</th>"
             "<th>样本外召回</th><th>样本外有效逃顶</th><th>样本外误报</th></tr>")
    for code, name in (("000001", "上证指数"), ("000688", "科创50")):
        info = report["indices"][code]
        for rname, r in info["top"].items():
            a, b = r["is"], r["oos"]
            fmt = lambda v: "—" if v is None else f"{v*100:.0f}%"
            p.append(f"<tr><td>{_e(name)}</td><td>{_e(rname)}</td>"
                     f"<td>{fmt(a['recall'])}</td><td>{fmt(a['escape_rate'])}</td>"
                     f"<td>{_e(a['false_alerts'])}</td>"
                     f"<td>{fmt(b['recall'])}</td><td>{fmt(b['escape_rate'])}</td>"
                     f"<td>{_e(b['false_alerts'])}</td></tr>")
    p.append("</table></div></div>")

    # 底部信号
    p.append("<h2>四、底部区域、金叉与买入信号</h2>")
    p.append("<div class='warn'>「金叉」只说明短期动能由弱转强，<b>不等于已经见底</b>。"
             "下跌途中也会反复金叉。下面统计的是金叉出现后 5/10/20 日的实际表现，"
             "以及与事后最低点的时间差；负的「相对低点天数」表示信号出现在低点之前（可能接到下跌的刀）。</div>")
    for code, name in focus:
        info = report["indices"][code]
        p.append(f"<h3>{_e(name)}</h3><div class='card'><div class='scroll'><table>"
                 "<tr><th>信号</th><th>样本内次数</th><th>后10日均值</th><th>后10日胜率</th><th>后20日均值</th>"
                 "<th>后20日胜率</th><th>最差20日</th><th>样本外次数</th><th>样本外后10日均值</th>"
                 "<th>样本外后10日胜率</th><th>相对低点平均天数</th></tr>")
        for k, r in info["bottoms"].items():
            a, o = r["is"], r["oos"]
            r10, r20 = a.get("r10"), a.get("r20")
            o10 = o.get("r10")
            p.append(f"<tr><td>{_e(k)}</td><td>{_e(a['count'])}</td>"
                     f"<td>{_e(r10['avg'] if r10 else None)}%</td>"
                     f"<td>{_e(r10['win_pct'] if r10 else None)}%</td>"
                     f"<td>{_e(r20['avg'] if r20 else None)}%</td>"
                     f"<td>{_e(r20['win_pct'] if r20 else None)}%</td>"
                     f"<td>{_e(r20['worst'] if r20 else None)}%</td>"
                     f"<td>{_e(o['count'])}</td>"
                     f"<td>{_e(o10['avg'] if o10 else None)}%</td>"
                     f"<td>{_e(o10['win_pct'] if o10 else None)}%</td>"
                     f"<td>{_e(r['timing_is']['avg_lag'])}</td></tr>")
        for label, b in info["baseline"].items():
            p.append(f"<tr><td><b>基准：{_e(label)}</b></td><td>{_e(b['days'])}</td>"
                     f"<td>{_e(b['avg_r10'])}%</td><td>{_e(b['win_r10'])}%</td>"
                     f"<td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td></tr>")
        p.append("</table></div></div>")

    # 当前快照
    p.append("<h2>五、截至最新交易日的状态（不是买卖建议）</h2>")
    p.append("<div class='card'><div class='scroll'><table><tr><th>指数</th><th>日期</th><th>收盘</th>"
             "<th>60日区间位置(0=最低,100=最高)</th><th>顶部评分</th><th>连续跌破MA20天数</th>"
             "<th>RSI6</th><th>MACD柱</th><th>近5日底部/买入信号</th></tr>")
    for code, index in [(i["code"], i) for i in INDICES]:
        c = report["indices"][code]["current"]
        p.append(f"<tr><td>{_e(index['short'])}</td><td>{_e(c['date'])}</td><td>{_e(c['close'])}</td>"
                 f"<td>{_e(c['pos60'])}</td><td>{_e(c['top_score'])}</td>"
                 f"<td>{_e(c['below_ma20_days'])}</td><td>{_e(c['rsi6'])}</td>"
                 f"<td>{_e(c['macd_hist'])}</td><td>{_e('、'.join(c['buy_signals_last_5d']) or '无')}</td></tr>")
    p.append("</table></div></div>")

    p.append("""
    <div class='card'><h3>怎么用，以及不能怎么用</h3>
      <ul>
        <li><b>逃顶不是卖在最高点。</b>「召回」只要求高点前 20 个交易日出现过预警；「有效逃顶」进一步要求预警日价格在高点价格的 97% 以上。</li>
        <li>预警日相对高点一栏如为负数，说明预警出现在下跌途中、之后还反弹创了新高；这种预警不能算成功逃顶，反而可能造成「过早卖出后看着它涨回去」。</li>
        <li>样本内（2025–2026）的事件数很少：科创50 5 次、创业板 3 次。置信度有限，不宜据此给出精确概率。</li>
        <li><b>金叉本身不是买点。</b>2025–2026 样本中，底部区内的 MACD 金叉后 10 日平均仍下跌；
            相对稳健一点的是「站回 MA20 且 MA20 转上」这类确认信号，但样本也很少，不能当成保证。</li>
        <li>最新交易日科技指数出现罕见单日大涨并触发底部信号；单日反弹不能确认底部，必须看随后几个交易日能否站稳。</li>
        <li>突发外部冲击导致的高点，技术指标事前没有任何征兆；这类事件在表中会体现为漏报。</li>
        <li>成交额数据在当前数据源中缺失，量价类确认条件尚未纳入；完整模型需等成交额补齐后重做验证。</li>
      </ul>
    </div>
    <p class='muted'>免责声明：以上为基于公开历史数据的量化统计，仅供参考，不构成投资建议。
    市场有风险，投资需谨慎。任何买卖决策应结合自身风险承受能力独立判断，过往表现不预示未来收益。</p>
    </div></body></html>
    """)
    path.write_text("".join(p), encoding="utf-8")


if __name__ == "__main__":
    run()
