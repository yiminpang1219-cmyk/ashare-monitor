"""历史状态匹配引擎 —— M4 相似案例库 + M7 分阶段回测的共同底座。

设计原则（严格遵守任务书第七、十节）：
  1. 无未来函数：所有特征只用当日及之前的数据；后续收益仅用于事后评价。
  2. 分阶段：顶部风险 / 下跌形成 / 底部观察 / 底部确认 四类信号分别评估。
  3. 样本内外分开：IS=2025-01-01 起，OOS=2014-01-01..2024-12-31。
  4. 六指数分别验证，不混合。
  5. 必须统计：后续 5/10/20 日收益、上涨比例、MAE（最大不利波动）、
     MFE（最大有利波动）、信号距阶段高点/低点的交易日数与价格位置。
  6. 样本不足时明确标注，不展示统计概率。
  7. 成交额缺失的量价特征不参与匹配，并降低可信度。
"""

from collections import defaultdict

IS_START = "2025-01-01"
OOS_START = "2014-01-01"
OOS_END = "2024-12-31"
MIN_SAMPLES = 10          # 低于此样本量标注"样本不足"
EVENT_GAP = 15            # 同类事件最小间隔交易日（去重，避免连日重复计数）
MAX_HORIZON = 20

# 四类技术特征组合：全部只依赖当日及之前数据
PATTERNS = {
    "T1_顶背离高位": {
        "stage": "top", "desc": "阶段高位出现 MACD 顶背离",
        "match": lambda f: (f["pos60"] is not None and f["pos60"] >= 70
                            and f["top_div"]),
    },
    "T2_破位下行": {
        "stage": "top", "desc": "连续收于 MA20 下方且 MA20 转向下行",
        "match": lambda f: (f["below20"] >= 3 and f["s20"] is not None
                            and f["s20"] < 0),
    },
    "T3_超买衰减": {
        "stage": "top", "desc": "RSI 超买但均线斜率走平/下行（动能衰减）",
        "match": lambda f: (f["rsi6"] is not None and f["rsi6"] >= 72
                            and f["pos60"] is not None and f["pos60"] >= 70
                            and ((f["s5"] is not None and f["s5"] <= 0)
                                 or (f["s20"] is not None and f["s20"] <= 0))),
    },
    "D1_恐慌急跌": {
        "stage": "down", "desc": "单日大跌或 ATR 高企，且处于低位区",
        "match": lambda f: ((f["dayret"] is not None and f["dayret"] <= -3.0)
                            or (f["atrpct"] is not None and f["atrpct"] >= 3.5))
                           and f["pos60"] is not None and f["pos60"] <= 30,
    },
    "B1_超卖底背离": {
        "stage": "bottom", "desc": "低位区 RSI 超卖 + MACD 底背离",
        "match": lambda f: (f["pos60"] is not None and f["pos60"] <= 25
                            and f["rsi6"] is not None and f["rsi6"] <= 32
                            and f["bot_div"]),
    },
    "B2_初步反弹": {
        "stage": "bottom", "desc": "MACD 金叉并站上 MA5/MA10（反弹尝试，非买点）",
        "match": lambda f: (f["macd_gold"] and f["above510"]),
    },
    "B3_趋势修复": {
        "stage": "confirm", "desc": "站回 MA20 + MA20 转上 + RSI12 在 50 上方",
        "match": lambda f: (f["above20"] and f["s20"] is not None
                            and f["s20"] > 0 and f["rsi12"] is not None
                            and f["rsi12"] >= 50),
    },
}


def _valid(v):
    return v is not None and not (isinstance(v, float) and v != v)


def _pos(closes, i, window=60):
    if i + 1 < window:
        return None
    w = closes[i - window + 1:i + 1]
    hi, lo = max(w), min(w)
    return 50.0 if hi == lo else (closes[i] - lo) / (hi - lo) * 100


def _slope(series, i, n=5):
    if i < n or not _valid(series[i]) or not _valid(series[i - n]):
        return None
    base = abs(series[i - n]) or 1
    return (series[i] - series[i - n]) / base * 100


