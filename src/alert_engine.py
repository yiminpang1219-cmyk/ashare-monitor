"""大盘 + 板块综合预警引擎。

设计原则：
1. 每个分项分数都附带中文原因，评分可逐项追溯；
2. 只用截至当日的收盘确认数据，无未来函数；
3. 一周级逃顶信号采用已校准的 T9/T10/T11（高位区顶背离/超买），
   "跌破MA20"类只用于判断趋势状态，不当作逃顶信号；
4. 成交额缺失时明确标注使用成交量口径，不用估算值；
5. 板块数据来自腾讯申万一级行业快照，含 31 个行业，覆盖全市场；
6. "主力净额"按单笔金额分档统计，只写"主力口径净额"，不写成已证实资金流向；
7. 风险等级是模型推断，不是预测，不构成投资建议。
"""

import datetime as dt

from config import INDICES
from escape_top_bottom import TOP_RULES, build_features
from src import indicators

# 四级预警阈值（与需求书一致，未经回测验证，不得宣称准确率）
LEVELS = [
    (0, 24, "一级", "正常", "市场整体趋势健康，暂未发现明显系统性风险。"),
    (25, 49, "二级", "关注", "短期技术指标出现转弱迹象，需要关注市场变化。"),
    (50, 74, "三级", "警戒", "多个指标同时恶化，市场趋势明显转弱，需要谨慎新增仓位。"),
    (75, 100, "四级", "高危", "多个指数同步走弱，中期趋势可能遭到破坏，出现明显系统性风险信号。"),
]

# 五个类别的初始权重（合计 100 分）
WEIGHTS = {
    "trend": 25,
    "momentum": 20,
    "volume_price": 20,
    "breadth": 25,
    "volatility": 10,
}

# 科技成长 / 权重 / 防御 行业关键词（申万一级行业名称）
TECH = {"电子", "计算机", "通信", "传媒", "国防军工"}
WEIGHT_SECTOR = {"银行", "非银金融", "石油石化", "食品饮料"}
DEFENSIVE = {"银行", "煤炭", "公用事业", "交通运输", "食品饮料"}


def level_of(score):
    for lo, hi, num, name, desc in LEVELS:
        if lo <= score <= hi:
            return {"score": score, "level": num, "name": name, "description": desc}
    return {"score": score, "level": "四级", "name": "高危", "description": LEVELS[-1][4]}


def _pct(part, total):
    return part / total if total else 0.0


def _score_item(name, value, maximum, reason):
    return {"name": name, "score": round(value, 2), "max": maximum, "reason": reason}


def _last_n_vol(rows, i, n=5):
    vals = [r["volume"] for r in rows[max(0, i - n):i] if r.get("volume") is not None]
    return sum(vals) / len(vals) if vals else None


# --------------------------------------------------------------------------
# 大盘评分
# --------------------------------------------------------------------------

