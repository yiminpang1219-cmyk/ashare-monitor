"""市场周期与拐点识别模型（第二阶段新增模块）。

设计原则（对应任务书第九节）：
1. 只用截至当日及之前的数据，无未来函数、无前视偏差；
2. 六阶段是"状态判定"，不是价格预测，不输出涨跌概率；
3. 顶部风险分与底部机会分独立计算，不是 100 互减；
4. 数据缺失时降低可信度，证据不足时明确"信号不足，暂无法判断"；
5. 超卖不等于底部，MACD金叉不等于买点，顶部预警不等于立即下跌；
6. 每一项判定都返回中文依据，可逐条追溯。

六阶段：
  S1 上涨趋势
  S2 顶部风险累积（分超买型顶 A / 反弹失败型顶 B）
  S3 下跌趋势形成（分短期调整 / 中期趋势破坏）
  S4 下跌加速与恐慌释放
  S5 底部观察与反弹尝试（底部观察 / 初步反弹 / 底部确认待验证）
  S6 底部确认与趋势修复（初步反转 / 趋势确认 / 回踩确认）
"""

import datetime as dt

from src import indicators

# 阶段元信息：给用户看的稳定表述
STAGES = {
    "S1": {"name": "上涨趋势", "order": 1,
           "summary": "市场处于上涨趋势，趋势尚未出现明显破坏。"},
    "S2": {"name": "顶部风险累积", "order": 2,
           "summary": "高位出现动能衰减迹象，但尚未形成下跌趋势；不等于马上会跌。"},
    "S3": {"name": "下跌趋势形成", "order": 3,
           "summary": "趋势已经转弱或下跌趋势形成，需区分短期调整与中期破坏。"},
    "S4": {"name": "下跌加速与恐慌释放", "order": 4,
           "summary": "出现加速下跌或恐慌抛售；超卖本身不等于底部。"},
    "S5": {"name": "底部观察与反弹尝试", "order": 5,
           "summary": "出现超卖或动能衰减，但尚未完成有效反转确认。"},
    "S6": {"name": "底部确认与趋势修复", "order": 6,
           "summary": "趋势修复信号出现并逐步验证；确认通常发生在最低点之后。"},
}

# 数据可信度：成交额、宽度、板块缺失都会扣分
CREDIBILITY_NOTE = (
    "成交额数据缺失时，量价确认类信号不计入；"
    "市场宽度或板块数据缺失时，相应维度不计入并降低可信度。"
)


def _valid(v):
    return v is not None and not (isinstance(v, float) and v != v)


def _pct_change(closes, i, n):
    """第 i 日相对 n 日前的涨跌幅（%）；只用过去数据。"""
    if i - n < 0 or not _valid(closes[i]) or not _valid(closes[i - n]) or closes[i - n] == 0:
        return None
    return (closes[i] / closes[i - n] - 1) * 100


def _slope(series, i, n=5):
    """均线 n 日斜率（百分点）；None 表示数据不足。"""
    if i - n < 0 or not _valid(series[i]) or not _valid(series[i - n]) or series[i - n] == 0:
        return None
    return (series[i] / series[i - n] - 1) * 100


def _pos_in_range(closes, i, window=60):
    """收盘价在近 window 日高低区间的位置 0-100。"""
    if i < window - 1:
        return None
    seg = closes[i - window + 1:i + 1]
    seg = [v for v in seg if _valid(v)]
    if not seg:
        return None
    lo, hi = min(seg), max(seg)
    if hi == lo:
        return 50.0
    return (closes[i] - lo) / (hi - lo) * 100


def _drawdown_from_peak(closes, i, window=120):
    """距近 window 日最高点的回撤（%，负数）。"""
    if i < window - 1:
        return None
    seg = [v for v in closes[i - window + 1:i + 1] if _valid(v)]
    if not seg:
        return None
    peak = max(seg)
    return (closes[i] / peak - 1) * 100 if peak else None