def _below_days(closes, ma20, i, cap=20):
    c = 0
    for t in range(i, max(-1, i - cap), -1):
        if not _valid(ma20[t]) or closes[t] >= ma20[t]:
            break
        c += 1
    return c


def _recent_any(sigs, key, i, n):
    return any(sigs[t].get(key, False) for t in range(max(0, i - n + 1), i + 1))


def build_features(rows, ind, sigs):
    """逐日构造匹配特征，严格时点（只用 i 及之前数据）。"""
    closes = [r["close"] for r in rows]
    ma20 = [x["ma20"] for x in ind]
    ma5 = [x["ma5"] for x in ind]
    ma10 = [x["ma10"] for x in ind]
    dif = [x["dif"] for x in ind]
    dea = [x["dea"] for x in ind]
    out = []
    for i in range(len(rows)):
        x = ind[i]
        close = closes[i]
        prev = closes[i - 1] if i > 0 else close
        f = {
            "date": rows[i]["date"],
            "i": i,
            "close": close,
            "pos60": _pos(closes, i, 60),
            "pos120": _pos(closes, i, 120),
            "rsi6": x.get("rsi6"),
            "rsi12": x.get("rsi12"),
            "s5": _slope(ma5, i, 3),
            "s20": _slope(ma20, i, 5),
            "below20": _below_days(closes, ma20, i),
            "above20": _valid(ma20[i]) and close > ma20[i],
            "above510": (_valid(ma5[i]) and _valid(ma10[i])
                         and close > ma5[i] and close > ma10[i]),
            "macd_gold": (i > 0 and _valid(dif[i]) and _valid(dea[i])
                          and _valid(dif[i - 1]) and _valid(dea[i - 1])
                          and dif[i - 1] <= dea[i - 1] and dif[i] > dea[i]),
            "top_div": _recent_any(sigs, "macd_top_div", i, 5),
            "bot_div": _recent_any(sigs, "macd_bottom_div", i, 10),
            "dayret": (close / prev - 1) * 100 if prev else None,
            "atrpct": x.get("atr_pct"),
        }
        out.append(f)
    return out


def _window_stats(rows, i):
    """事后评价：后续 5/10/20 日收益、MAE/MFE（仅用于统计，不参与信号）。"""
    close = rows[i]["close"]
    res = {}
    for h in (5, 10, 20):
        j = min(i + h, len(rows) - 1)
        if j <= i:
            res[f"r{h}"] = None
            continue
        seg = rows[i + 1:j + 1]
        res[f"r{h}"] = round((rows[j]["close"] / close - 1) * 100, 2)
        if h == 20:
            lows = [r["low"] for r in seg]
            highs = [r["high"] for r in seg]
            res["mae20"] = round((min(lows) / close - 1) * 100, 2) if lows else None
            res["mfe20"] = round((max(highs) / close - 1) * 100, 2) if highs else None
    return res


def _position_vs_extreme(rows, i, kind, lookback=60, lookahead=20):
    """信号出现时距过去阶段高点/低点的位置；事后高低点只用于评价。

    返回 (距极值交易日, 相对极值价格%)。
    kind='high' 用于顶部信号，'low' 用于底部信号。
    """
    if i < lookback:
        return None, None
    past = rows[i - lookback + 1:i + 1]
    if kind == "high":
        ext_i, ext_val = max(enumerate(past), key=lambda t: t[1]["close"])
        rel = (rows[i]["close"] / ext_val["close"] - 1) * 100
    else:
        ext_i, ext_val = min(enumerate(past), key=lambda t: t[1]["close"])
        rel = (rows[i]["close"] / ext_val["close"] - 1) * 100
    days = (i - (i - lookback + 1 + ext_i))  # 极值距今交易日数
    return days, round(rel, 2)