def score_market(index_data):
    """index_data: {code: {'rows':..., 'ind':..., 'sig':..., 'feat':...}}

    返回 {score, level, categories, signals, top_signals, details}
    """
    codes = [i["code"] for i in INDICES]
    short = {i["code"]: i["short"] for i in INDICES}
    n = len(codes)
    latest = {c: index_data[c]["rows"][-1] for c in codes}
    sig = {c: index_data[c]["sig"][-1] for c in codes}
    ind = {c: index_data[c]["ind"][-1] for c in codes}
    feat = {c: index_data[c]["feat"][-1] for c in codes}
    rows = {c: index_data[c]["rows"] for c in codes}

    # ---- 趋势 25 分 ----
    below20 = [c for c in codes if sig[c]["below_ma20"]]
    below60 = [c for c in codes if sig[c]["below_ma60"]]
    slope = [c for c in codes if sig[c]["ma20_slope_down"]]
    bear = [c for c in codes if sig[c]["bear_align"]]
    trend_items = [
        _score_item("跌破MA20的指数数", _pct(len(below20), n) * 8, 8,
                    "跌破MA20的指数：" + ("、".join(short[c] for c in below20) or "无")),
        _score_item("跌破MA60的指数数", _pct(len(below60), n) * 7, 7,
                    "跌破MA60的指数：" + ("、".join(short[c] for c in below60) or "无")),
        _score_item("MA20走平或下行的指数数", _pct(len(slope), n) * 5, 5,
                    "MA20下行的指数：" + ("、".join(short[c] for c in slope) or "无")),
        _score_item("均线空头排列的指数数", _pct(len(bear), n) * 5, 5,
                    "空头排列的指数：" + ("、".join(short[c] for c in bear) or "无")),
    ]
    trend = sum(x["score"] for x in trend_items)

    # ---- 动能 20 分 ----
    # 一周级逃顶信号经过样本内外校准：高位区顶背离/超买才有效；
    # 普通死叉只反映转弱，不能提示逃顶，因此分值低。
    top_hits = [c for c in codes if any(
        TOP_RULES[k](feat[c]) for k in ("T9_高位区MACD顶背离",
                                        "T10_高位区RSI超买",
                                        "T11_高位顶背离+RSI偏热"))]
    macd_death = [c for c in codes if sig[c]["macd_death"]]
    weak_rsi = [c for c in codes if ind[c]["rsi6"] is not None and ind[c]["rsi6"] < 40]
    momentum_items = [
        _score_item("高位区超买/顶背离的指数数", _pct(len(top_hits), n) * 9, 9,
                    "一周尺度有效信号：" + ("、".join(short[c] for c in top_hits) or "无")
                    + "（仅在高位区出现时计入）"),
        _score_item("MACD死叉的指数数", _pct(len(macd_death), n) * 5, 5,
                    "MACD死叉：" + ("、".join(short[c] for c in macd_death) or "无")
                    + "（死叉不等于高危，权重较低）"),
        _score_item("RSI6持续偏弱的指数数", _pct(len(weak_rsi), n) * 6, 6,
                    "RSI6低于40：" + ("、".join(short[c] for c in weak_rsi) or "无")),
    ]
    momentum = sum(x["score"] for x in momentum_items)

    # ---- 量价 20 分（成交额缺失，明确降级为成交量口径） ----
    amount_ok = sum(1 for c in codes if latest[c].get("amount") is not None)
    vol_up_down = []
    vol_down = []
    for c in codes:
        i = len(rows[c]) - 1
        avg5 = _last_n_vol(rows[c], i)
        vol = latest[c].get("volume")
        chg = latest[c].get("pct_change")
        if chg is None and i >= 1 and rows[c][i - 1]["close"]:
            chg = (latest[c]["close"] / rows[c][i - 1]["close"] - 1) * 100
        if avg5 and vol:
            if vol >= avg5 * 1.5 and chg is not None and chg < 0:
                vol_down.append(c)
            if vol <= avg5 * 0.7 and chg is not None and chg > 0:
                vol_up_down.append(c)
    volume_items = [
        _score_item("放量下跌的指数数", _pct(len(vol_down), n) * 10, 10,
                    "成交量较5日均值放大50%以上同时下跌："
                    + ("、".join(short[c] for c in vol_down) or "无")),
        _score_item("缩量上涨的指数数", _pct(len(vol_up_down), n) * 5, 5,
                    "成交量低于5日均值70%同时上涨："
                    + ("、".join(short[c] for c in vol_up_down) or "无")),
        _score_item("成交额数据完整度", (1 - _pct(amount_ok, n)) * 5, 5,
                    f"六大指数中 {amount_ok}/6 有成交额；"
                    + ("成交额完整" if amount_ok == n else "部分指数仅有成交量，本类按成交量口径评分，不等同成交额")),
    ]
    volume_price = sum(x["score"] for x in volume_items)

    # ---- 波动率与K线异常 10 分 ----
    atr_spike = [c for c in codes if sig[c]["atr_spike"]]
    bearish = [c for c in codes if sig[c]["big_bearish"] or sig[c]["bearish_3"]]
    vol_items = [
        _score_item("ATR异常放大的指数数", _pct(len(atr_spike), n) * 5, 5,
                    "ATR放大：" + ("、".join(short[c] for c in atr_spike) or "无")),
        _score_item("大阴线或连续阴线的指数数", _pct(len(bearish), n) * 5, 5,
                    "大阴线/连续阴线：" + ("、".join(short[c] for c in bearish) or "无")
                    + "（已结合近期波动，非固定跌幅）"),
    ]
    volatility = sum(x["score"] for x in vol_items)

    categories = {
        "trend": {"name": "趋势", "weight": WEIGHTS["trend"], "score": round(trend, 2),
                  "items": trend_items},
        "momentum": {"name": "动能", "weight": WEIGHTS["momentum"], "score": round(momentum, 2),
                     "items": momentum_items},
        "volume_price": {"name": "量价", "weight": WEIGHTS["volume_price"],
                         "score": round(volume_price, 2), "items": volume_items},
        "volatility": {"name": "波动率与K线", "weight": WEIGHTS["volatility"],
                       "score": round(volatility, 2), "items": vol_items},
    }
    return {
        "categories": categories,
        "score_parts": {"trend": trend, "momentum": momentum,
                        "volume_price": volume_price, "breadth": None,
                        "volatility": volatility},
        "below20": below20, "below60": below60, "top_hits": top_hits,
        "data_note": f"成交额完整度 {amount_ok}/6",
    }


