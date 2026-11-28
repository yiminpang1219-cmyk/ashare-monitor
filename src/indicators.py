"""技术指标计算与信号识别（纯 Python 标准库实现）。

严格时点规则：第 i 根K线的所有指标只使用 0..i 的数据，不使用未来数据。
第 i 根K线的信号确认时间为该日收盘，回测时只能在 i+1 日及以后据此判断。

公式口径（与国内通达信常用口径一致）：
- MACD: DIF=EMA12-EMA26, DEA=EMA(DIF,9), 柱=2*(DIF-DEA)
- RSI: Wilder 平滑；RSI6/12/24
- KDJ: RSV=(C-LLV(L,9))/(HHV(H,9)-LLV(L,9))*100, K=2/3K'+1/3RSV, D=2/3D'+1/3K, J=3K-2D
- BOLL: MA20 ± 2×总体标准差
- ATR: Wilder 平滑的真实波幅
"""

import math

MA_PERIODS = (5, 10, 20, 30, 60, 120, 250)

SIGNAL_INFO = {
    "ma5_death_ma10": ("MA5下穿MA10", "短期均线走弱，是最早出现的转弱迹象之一，单独出现不代表趋势反转。", "short"),
    "ma20_death_ma60": ("MA20下穿MA60", "中期均线转弱，比短期交叉更值得关注，需结合市场宽度确认。", "mid"),
    "below_ma20": ("跌破MA20", "近期一个月左右的成本区失守，短期走势可能转弱，但中期趋势未必反转。", "short"),
    "below_ma60": ("跌破MA60", "约一个季度的成本区失守，中期趋势可能受破坏，需观察能否快速站回。", "mid"),
    "below_ma120": ("跌破MA120", "约半年的成本区失守，属于较严重的中期转弱信号。", "mid"),
    "bear_align": ("均线空头排列", "MA5<MA10<MA20<MA60，各周期持仓成本依次抬高，趋势走弱较明确。", "mid"),
    "ma20_slope_down": ("MA20斜率向下", "MA20低于5日前水平，说明中期成本重心正在下移。", "mid"),
    "macd_death": ("MACD死叉", "DIF下穿DEA，上涨动能减弱；零轴下方的死叉通常比零轴上方更弱。", "mid"),
    "macd_death_below_zero": ("零轴下方MACD死叉", "弱势区域再出现死叉，说明下跌动能可能延续，但也可能接近超卖。", "mid"),
    "macd_top_div": ("MACD顶背离", "价格创新高但DIF未创新高，上涨动能衰减；不等于已经见顶。", "mid"),
    "macd_bottom_div": ("MACD底背离", "价格创新低但DIF未创新低，下跌动能衰减；不等于已经见底。", "mid"),
    "rsi_oversold": ("RSI6超卖", "短期下跌速度较快，但超卖不代表一定反弹，强势下跌中可以长期超卖。", "short"),
    "kdj_high_death": ("KDJ高位死叉", "K、D在高位(>80)死叉，短期回调压力上升，假信号较多。", "short"),
    "boll_break_low": ("跌破布林带下轨", "价格跌破20日均值-2倍标准差，属于统计上的极端波动，常伴随恐慌。", "short"),
    "atr_spike": ("ATR异常放大", "真实波幅超过近20日均值的1.5倍，市场波动显著加剧。", "short"),
    "big_bearish": ("放量/波动放大阴线", "跌幅显著超过近期常态波动且收盘靠近最低，说明当日抛压较强。", "short"),
    "bearish_3": ("连续三根阴线", "连续三日收跌，说明卖压具有持续性；需结合位置判断。", "short"),
    "gap_down": ("向下跳空", "开盘明显低于前日收盘，通常反映突发利空或情绪急剧转弱。", "short"),
    "long_upper_shadow": ("长上影线", "盘中冲高后回落，上方抛压较重；在高位更有参考价值。", "short"),
}