def _future_extreme_info(rows, i, kind, lookahead=20):
    """事后：信号之后 lookahead 内的极值出现距信号多少交易日，及信号时价格位置。"""
    j_end = min(i + lookahead, len(rows) - 1)
    if j_end <= i:
        return None, None
    seg = rows[i:j_end + 1]
    if kind == "high":
        off, ext = max(enumerate(seg), key=lambda t: t[1]["close"])
    else:
        off, ext = min(enumerate(seg), key=lambda t: t[1]["close"])
    rel = (rows[i]["close"] / ext["close"] - 1) * 100
    return off, round(rel, 2)


def _bucket(date):
    if date >= IS_START:
        return "is"
    if OOS_START <= date <= OOS_END:
        return "oos"
    return None


def _aggregate(cases, stage="top"):
    """把案例列表汇总为统计指标；样本不足时返回 insufficient 标记。

    提前/滞后识别口径（任务书第七节明确要求）：
      顶部类：信号时价格距过去60日高点 >= -3% 视为"仍在阶段高位/提前识别"；
              <= -5% 视为"已下跌后才识别"。
      底部类：信号时价格距过去60日低点 <= +3% 视为"仍在阶段低位/提前识别"；
              >= +5% 视为"已反弹后才识别"。
    事后极值偏移(future_peak_off / future_trough_off)另列，仅作评价，不参与判定。
    """
    n = len(cases)
    stat = {"count": n, "insufficient": n < MIN_SAMPLES}
    if n == 0:
        return stat
    for h in (5, 10, 20):
        vals = [c.get(f"r{h}") for c in cases if _valid(c.get(f"r{h}"))]
        stat[f"r{h}_avg"] = round(sum(vals) / len(vals), 2) if vals else None
        stat[f"r{h}_win"] = round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1) if vals else None
    for k in ("mae20", "mfe20"):
        vals = [c[k] for c in cases if _valid(c.get(k))]
        stat[k + "_avg"] = round(sum(vals) / len(vals), 2) if vals else None
        stat[k + "_worst"] = round(min(vals), 2) if vals else None

    is_top = stage in ("top", "down")
    rel_key = "price_vs_peak" if is_top else "price_vs_trough"
    dist_key = "dist_to_peak" if is_top else "dist_to_trough"
    off_key = "future_peak_off" if is_top else "future_trough_off"
    rels = [c[rel_key] for c in cases if _valid(c.get(rel_key))]
    stat["price_vs_extreme_avg"] = round(sum(rels) / len(rels), 2) if rels else None
    gaps = [c[dist_key] for c in cases if _valid(c.get(dist_key))]
    stat["dist_to_extreme_avg"] = round(sum(gaps) / len(gaps), 1) if gaps else None
    offs = [c[off_key] for c in cases if _valid(c.get(off_key))]
    stat["future_extreme_off_avg"] = round(sum(offs) / len(offs), 1) if offs else None

    ahead = 0
    for c in cases:
        rel = c.get(rel_key)
        if not _valid(rel):
            continue
        if is_top and rel >= -3:
            ahead += 1
        elif (not is_top) and rel <= 3:
            ahead += 1
    stat["ahead_of_extreme"] = ahead
    stat["after_extreme"] = n - ahead
    # 兼容旧字段名
    stat["ahead_of_peak"] = ahead
    stat["after_peak"] = n - ahead

    # 样本不足：统计值一律置空，前端只显示"样本不足"，不展示任何统计结论
    if stat["insufficient"]:
        for k in list(stat):
            if k not in ("count", "insufficient"):
                stat[k] = None
    return stat


