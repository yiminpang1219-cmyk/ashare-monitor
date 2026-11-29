"""板块领先性横截面分析 —— M5。

重要限制（必须在页面显著标注）：
  板块数据源只提供当日快照 + 近5/20/60日涨幅，没有逐日历史序列。
  因此本模块做的是"横截面相对强弱比较"，不是"板块领先大盘见顶/见底"的历史验证。
  真正的领先性需要板块日线历史，当前数据源不支持。

本模块产出：
  - 顶部阶段：高弹性板块是否先走弱、权重板块是否托指数、领涨板块是否减少
  - 底部阶段：领先止跌榜、趋势修复榜
  - 每日快照累积：为未来做真正领先性打基础
"""

TECH_SECTORS = {"电子", "计算机", "通信", "传媒", "半导体", "国防军工"}
WEIGHT_SECTORS = {"银行", "非银金融", "保险", "食品饮料", "家用电器", "石油石化"}


def _v(x):
    return x is not None and not (isinstance(x, float) and x != x)


def analyze(boards, market_stage_code=""):
    """boards: board_history.json 的 boards 列表。"""
    if not boards:
        return {"insufficient": True, "reason": "无板块数据"}

    valid = [b for b in boards if _v(b.get("pct_change"))]
    n = len(valid)
    up = sum(1 for b in valid if b["pct_change"] > 0)
    up_ratio = round(up / n * 100, 1) if n else None
    neg20 = sum(1 for b in valid if _v(b.get("pct_20d")) and b["pct_20d"] < 0)
    neg60 = sum(1 for b in valid if _v(b.get("pct_60d")) and b["pct_60d"] < 0)
    inflow = sum(1 for b in valid if _v(b.get("main_net_inflow")) and b["main_net_inflow"] > 0)

    # 高弹性 vs 权重板块（横截面比较）
    tech = [b for b in valid if b.get("name") in TECH_SECTORS]
    weight = [b for b in valid if b.get("name") in WEIGHT_SECTORS]
    def avg(bs, key):
        vals = [b[key] for b in bs if _v(b.get(key))]
        return round(sum(vals) / len(vals), 2) if vals else None
    tech_perf = {"count": len(tech), "d1": avg(tech, "pct_change"),
                 "d5": avg(tech, "pct_5d"), "d20": avg(tech, "pct_20d")}
    weight_perf = {"count": len(weight), "d1": avg(weight, "pct_change"),
                   "d5": avg(weight, "pct_5d"), "d20": avg(weight, "pct_20d")}

    # 领先止跌榜：5日转正 但 20/60日仍为负（先于中期趋势止跌）
    rebound = []
    for b in valid:
        d5, d20, d60 = b.get("pct_5d"), b.get("pct_20d"), b.get("pct_60d")
        if _v(d5) and d5 > 0 and _v(d20) and _v(d60):
            score = (d5 * 2 - d20 * 0.5 - d60 * 0.2)
            rebound.append({"name": b["name"], "d5": round(d5, 2),
                            "d20": round(d20, 2), "d60": round(d60, 2),
                            "flow_5d": b.get("main_net_5d"),
                            "score": round(score, 2)})
    rebound.sort(key=lambda x: -x["score"])

    # 趋势修复榜：20日转正 且 资金5日为净流入
    repair = []
    for b in valid:
        d20, d60 = b.get("pct_20d"), b.get("pct_60d")
        f5 = b.get("main_net_5d")
        if _v(d20) and d20 > 0 and _v(f5):
            score = d20 * 1.5 + (f5 / 1e8) * 0.3 + (d60 or 0) * 0.2
            repair.append({"name": b["name"], "d20": round(d20, 2),
                           "d60": round(d60, 2) if _v(d60) else None,
                           "flow_5d_yi": round(f5 / 1e8, 2),
                           "score": round(score, 2)})
    repair.sort(key=lambda x: -x["score"])

    # 先走弱榜：5日跌幅最大（顶部阶段关注）
    weakening = sorted(
        [{"name": b["name"], "d5": b.get("pct_5d"),
          "d20": b.get("pct_20d"), "flow_5d": b.get("main_net_5d")}
         for b in valid if _v(b.get("pct_5d"))],
        key=lambda x: x["d5"])

    # 顶部/底部阶段判读（横截面代理）
    stage_read = None
    code = str(market_stage_code or "").upper()
    if code in ("S2", "S3"):
        tech_weak = (_v(tech_perf["d5"]) and tech_perf["d5"] < 0)
        weight_hold = (_v(weight_perf["d5"]) and weight_perf["d5"] > 0)
        stage_read = {
            "stage": "顶部风险/下跌形成",
            "tech_first_weak": "是（高弹性板块5日为负）" if tech_weak else "否",
            "weight_supporting": "是（权重板块5日为正，可能托指数）" if weight_hold else "否",
            "breadth": f"上涨板块 {up}/{n}（{up_ratio}%）",
            "note": "横截面代理：权重托指数、多数板块下跌时，指数可能失真。",
        }
    elif code in ("S5", "S6"):
        stage_read = {
            "stage": "底部观察/趋势修复",
            "first_stop_decline": [x["name"] for x in rebound[:3]],
            "first_repair": [x["name"] for x in repair[:3]],
            "breadth": f"上涨板块 {up}/{n}（{up_ratio}%）",
            "note": "横截面代理：率先止跌/资金先流入的板块值得观察，但无历史序列无法验证领先性。",
        }

    return {
        "insufficient": False,
        "date": None,
        "method_note": ("板块数据源只有当日快照与近5/20/60日涨幅，无逐日历史。"
                        "本分析为横截面相对强弱比较，不能证明板块领先大盘见顶或见底，"
                        "请在决策时降低对板块领先性的依赖。"),
        "breadth": {"up": up, "total": n, "up_ratio": up_ratio,
                    "neg20": neg20, "neg60": neg60, "inflow_positive": inflow},
        "tech_vs_weight": {"tech": tech_perf, "weight": weight_perf},
        "stage_read": stage_read,
        "rebound_leaders": rebound[:10],
        "repair_leaders": repair[:10],
        "weakening_leaders": weakening[:10],
    }