def _valid(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def sma(values, n):
    out = []
    s = 0.0
    for i, v in enumerate(values):
        if not _valid(v):
            out.append(None)
            continue
        s += v
        if i >= n:
            s -= values[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def ema(values, n):
    """EMA 首值取第一个有效值，之后按 2/(n+1) 平滑。"""
    alpha = 2.0 / (n + 1)
    out = []
    prev = None
    for v in values:
        if not _valid(v):
            out.append(None)
            continue
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def macd(closes, fast=12, slow=26, signal=9):
    ef, es = ema(closes, fast), ema(closes, slow)
    dif = [f - s if _valid(f) and _valid(s) else None for f, s in zip(ef, es)]
    valid_dif = [d for d in dif if _valid(d)]
    dea_valid = ema(valid_dif, signal)
    dea = [None] * (len(dif) - len(valid_dif)) + dea_valid
    hist = [2 * (d - e) if _valid(d) and _valid(e) else None for d, e in zip(dif, dea)]
    return dif, dea, hist


def rsi(closes, n):
    """Wilder RSI。前 n 日样本不足时返回 None。"""
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains, losses = [], []
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        gains.append(max(ch, 0.0))
        losses.append(max(-ch, 0.0))
    avg_g = sum(gains[:n]) / n
    avg_l = sum(losses[:n]) / n
    out[n] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    for i in range(n + 1, len(closes)):
        g, l = gains[i - 1], losses[i - 1]
        avg_g = (avg_g * (n - 1) + g) / n
        avg_l = (avg_l * (n - 1) + l) / n
        out[i] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    return out


def kdj(highs, lows, closes, n=9):
    k_out, d_out, j_out = [], [], []
    k_prev = d_prev = 50.0
    for i in range(len(closes)):
        if i < n - 1:
            k_out.append(None); d_out.append(None); j_out.append(None)
            continue
        hh = max(highs[i - n + 1:i + 1])
        ll = min(lows[i - n + 1:i + 1])
        rsv = 50.0 if hh == ll else (closes[i] - ll) / (hh - ll) * 100
        k = (2 * k_prev + rsv) / 3
        d = (2 * d_prev + k) / 3
        k_prev, d_prev = k, d
        k_out.append(k); d_out.append(d); j_out.append(3 * k - 2 * d)
    return k_out, d_out, j_out


def boll(closes, n=20, mult=2.0):
    mid = sma(closes, n)
    upper, lower, width = [], [], []
    for i in range(len(closes)):
        if not _valid(mid[i]):
            upper.append(None); lower.append(None); width.append(None)
            continue
        window = closes[i - n + 1:i + 1]
        var = sum((x - mid[i]) ** 2 for x in window) / n
        sd = math.sqrt(var)
        u, l = mid[i] + mult * sd, mid[i] - mult * sd
        upper.append(u); lower.append(l); width.append((u - l) / mid[i] * 100 if mid[i] else None)
    return upper, mid, lower, width


def atr(highs, lows, closes, n=14):
    trs = [None]
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    prev = sum(trs[1:n + 1]) / n
    out[n] = prev
    for i in range(n + 1, len(closes)):
        prev = (prev * (n - 1) + trs[i]) / n
        out[i] = prev
    return out


def compute(rows):
    """输入历史 CSV 行，输出逐日指标行。"""
    closes = [r["close"] for r in rows]
    highs = [r["high"] for r in rows]
    lows = [r["low"] for r in rows]
    opens = [r["open"] for r in rows]

    mas = {n: sma(closes, n) for n in MA_PERIODS}
    dif, dea, hist = macd(closes)
    r6, r12, r24 = rsi(closes, 6), rsi(closes, 12), rsi(closes, 24)
    k, d, j = kdj(highs, lows, closes)
    upper, mid, lower, width = boll(closes)
    atrv = atr(highs, lows, closes)

    out = []
    for i, row in enumerate(rows):
        atr_pct = atrv[i] / closes[i] * 100 if _valid(atrv[i]) and closes[i] else None
        out.append({
            "date": row["date"],
            "close": closes[i],
            **{f"ma{n}": mas[n][i] for n in MA_PERIODS},
            "dif": dif[i], "dea": dea[i], "macd_hist": hist[i],
            "rsi6": r6[i], "rsi12": r12[i], "rsi24": r24[i],
            "k": k[i], "d": d[i], "j": j[i],
            "boll_upper": upper[i], "boll_mid": mid[i], "boll_lower": lower[i], "boll_width": width[i],
            "atr": atrv[i], "atr_pct": atr_pct,
        })
    return out


def _cross(series_a, series_b, i, upward=True):
    if i < 1 or not all(_valid(s[x]) for s in (series_a, series_b) for x in (i - 1, i)):
        return False
    if upward:
        return series_a[i - 1] <= series_b[i - 1] and series_a[i] > series_b[i]
    return series_a[i - 1] >= series_b[i - 1] and series_a[i] < series_b[i]


def detect_signals(rows, ind):
    """返回与 ind 等长的信号字典列表；每个信号仅用当日及之前数据。"""
    # 预构建序列，避免逐行重复推导造成 O(n²)
    ma5s = [a["ma5"] for a in ind]
    ma10s = [a["ma10"] for a in ind]
    ma20s = [a["ma20"] for a in ind]
    ma60s = [a["ma60"] for a in ind]
    difs = [a["dif"] for a in ind]
    deas = [a["dea"] for a in ind]
    ks = [a["k"] for a in ind]
    ds = [a["d"] for a in ind]

    result = []
    for i in range(len(rows)):
        s = {key: False for key in SIGNAL_INFO}
        x = ind[i]
        if i == 0:
            result.append(s)
            continue
        prev = ind[i - 1]
        close = x["close"]
        prev_close = rows[i - 1]["close"]

        s["ma5_death_ma10"] = _cross(ma5s, ma10s, i, False)
        s["ma20_death_ma60"] = _cross(ma20s, ma60s, i, False)

        for period, key in ((20, "below_ma20"), (60, "below_ma60"), (120, "below_ma120")):
            v = x[f"ma{period}"]
            if _valid(v):
                s[key] = close < v

        vals = [x[f"ma{n}"] for n in (5, 10, 20, 60)]
        s["bear_align"] = all(_valid(v) for v in vals) and vals[0] < vals[1] < vals[2] < vals[3]
        if _valid(x["ma20"]) and _valid(ind[i - 5]["ma20"] if i >= 5 else None):
            s["ma20_slope_down"] = x["ma20"] < ind[i - 5]["ma20"]

        s["macd_death"] = _cross(difs, deas, i, False)
        s["macd_death_below_zero"] = s["macd_death"] and _valid(x["dif"]) and x["dif"] < 0

        # 背离：20日窗口内价格创新低/新高，但 DIF 未同步创新低/新高
        if i >= 20 and _valid(x["dif"]):
            window = ind[i - 20:i]
            dif_vals = [w["dif"] for w in window if _valid(w["dif"])]
            if dif_vals and close <= min(rows[t]["close"] for t in range(i - 20, i)):
                s["macd_bottom_div"] = x["dif"] > min(dif_vals)
            if dif_vals and close >= max(rows[t]["close"] for t in range(i - 20, i)):
                s["macd_top_div"] = x["dif"] < max(dif_vals)

        s["rsi_oversold"] = _valid(x["rsi6"]) and x["rsi6"] < 20
        s["kdj_high_death"] = (_cross(ks, ds, i, False)
                               and _valid(prev["k"]) and prev["k"] > 80)
        s["boll_break_low"] = _valid(x["boll_lower"]) and close < x["boll_lower"]
        if i >= 20:
            atr_hist = [ind[t]["atr"] for t in range(i - 20, i) if _valid(ind[t]["atr"])]
            if atr_hist and _valid(x["atr"]):
                s["atr_spike"] = x["atr"] > 1.5 * (sum(atr_hist) / len(atr_hist))

        # 大阴线阈值结合前期波动率，不用固定跌幅
        prior_atr_pct = prev["atr_pct"]
        dyn = max(2.0, 1.5 * prior_atr_pct) if _valid(prior_atr_pct) else 3.0
        day_pct = (close / prev_close - 1) * 100 if prev_close else 0
        rng = rows[i]["high"] - rows[i]["low"]
        close_pos = (close - rows[i]["low"]) / rng if rng > 0 else 0.5
        s["big_bearish"] = day_pct <= -dyn and close_pos < 0.3
        s["bearish_3"] = i >= 2 and all(rows[t]["close"] < rows[t - 1]["close"] for t in (i - 2, i - 1, i))
        s["gap_down"] = rows[i]["open"] < prev_close * 0.995
        upper_shadow = rows[i]["high"] - max(rows[i]["open"], close)
        s["long_upper_shadow"] = rng > 0 and upper_shadow / rng > 0.5

        result.append(s)
    return result