def _consecutive_below(closes, mas, i, n=20):
    """连续多少日收盘在 MA20 下方（最多回溯 n 日）。"""
    cnt = 0
    for t in range(i, max(-1, i - n - 1), -1):
        if _valid(closes[t]) and _valid(mas[t]) and closes[t] < mas[t]:
            cnt += 1
        else:
            break
    return cnt


def _recent_any(sigs, key, i, n):
    return any(sigs[t].get(key) for t in range(max(0, i - n + 1), i + 1))


def _golden_cross(fast, slow, i):
    """fast 上穿 slow。"""
    if i < 1 or not all(_valid(s[t]) for s in (fast, slow) for t in (i - 1, i)):
        return False
    return fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]


def _deduce_divergence(ind, sigs, i, kind="top", window=5):
    """近 window 日内是否出现顶/底背离信号。"""
    key = "macd_top_div" if kind == "top" else "macd_bottom_div"
    return _recent_any(sigs, key, i, window)


def analyze_index(rows, ind, sigs, feat=None, amount_available=False):
    """对单个指数逐日计算阶段状态与两个评分。

    返回 dict：
      dates: 与 rows 等长的日期列表
      stages: 每日阶段代码列表
      top_score: 每日顶部风险分（0-100）
      bottom_score: 每日底部机会分（0-100）
      evidence: 最近一日的可追溯依据 dict
      credibility: 最近一日可信度 dict
    """
    if not rows or len(rows) != len(ind):
        raise ValueError("rows 与 ind 长度不一致")

    closes = [r["close"] for r in rows]
    high = [r["high"] for r in rows]
    low = [r["low"] for r in rows]
    volumes = [r.get("volume") for r in rows]
    amounts = [r.get("amount") for r in rows]
    dates = [r["date"] for r in rows]

    ma5 = [x["ma5"] for x in ind]
    ma10 = [x["ma10"] for x in ind]
    ma20 = [x["ma20"] for x in ind]
    ma60 = [x["ma60"] for x in ind]
    dif = [x["dif"] for x in ind]
    dea = [x["dea"] for x in ind]
    rsi6 = [x["rsi6"] for x in ind]
    rsi12 = [x["rsi12"] for x in ind]
    k = [x["k"] for x in ind]
    d = [x["d"] for x in ind]
    atrpct = [x["atr_pct"] for x in ind]

    stages = [None] * len(rows)
    top_scores = [None] * len(rows)
    bottom_scores = [None] * len(rows)
    detail_last = None

    for i in range(len(rows)):
        # 需要至少 60 日数据才能给出阶段判断
        if i < 60:
            continue

        # ---------- 基础量 ----------
        pos60 = _pos_in_range(closes, i, 60)
        pos120 = _pos_in_range(closes, i, 120)
        dd120 = _drawdown_from_peak(closes, i, 120)
        s20 = _slope(ma20, i, 5)
        s60 = _slope(ma60, i, 5)
        s5 = _slope(ma5, i, 3)
        s10 = _slope(ma10, i, 3)
        below20 = _consecutive_below(closes, ma20, i, 20)
        r6, r12 = rsi6[i], rsi12[i]
        top_div = _deduce_divergence(ind, sigs, i, "top", 5)
        bot_div = _deduce_divergence(ind, sigs, i, "bottom", 10)
        macd_gold = _golden_cross(dif, dea, i)
        macd_death = (i > 0 and _valid(dif[i]) and _valid(dea[i])
                      and _valid(dif[i - 1]) and _valid(dea[i - 1])
                      and dif[i - 1] >= dea[i - 1] and dif[i] < dea[i])
        kdj_gold = _golden_cross(k, d, i)
        near_zero = _valid(dif[i]) and abs(dif[i]) < 0.3 * (ind[i].get("close") or 1) * 0.01
        above_ma20 = _valid(ma20[i]) and closes[i] > ma20[i]
        above_ma5_10 = (_valid(ma5[i]) and _valid(ma10[i])
                        and closes[i] > ma5[i] and closes[i] > ma10[i])
        bear_align = (_valid(ma5[i]) and _valid(ma10[i]) and _valid(ma20[i]) and _valid(ma60[i])
                      and ma5[i] < ma10[i] < ma20[i] < ma60[i])

        # 成交量与成交额口径
        amount_ok = amount_available and _valid(amounts[i]) and amounts[i] > 0
        vol5 = None
        vol20 = None
        if all(_valid(v) for v in volumes[max(0, i - 20):i + 1]):
            recent = [v for v in volumes[max(0, i - 20):i + 1] if _valid(v)]
            vol5 = sum(volumes[max(0, i - 5):i + 1]) / max(1, len([v for v in volumes[max(0, i - 5):i + 1] if _valid(v)]))
            vol20 = sum(recent) / len(recent) if recent else None
        vol_shrink = (_valid(vol5) and _valid(vol20) and vol20 > 0 and vol5 < vol20 * 0.85)
        vol_expand = (_valid(vol5) and _valid(vol20) and vol20 > 0 and vol5 > vol20 * 1.15)

        day_ret = _pct_change(closes, i, 1)
        ret5 = _pct_change(closes, i, 5)
        ret20 = _pct_change(closes, i, 20)
        atr_high = _valid(atrpct[i]) and atrpct[i] > 3.0

        # 长下影线（止跌候选）
        rng = high[i] - low[i]
        lower_shadow = (min(rows[i]["open"], closes[i]) - low[i]) if rng > 0 else 0
        long_lower = rng > 0 and lower_shadow / rng > 0.5

        # ---------- 顶部风险评分（独立 0-100） ----------
        # 各项满分之和 100；每项先按条件打分再求和
        t_items = []
        def tadd(name, score, maximum, reason):
            t_items.append({"name": name, "score": round(score, 2), "max": maximum, "reason": reason})

        # 1 高位价格位置（20分）
        v = 0
        if _valid(pos60):
            if pos60 >= 95: v = 20
            elif pos60 >= 85: v = 15
            elif pos60 >= 70: v = 8
        tadd("价格位置", v, 20,
             f"近60日区间位置 {pos60:.1f}/100" if _valid(pos60) else "价格位置数据不足")
        # 2 MACD顶背离（15分）
        v = 15 if top_div else 0
        tadd("MACD顶背离", v, 15, "近5日出现价格创新高而DIF未同步创新高" if top_div else "近5日无顶背离")
        # 3 RSI超买及转弱（15分）
        v = 0
        if _valid(r6):
            if r6 >= 80: v = 15
            elif r6 >= 70: v = 10
            elif r6 >= 60 and _slope(rsi6, i, 3) is not None and _slope(rsi6, i, 3) < 0: v = 6
        tadd("RSI超买/转弱", v, 15, f"RSI6={r6:.1f}" if _valid(r6) else "RSI数据不足")
        # 4 均线斜率转平/向下（15分）
        v = 0
        if _valid(s20):
            if s20 < 0: v = 15
            elif s20 < 0.5: v = 10
            elif s5 is not None and s5 < 0: v = 6
        tadd("均线斜率变化", v, 15, f"MA20五日斜率={s20:.2f}%" if _valid(s20) else "MA20斜率数据不足")
        # 5 量价背离（10分）：成交额缺失时不计入
        if amount_ok:
            v = 8 if (vol_shrink and ret5 is not None and ret5 > 0) else 0
            tadd("缩量上涨背离", v, 10, "上涨但近5日量能低于20日均量" if v else "未见明显缩量上涨")
        else:
            tadd("量价背离", 0, 0, "成交额缺失，本项不计入（降低可信度）")
        # 6 均线空头排列 / 跌破MA20（10分，趋势破坏的确认项）
        v = 0
        if bear_align: v = 6
        if below20 >= 3: v += 4
        tadd("趋势结构走弱", min(v, 10), 10,
             f"连续{below20}日收于MA20下方；空头排列={'是' if bear_align else '否'}")
        # 7 长上影/大阴线（10分）
        v = 0
        if sigs[i].get("long_upper_shadow") and _valid(pos60) and pos60 >= 80: v = 10
        elif sigs[i].get("big_bearish") and _valid(pos60) and pos60 >= 70: v = 8
        tadd("高位K线警示", v, 10, "高位出现长上影或大阴线" if v else "无明显高位K线警示")
        # 8 连续下跌（5分，反弹失败型顶的确认）
        v = 5 if (below20 >= 3 and ret5 is not None and ret5 < 0) else 0
        tadd("反弹失败迹象", v, 5,
             "跌破MA20后反弹乏力、重新走弱" if v else "暂无反弹失败迹象")

        top_total = sum(x["score"] for x in t_items if x["max"] > 0)
        top_max = sum(x["max"] for x in t_items)
        top_score = round(top_total / top_max * 100, 1) if top_max else 0.0

        # ---------- 底部机会评分（独立 0-100） ----------
        b_items = []
        def badd(name, score, maximum, reason):
            b_items.append({"name": name, "score": round(score, 2), "max": maximum, "reason": reason})

        # 1 回撤幅度（15分）
        v = 0
        if _valid(dd120):
            if dd120 <= -25: v = 15
            elif dd120 <= -15: v = 11
            elif dd120 <= -8: v = 6
        badd("阶段回撤幅度", v, 15, f"距近120日高点 {dd120:.1f}%" if _valid(dd120) else "回撤数据不足")
        # 2 区间位置（15分）
        v = 0
        if _valid(pos120):
            if pos120 <= 15: v = 15
            elif pos120 <= 30: v = 10
            elif pos120 <= 50: v = 5
        badd("60/120日区间位置", v, 15,
             f"近120日区间位置 {pos120:.1f}/100" if _valid(pos120) else "区间位置数据不足")
        # 3 RSI超卖与回升（15分）
        v = 0
        if _valid(r6):
            if r6 < 20: v = 15
            elif r6 < 30: v = 10
            elif r6 < 45 and _slope(rsi6, i, 3) is not None and _slope(rsi6, i, 3) > 0: v = 6
        badd("RSI超卖与回升", v, 15, f"RSI6={r6:.1f}" if _valid(r6) else "RSI数据不足")
        # 4 MACD底背离（15分）
        v = 12 if bot_div else 0
        badd("MACD底背离", v, 15, "近10日出现价格创新低而DIF未同步创新低" if bot_div else "近10日无底背离")
        # 5 下跌动能衰减（15分）：ATR回落 + 长下影 + 跌幅收窄
        v = 0
        atr_prev = atrpct[max(0, i - 5)] if i >= 5 else None
        if _valid(atrpct[i]) and _valid(atr_prev) and atrpct[i] < atr_prev * 0.8: v += 5
        if long_lower: v += 5
        if _valid(ret5) and _valid(ret20) and ret5 > ret20: v += 5
        badd("下跌动能衰减", min(v, 15), 15,
             f"ATR={'回落' if v >= 5 else '未明显回落'}；长下影={'有' if long_lower else '无'}")
        # 6 初步反弹信号（10分）：金叉/站上短均线单独列示，权重刻意压低
        # 任务书明确"不允许把MACD金叉等同于买点"，故金叉类信号满分仅10（原15），
        # 真正的确认权重放在第8项趋势修复（站上MA20+MA20转上+宽度）。
        v = 0
        if macd_gold: v += 3
        if kdj_gold: v += 3
        if above_ma5_10: v += 4
        badd("初步反弹信号", min(v, 10), 10,
             f"MACD金叉={'是' if macd_gold else '否'}；KDJ金叉={'是' if kdj_gold else '否'}；站上MA5/10={'是' if above_ma5_10 else '否'}（金叉不等于买点，权重已压低）")
        # 7 市场宽度改善（10分）：由调用方注入，缺省不计入
        breadth_val = (feat or {}).get("breadth_improve") if i == len(rows) - 1 else None
        if breadth_val is not None:
            v = 10 if breadth_val else 0
            badd("市场宽度改善", v, 10, "上涨家数占比回升" if breadth_val else "宽度未改善")
        else:
            badd("市场宽度改善", 0, 0, "宽度数据未接入，本项不计入（降低可信度）")
        # 8 趋势修复（15分）：这是底部确认的核心证据，权重最高
        # 必须"站上MA20 + MA20转上"同时满足才给高分，单金叉无法达到底部确认区
        v = 0
        if above_ma20: v += 5
        if _valid(s20) and s20 > 0: v += 6
        if _valid(r12) and r12 >= 50: v += 4
        badd("趋势修复信号", min(v, 15), 15,
             f"站上MA20={'是' if above_ma20 else '否'}；MA20转向={'向上' if _valid(s20) and s20 > 0 else '非向上'}；RSI12≥50={'是' if _valid(r12) and r12 >= 50 else '否'}")

        bottom_total = sum(x["score"] for x in b_items if x["max"] > 0)
        bottom_max = sum(x["max"] for x in b_items)
        bottom_score = round(bottom_total / bottom_max * 100, 1) if bottom_max else 0.0

        # ---------- 六阶段判定 ----------
        # 判定优先级：先看下跌加速(S4)与趋势破坏(S3)，再看修复(S6/S5)，最后顶部(S2)与上涨(S1)
        # 每一步都写清依据，便于追溯
        panic = (day_ret is not None and day_ret <= -3.5) or (
            _valid(ret5) and ret5 <= -8) or (atr_high and below20 >= 2)
        accelerating = (_valid(ret5) and ret5 <= -6 and (s20 is not None and s20 < 0)) or (
            panic and bear_align)

        if accelerating:
            stage = "S4"
        elif below20 >= 3 and ((s20 is not None and s20 < 0) or bear_align or macd_death):
            stage = "S3"
        elif (above_ma20 and (s20 is not None and s20 > 0) and
              (_valid(r12) and r12 >= 50) and (macd_gold or near_zero)):
            stage = "S6"
        elif (bot_div or (macd_gold and below20 >= 1) or
              (long_lower and _valid(dd120) and dd120 <= -8)):
            stage = "S5"
        elif ((_valid(pos60) and pos60 >= 80) and
              (
                  # 顶背离：价格新高但动能未同步，最直接的顶部信号
                  top_div
                  # 超买型必须"超买 + 动能衰减"组合，不能只看RSI高
                  # （单边上涨中 RSI 必然超买，单独使用会误判普通上涨）
                  or ((_valid(r6) and r6 >= 70) and
                      ((s5 is not None and s5 < 0) or (s20 is not None and s20 < 0.3)))
                  # 均线走平下行（MA5连续3日负斜率）
                  or (s5 is not None and s5 < 0)
                  # 高位长上影
                  or (sigs[i].get("long_upper_shadow") and _valid(pos60) and pos60 >= 90)
              )):
            stage = "S2"
        elif above_ma20 and ((s20 is not None and s20 >= 0) or (_valid(s60) and s60 >= 0)):
            stage = "S1"
        elif (not above_ma20 and below20 >= 1):
            stage = "S3"
        else:
            # 信号不足，不硬判
            stage = "S5"

        stages[i] = stage
        top_scores[i] = top_score
        bottom_scores[i] = bottom_score

        if i == len(rows) - 1:
            # 顶部子类型
            top_type = None
            if stage == "S2":
                if top_div and (_valid(r6) and r6 >= 70):
                    top_type = "A_超买型顶部"
                elif below20 >= 1 and ret5 is not None and ret5 < 0:
                    top_type = "B_反弹失败型顶部"
                else:
                    top_type = "C_其他动能衰减"
            # 底部分级
            bottom_sub = None
            if stage in ("S5", "S6"):
                if stage == "S6":
                    bottom_sub = ("趋势确认" if (above_ma20 and _valid(s20) and s20 > 0 and
                                             (feat or {}).get("breadth_improve"))
                                  else "初步反转")
                elif macd_gold or kdj_gold or above_ma5_10:
                    bottom_sub = "初步反弹"
                else:
                    bottom_sub = "底部观察"

            detail_last = {
                "date": dates[i],
                "stage": stage,
                "stage_name": STAGES[stage]["name"],
                "stage_summary": STAGES[stage]["summary"],
                "top_type": top_type,
                "bottom_sub": bottom_sub,
                "top_score": top_score,
                "bottom_score": bottom_score,
                "top_items": t_items,
                "bottom_items": b_items,
                "key_facts": {
                    "close": closes[i],
                    "pos60": round(pos60, 1) if _valid(pos60) else None,
                    "pos120": round(pos120, 1) if _valid(pos120) else None,
                    "dd120": round(dd120, 2) if _valid(dd120) else None,
                    "ma20_slope_5d": round(s20, 3) if _valid(s20) else None,
                    "ma60_slope_5d": round(s60, 3) if _valid(s60) else None,
                    "below_ma20_days": below20,
                    "rsi6": round(r6, 1) if _valid(r6) else None,
                    "rsi12": round(r12, 1) if _valid(r12) else None,
                    "macd_top_div_recent5": top_div,
                    "macd_bottom_div_recent10": bot_div,
                    "macd_golden": macd_gold,
                    "kdj_golden": kdj_gold,
                    "above_ma5_ma10": above_ma5_10,
                    "above_ma20": above_ma20,
                    "bear_align": bear_align,
                    "ret5": round(ret5, 2) if _valid(ret5) else None,
                    "ret20": round(ret20, 2) if _valid(ret20) else None,
                    "long_lower_shadow": long_lower,
                    "atr_pct": round(atrpct[i], 2) if _valid(atrpct[i]) else None,
                },
            }

    # 可信度：成交额与宽度是否接入
    has_amount = amount_available and any(_valid(a) for a in amounts)
    credibility = {
        "level": "中" if has_amount else "偏低",
        "note": CREDIBILITY_NOTE,
        "amount_available": has_amount,
        "breadth_available": bool((feat or {}).get("breadth_improve") is not None),
    }
    return {
        "dates": dates,
        "stages": stages,
        "top_scores": top_scores,
        "bottom_scores": bottom_scores,
        "evidence": detail_last,
        "credibility": credibility,
    }