# --------------------------------------------------------------------------
# 市场宽度（来自申万一级行业板块内涨跌家数汇总）
# --------------------------------------------------------------------------

def score_breadth(boards):
    """boards: fetch_tencent_sw_boards 的结果。"""
    up = sum(b["up_count"] or 0 for b in boards)
    down = sum(b["down_count"] or 0 for b in boards)
    total = up + down
    down_ratio = _pct(down, total) if total else None
    down20 = sum(1 for b in boards if (b.get("pct_20d") or 0) < 0)
    down60 = sum(1 for b in boards if (b.get("pct_60d") or 0) < 0)

    if down_ratio is None:
        b1 = 0.0
        reason1 = "板块内涨跌家数缺失，本项不计分（不使用估算值）"
    elif down_ratio >= 0.7:
        b1 = 10.0
        reason1 = f"下跌家数占 {down_ratio*100:.0f}%（{down}/{total}），超过70%"
    elif down_ratio >= 0.6:
        b1 = 7.0
        reason1 = f"下跌家数占 {down_ratio*100:.0f}%（{down}/{total}）"
    elif down_ratio >= 0.5:
        b1 = 4.0
        reason1 = f"下跌家数占 {down_ratio*100:.0f}%（{down}/{total}）"
    else:
        b1 = 0.0
        reason1 = f"下跌家数占 {down_ratio*100:.0f}%（{down}/{total}），多数上涨"

    items = [
        _score_item("全市场下跌家数占比", b1, 10, reason1),
        _score_item("近20日下跌的行业数", _pct(down20, len(boards)) * 8, 8,
                    f"{down20}/{len(boards)} 个申万一级行业近20日为负"),
        _score_item("近60日下跌的行业数", _pct(down60, len(boards)) * 7, 7,
                    f"{down60}/{len(boards)} 个申万一级行业近60日为负"),
    ]
    return {
        "name": "市场宽度", "weight": WEIGHTS["breadth"],
        "score": round(sum(x["score"] for x in items), 2),
        "items": items,
        "up_count": up, "down_count": down, "down_ratio": down_ratio,
        "coverage": f"申万一级行业 {len(boards)} 个，板块内个股涨跌家数汇总",
    }


# --------------------------------------------------------------------------
# 板块预警情景 A—D
# --------------------------------------------------------------------------