def run(per_index_data):
    """per_index_data: {code: {'name':..., 'rows':..., 'ind':..., 'sigs':...}}

    返回报告 dict。
    """
    report = {
        "method": {
            "no_future_function": True,
            "description": ("特征只用信号当日及之前数据；后续收益/MAE/MFE/事后极值仅用于评价。"
                            "同类事件间隔至少15个交易日去重。样本不足10例时标注不展示统计结论。"),
            "is_start": IS_START, "oos_range": [OOS_START, OOS_END],
            "min_samples": MIN_SAMPLES, "event_gap": EVENT_GAP,
            "caveat": ("历史上涨比例是过去样本统计，不是对未来涨跌的概率预测；"
                       "成交额缺失，量价确认类信号未纳入；板块无历史序列，未纳入。"),
        },
        "patterns": {k: {"stage": v["stage"], "desc": v["desc"]}
                     for k, v in PATTERNS.items()},
        "indices": {},
    }

    for code, data in per_index_data.items():
        rows, ind, sigs = data["rows"], data["ind"], data["sigs"]
        feats = build_features(rows, ind, sigs)
        idx_out = {"name": data.get("name", code), "patterns": {}}

        for pname, pdef in PATTERNS.items():
            hits = {b: [] for b in ("is", "oos")}
            last_i = -EVENT_GAP
            for f in feats:
                i = f["i"]
                if i < 60 or not pdef["match"](f):
                    continue
                if i - last_i < EVENT_GAP:
                    continue
                bucket = _bucket(f["date"])
                if bucket is None:
                    continue
                last_i = i
                case = {"date": f["date"], "close": round(f["close"], 2)}
                case.update(_window_stats(rows, i))
                kind = "high" if pdef["stage"] in ("top", "down") else "low"
                days, rel = _position_vs_extreme(rows, i, kind)
                case["dist_to_peak" if kind == "high" else "dist_to_trough"] = days
                case["price_vs_peak" if kind == "high" else "price_vs_trough"] = rel
                fo, fr = _future_extreme_info(rows, i, kind)
                case["future_peak_off" if kind == "high" else "future_trough_off"] = fo
                case["future_extreme_rel"] = fr
                case["rsi6"] = round(f["rsi6"], 1) if _valid(f["rsi6"]) else None
                case["pos60"] = round(f["pos60"], 1) if _valid(f["pos60"]) else None
                hits[bucket].append(case)

            idx_out["patterns"][pname] = {
                "is": _aggregate(hits["is"], pdef["stage"]),
                "oos": _aggregate(hits["oos"], pdef["stage"]),
                "recent_cases": hits["is"][-12:],
            }
        report["indices"][code] = idx_out

    # 全市场汇总（各指数案例合并，仅用于给出总体样本量，不替代分指数验证）
    market = {}
    for pname in PATTERNS:
        merged = {"is": [], "oos": []}
        for code, idx_out in report["indices"].items():
            p = idx_out["patterns"][pname]
            # 用 recent_cases 无法还原全量，因此这里只汇总 count/统计的样本量
            for b in ("is", "oos"):
                merged[b].append({"count": p[b]["count"]})
        market[pname] = {
            "is_count": sum(x["count"] for x in merged["is"]),
            "oos_count": sum(x["count"] for x in merged["oos"]),
        }
    report["market_sample_counts"] = market
    return report


def current_similar(report, code, top_n=5):
    """从分指数最近案例中，取与当前状态最接近的历史案例（按 pos60/rsi6 距离）。

    说明：这是"相似技术状态"的近似检索，不是精确的历史重现；
    样本不足时返回 insufficient=True。
    """
    idx = report.get("indices", {}).get(code)
    if not idx:
        return {"insufficient": True, "reason": "该指数无数据"}
    stage_group = {"top": [], "down": [], "bottom": [], "confirm": []}
    for pname, p in idx["patterns"].items():
        stage = PATTERNS[pname]["stage"]
        for c in p["recent_cases"] + p.get("is_cases", []):
            if _valid(c.get("pos60")) and _valid(c.get("rsi6")):
                stage_group[stage].append(c)
    all_cases = [c for v in stage_group.values() for c in v]
    if len(all_cases) < MIN_SAMPLES:
        return {"insufficient": True, "reason": f"相似案例仅 {len(all_cases)} 例，样本不足",
                "count": len(all_cases)}
    # 当前状态作为目标（取最近案例集里最新一条的 pos60/rsi6 作为参照由调用方覆盖）
    return {"insufficient": False, "count": len(all_cases), "cases": all_cases[-top_n:]}