def aggregate_market(per_index, breadth_improve=None, sector_leading=None):
    """把六个指数的结果汇总成市场整体判断。

    per_index: {code: analyze_index 的返回 dict}
    返回可直接给首页卡片使用的数据。
    """
    if not per_index:
        return {"status": "insufficient", "message": "信号不足，暂无法判断"}

    last = {}
    for code, res in per_index.items():
        ev = res.get("evidence")
        if ev:
            last[code] = ev

    if not last:
        return {"status": "insufficient", "message": "信号不足，暂无法判断"}

    stage_count = {}
    for ev in last.values():
        stage_count[ev["stage"]] = stage_count.get(ev["stage"], 0) + 1
    # 以多数指数的阶段作为市场阶段；并列时取更靠风险端（order 小）的
    max_n = max(stage_count.values())
    tied = [s for s, n in stage_count.items() if n == max_n]
    market_stage = min(tied, key=lambda s: STAGES[s]["order"])

    top_avg = round(sum(e["top_score"] for e in last.values()) / len(last), 1)
    bottom_avg = round(sum(e["bottom_score"] for e in last.values()) / len(last), 1)

    # 主要依据：挑每个指数最关键的事实
    evidence_lines = []
    for code, ev in last.items():
        f = ev["key_facts"]
        parts = []
        if f.get("below_ma20_days"):
            parts.append(f"连续{f['below_ma20_days']}日收于MA20下方")
        if f.get("macd_top_div_recent5"):
            parts.append("MACD顶背离")
        if f.get("macd_bottom_div_recent10"):
            parts.append("MACD底背离")
        if f.get("macd_golden"):
            parts.append("MACD金叉")
        if f.get("above_ma20"):
            parts.append("站上MA20")
        if f.get("rsi6") is not None and f["rsi6"] >= 70:
            parts.append(f"RSI6偏热({f['rsi6']})")
        if f.get("rsi6") is not None and f["rsi6"] < 20:
            parts.append(f"RSI6超卖({f['rsi6']})")
        if parts:
            evidence_lines.append(f"{code}：{'、'.join(parts)}")

    # 接下来观察：按阶段给条件式清单（不预测涨跌）
    watch = {
        "S1": ["MA20是否保持向上", "高位是否出现MACD顶背离或RSI转弱", "市场宽度是否继续改善"],
        "S2": ["是否跌破MA20且MA20转下", "成交量是否放大下跌", "上涨家数是否下降"],
        "S3": ["MA20是否由走平转下降", "能否连续3日重新站回MA20", "空头排列是否扩散至更多指数"],
        "S4": ["下跌力度是否减弱", "是否出现长下影线或ATR回落", "跌停家数是否减少"],
        "S5": ["MACD/KDJ低位金叉后能否站上MA5/MA10", "是否出现底背离", "宽度是否改善"],
        "S6": ["回踩MA20是否守住", "MA20是否走平转上", "成交量是否配合上涨"],
    }[market_stage]

    sub = [e.get("bottom_sub") for e in last.values() if e.get("bottom_sub")]
    top_types = [e.get("top_type") for e in last.values() if e.get("top_type")]

    return {
        "status": "ok",
        "date": max(e["date"] for e in last.values()),
        "stage": market_stage,
        "stage_name": STAGES[market_stage]["name"],
        "stage_summary": STAGES[market_stage]["summary"],
        "stage_distribution": stage_count,
        "top_score": top_avg,
        "bottom_score": bottom_avg,
        "top_level": _score_level(top_avg, higher_is_risk=True),
        # 底部分级不只看分数：必须先有趋势修复证据（站上MA20且MA20转上），
        # 否则即使分数因超卖/金叉偏高，也只标"反弹尝试区"，避免把金叉当买点。
        "bottom_level": _bottom_level(bottom_avg, repair_confirmed=any(
            e.get("stage") == "S6" for e in last.values())),
        "top_types": sorted(set(top_types)),
        "bottom_subs": sorted(set(sub)),
        "evidence_lines": evidence_lines[:8],
        "watch_next": watch,
        "credibility": list(last.values())[-1].get("credibility", {}),
        "note": ("阶段判定基于技术状态的条件组合，不代表涨跌预测；"
                 "顶部风险累积不等于马上下跌，底部机会评分不等于买入信号。"),
    }


def _score_level(score, higher_is_risk=True):
    if higher_is_risk:
        if score >= 75: return "趋势破坏"
        if score >= 50: return "高位警戒"
        if score >= 25: return "风险累积"
        return "低风险"
    return ""


def _bottom_level(score, repair_confirmed=False):
    # 底部确认区/趋势修复区必须有 MA20 转向的实质证据，不能靠分数单独升级
    if repair_confirmed and score >= 70: return "底部确认区"
    if repair_confirmed and score >= 50: return "趋势修复区"
    if score >= 45: return "反弹尝试区"
    if score >= 25: return "底部观察区"
    return "底部观察区"