def detect_board_scenarios(boards, index_data):
    """按需求书 7.5 节的四种情景识别，措辞保持客观，不写成已证实资金流向。"""
    out = []
    by_name = {b["name"]: b for b in boards}
    sh = index_data["000001"]["rows"][-1]
    sh5 = index_data["000001"]["ind"][-1]
    cyb = index_data["399006"]["rows"][-1]
    zz1000 = index_data["000852"]["rows"][-1]

    def chg5(row, ind):
        if ind.get("ma5") is None:
            return None
        return (row["close"] / ind["ma5"] - 1) * 100  # 近似：距MA5，不等于精确5日涨幅

    def sector_avg(names, field):
        vals = [by_name[n][field] for n in names if n in by_name and by_name[n].get(field) is not None]
        return sum(vals) / len(vals) if vals else None

    tech_names = [b["name"] for b in boards if b["name"] in TECH]
    weight_names = [b["name"] for b in boards if b["name"] in WEIGHT_SECTOR]
    def_names = [b["name"] for b in boards if b["name"] in DEFENSIVE]

    up = sum(b["up_count"] or 0 for b in boards)
    down = sum(b["down_count"] or 0 for b in boards)

    # 情景A：科技先于大盘走弱
    tech5 = sector_avg(tech_names, "pct_5d")
    tech20 = sector_avg(tech_names, "pct_20d")
    if tech5 is not None and tech5 < -2 and (sh5.get("ma20") is None or sh["close"] >= sh5["ma20"] * 0.99):
        out.append({
            "scenario": "A", "title": "科技板块先于大盘走弱",
            "level": "关注",
            "evidence": f"科技类行业近5日平均{tech5:.1f}%，近20日平均"
                        + (f"{tech20:.1f}%" if tech20 is not None else "数据缺失")
                        + "；上证指数仍在MA20附近或以上",
            "interpretation": "科技成长板块出现领先性走弱迹象，指数可能受到权重板块支撑，市场内部结构需留意。",
        })

    # 情景B：权重托指数
    w_chg = sector_avg(weight_names, "pct_change")
    if (w_chg is not None and w_chg > 0
            and (cyb.get("pct_change") or 0) < 0 and (zz1000.get("pct_change") or 0) < 0
            and down > up):
        out.append({
            "scenario": "B", "title": "权重板块相对抗跌，指数与个股分化",
            "level": "关注",
            "evidence": f"金融/石油石化等权重行业当日平均{w_chg:.2f}%，创业板、中证1000下跌，"
                        f"全市场下跌{down}家 > 上涨{up}家",
            "interpretation": "指数表现可能主要由部分权重板块贡献，市场整体赚钱效应不足。",
        })

    # 情景C：多个板块同步走弱
    down20 = sum(1 for b in boards if (b.get("pct_20d") or 0) < 0)
    down_today = sum(1 for b in boards if (b.get("pct_change") or 0) < 0)
    if down20 >= len(boards) * 0.7 and down_today >= len(boards) * 0.7:
        out.append({
            "scenario": "C", "title": "多个板块同步走弱",
            "level": "警戒" if down20 >= len(boards) * 0.8 else "关注",
            "evidence": f"{down20}/{len(boards)} 个行业近20日为负，{down_today}/{len(boards)} 个行业当日下跌",
            "interpretation": "若同步伴随成交放大与下跌家数增加，需留意调整由结构性轮动转向系统性扩散的可能。",
        })

    # 情景D：防御板块持续走强
    def20 = sector_avg(def_names, "pct_20d")
    if def20 is not None and tech20 is not None and def20 > 0 and tech20 < -3:
        out.append({
            "scenario": "D", "title": "防御板块相对占优",
            "level": "关注",
            "evidence": f"防御类行业近20日平均{def20:.1f}%，科技类行业近20日平均{tech20:.1f}%",
            "interpretation": "市场风格可能正在转向防御，需要关注成长板块的回撤风险；相对强弱变化不等于已证实的资金流向。",
        })
    return out


# --------------------------------------------------------------------------
# 一级—四级风险评分汇总
# --------------------------------------------------------------------------

def build_alert(index_data, boards, history=None):
    """生成一次完整预警快照。history 为既往 alerts 列表，用于比较昨日评分。"""
    market = score_market(index_data)
    breadth = score_breadth(boards)
    parts = market["score_parts"]
    parts["breadth"] = breadth["score"]
    total = int(round(sum(parts[k] for k in WEIGHTS)))
    total = max(0, min(100, total))
    lvl = level_of(total)
    scenarios = detect_board_scenarios(boards, index_data)

    prev = None
    if history:
        prev = history[-1].get("overall", {}).get("score")
    delta_1d = (total - prev) if prev is not None else None
    delta_5d = None
    if history and len(history) >= 6:
        old = history[-6].get("overall", {}).get("score")
        if old is not None:
            delta_5d = total - old

    return {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "data_date": index_data["000001"]["rows"][-1]["date"],
        "overall": lvl,
        "score_parts": {k: round(v, 2) if v is not None else None for k, v in parts.items()},
        "weights": WEIGHTS,
        "categories": dict(market["categories"], breadth=breadth),
        "board_scenarios": scenarios,
        "delta_1d": delta_1d,
        "delta_5d": delta_5d,
        "data_note": market["data_note"],
        "facts": _facts(index_data, boards),
        "inference": _inference(lvl, market, breadth, scenarios),
    }


def _facts(index_data, boards):
    """实际行情数据与指标计算结果，不含推断。"""
    out = []
    for index in INDICES:
        c = index["code"]
        if c not in index_data:
            continue
        row = index_data[c]["rows"][-1]
        ind = index_data[c]["ind"][-1]
        out.append({
            "name": index["short"], "date": row["date"],
            "close": row["close"], "pct_change": row.get("pct_change"),
            "ma20": ind.get("ma20"), "ma60": ind.get("ma60"),
            "rsi6": ind.get("rsi6"),
        })
    return out


def _inference(lvl, market, breadth, scenarios):
    """模型推断与待验证判断，明确措辞。"""
    parts = []
    if market["top_hits"]:
        parts.append({"type": "模型推断", "text": "部分指数处于高位区且动能转弱，一周尺度存在回落风险信号；这不等于市场必然见顶。"})
    if market["below20"]:
        parts.append({"type": "指标状态", "text": f"{len(market['below20'])} 个指数已跌破MA20，短期趋势转弱；跌破MA20不代表中期趋势一定反转。"})
    if breadth.get("down_ratio") is not None and breadth["down_ratio"] >= 0.6:
        parts.append({"type": "指标状态", "text": f"全市场下跌家数占比 {breadth['down_ratio']*100:.0f}%，赚钱效应偏弱。"})
    if not parts:
        parts.append({"type": "模型推断", "text": "暂未识别到明显的多指标共振风险信号。"})
    parts.append({"type": "待验证判断", "text": "评分与等级基于当前权重与规则，尚未完成长期回测，不能作为预测准确率依据。"})
    return parts


def describe(alert):
    """生成中文市场诊断报告（首页用），区分数据来源与推断。"""
    o = alert["overall"]
    b = alert["categories"]["breadth"]
    p = [f"今日市场风险等级：{o['level']}{o['name']}（{o['score']}分）。",
         f"数据截止：{alert['data_date']}（{alert['data_note']}）。", ""]
    p.append("【实际行情与指标计算】")
    for f in alert["facts"]:
        chg = f"{f['pct_change']:+.2f}%" if f.get("pct_change") is not None else "—"
        ma20 = "下方" if f["ma20"] and f["close"] < f["ma20"] else "上方"
        p.append(f"- {f['name']}：{f['close']:.2f}（{chg}），收盘位于MA20{ma20}。")
    p.append("")
    p.append("【系统识别的信号】")
    for cat in alert["categories"].values():
        for item in cat["items"]:
            if item["score"] > 0:
                p.append(f"- {item['name']}：{item['reason']}（{item['score']}/{item['max']}分）")
    p.append("")
    p.append("【板块预警】")
    if alert["board_scenarios"]:
        for s in alert["board_scenarios"]:
            p.append(f"- 情景{s['scenario']} {s['title']}（{s['level']}）：{s['evidence']}。{s['interpretation']}")
    else:
        p.append("- 未触发预设的板块风险情景。")
    p.append("")
    p.append("【模型推断与待验证判断】")
    for x in alert["inference"]:
        p.append(f"- {x['type']}：{x['text']}")
    p.append("")
    p.append("【下一交易日观察】")
    if alert["delta_1d"] is not None:
        p.append(f"- 风险评分较上一交易日{alert['delta_1d']:+d}分"
                 + ("，风险正在累积。" if alert["delta_1d"] > 0 else "，风险有所缓和。"))
    p.append("- 观察跌破MA20的指数能否站回，以及下跌家数是否继续扩大。")
    p.append("- 观察高位板块的RSI与MACD顶背离是否延续。")
    p.append("")
    p.append("免责声明：本报告基于公开行情数据的量化统计与规则判断，仅供参考，不构成投资建议。"
             "市场有风险，投资需谨慎；过往表现不预示未来收益。")
    return "\n".join(p)
