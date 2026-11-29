"""三窗口条件式情景分析 —— M3。

任务书要求：未来 1-5 / 5-10 / 10-20 交易日，采用"如果…则…"的条件式推演，
不虚构涨跌概率；只有历史校准样本充足时才展示统计概率并注明样本量。

数据来源：
  - 当前技术状态：cycle.json 的 evidence（可追溯）
  - 均线支撑/阻力：真实 MA5/10/20/60/120 值
  - 历史统计：cycle_backtest.json 对应信号的样本外统计
"""


def _v(x):
    return x is not None and not (isinstance(x, float) and x != x)


def support_resistance(close, ind_last):
    """从真实均线计算支撑/阻力（低于现价为支撑，高于现价为阻力）。"""
    levels = []
    for key, label in (("ma5", "MA5"), ("ma10", "MA10"), ("ma20", "MA20"),
                       ("ma60", "MA60"), ("ma120", "MA120")):
        val = ind_last.get(key)
        if not _v(val):
            continue
        gap = (val / close - 1) * 100
        levels.append({"name": label, "value": round(val, 2),
                       "gap_pct": round(gap, 2),
                       "role": "支撑" if gap <= 0 else "阻力"})
    support = sorted([x for x in levels if x["role"] == "支撑"],
                     key=lambda x: -x["value"])[:3]
    resist = sorted([x for x in levels if x["role"] == "阻力"],
                    key=lambda x: x["value"])[:3]
    return {"support": support, "resistance": resist}


def build_scenarios(ev, ind_last, hist_stats=None):
    """基于当前证据生成三窗口情景。

    ev: cycle.json 中某指数的 evidence dict
    ind_last: 该指数最后一根指标 dict
    hist_stats: cycle_backtest 中对应阶段的统计 dict（可选，样本不足时为 None）
    """
    kf = ev.get("key_facts") or {}
    close = ev.get("close", kf.get("close"))
    if not _v(close):
        return {"insufficient": True, "reason": "缺少最新收盘价"}

    stage = ev.get("stage_code") or ev.get("stage") or ""
    pos60 = kf.get("pos60")
    above20 = kf.get("above_ma20")
    s20 = kf.get("ma20_slope_5d")
    below_days = kf.get("below_ma20_days") or 0
    bear_align = kf.get("bear_align")
    top_div = kf.get("macd_top_div_recent5")
    bot_div = kf.get("macd_bottom_div_recent10")
    macd_gold = kf.get("macd_golden")
    rsi6 = kf.get("rsi6")

    sr = support_resistance(close, ind_last)
    ma20 = ind_last.get("ma20")
    ma20_txt = f"{ma20:.2f}" if _v(ma20) else "MA20（数据不足）"

    # ---- 情景 A：恶化 ----
    if above20:
        a_trigger = f"重新跌破 {ma20_txt} 且 MA20 斜率转负"
    else:
        a_trigger = f"持续收在 {ma20_txt} 下方且 MA20 继续下行"
    a_path = ("空头排列延续、市场宽度恶化、跌破近期支撑"
              if bear_align else "反弹受阻后再次走弱、支撑位失守")
    scenario_a = {
        "name": "情景A · 风险升级",
        "if": a_trigger,
        "then": f"下跌趋势可能延续，下一支撑看 {sr['support'][0]['value'] if sr['support'] else '前低'}",
        "watch": ["是否连续3日无法站回MA20", "下跌板块数量是否继续扩大",
                  "是否出现放量阴线"],
    }

    # ---- 情景 B：改善 ----
    b_trigger = (f"重新站上 {ma20_txt} 且 MA20 走平/转上"
                 if not above20 else "站稳MA20并放量上行")
    scenario_b = {
        "name": "情景B · 风险解除",
        "if": b_trigger,
        "then": "短期反弹可靠性提高，需看回踩能否守住MA20",
        "watch": ["成交量是否配合恢复", "上涨家数是否持续增加",
                  "站上MA20的指数数量是否增多"],
    }

    # ---- 情景 C：反弹失败 ----
    scenario_c = {
        "name": "情景C · 反弹失败",
        "if": f"站回 {ma20_txt} 后数日内再次有效跌破，且多指数同步走弱",
        "then": "可能属于下跌途中的反抽，而非趋势反转；需重新回到风险升级路径",
        "watch": ["站回MA20的持续时间", "回踩时成交量是否放大",
                  "是否有板块同步转弱"],
    }

    # ---- 分窗口要点 ----
    windows = {
        "w1_5": {
            "label": "未来1–5个交易日（短期）",
            "focus": ("关注是否守住最近支撑、反弹能否延续；"
                      "此窗口内技术指标易反复，不宜据单日信号下结论。"),
            "risk_upgrade": "跌破最近支撑且成交量放大",
            "risk_relief": "站上MA5/MA10且不再创新低",
        },
        "w5_10": {
            "label": "未来5–10个交易日（中短期）",
            "focus": ("关注MA20能否收复、MACD是否转强；"
                      "若站回MA20后回踩不破，反弹可信度提升。"),
            "risk_upgrade": "MA20持续下行且多次反抽失败",
            "risk_relief": "MA20走平转上 + 市场宽度改善",
        },
        "w10_20": {
            "label": "未来10–20个交易日（中期）",
            "focus": ("关注MA20/MA60方向、多指数是否同步修复；"
                      "中期趋势确认需要时间和回踩验证。"),
            "risk_upgrade": "MA60失守且空头排列扩散",
            "risk_relief": "多指数站上MA20 + 成交量持续配合",
        },
    }

    # ---- 历史统计（仅样本充足时） ----
    stat_note = None
    if hist_stats and not hist_stats.get("insufficient") and hist_stats.get("count", 0) >= 10:
        stat_note = {
            "sample": hist_stats["count"],
            "r5_avg": hist_stats.get("r5_avg"),
            "r10_avg": hist_stats.get("r10_avg"),
            "r20_avg": hist_stats.get("r20_avg"),
            "mae20_avg": hist_stats.get("mae20_avg"),
            "scope": "样本外历史统计，非未来概率预测",
        }
    else:
        stat_note = {"insufficient": True,
                     "reason": "历史相似样本不足10例，不展示统计结论"}

    return {
        "insufficient": False,
        "date": ev.get("date"),
        "stage": ev.get("stage_name"),
        "close": round(close, 2),
        "support_resistance": sr,
        "scenarios": [scenario_a, scenario_b, scenario_c],
        "windows": windows,
        "hist_stat": stat_note,
        "disclaimer": ("条件式情景推演，不是涨跌预测。任何情景都需后续数据验证；"
                       "成交额与板块历史缺失，量价与板块领先性未纳入情景。"),
    }


def build_market_scenarios(cycle_report, backtest_report):
    """为六个指数分别生成情景，并汇总市场层面。"""
    bt = backtest_report.get("indices", {})
    stage_to_pattern = {
        "S2": "T3_超买衰减", "S3": "T2_破位下行", "S4": "D1_恐慌急跌",
        "S5": "B1_超卖底背离", "S6": "B3_趋势修复",
    }
    out = {}
    for code, d in cycle_report.get("indices", {}).items():
        ev = d.get("evidence") or {}
        stage_code = (ev.get("stage_code") or "").upper()
        pat = stage_to_pattern.get(stage_code)
        hist = None
        if pat and code in bt:
            hist = bt[code]["patterns"].get(pat, {}).get("oos")
        # 用 cycle.json 中的指标快照重建最后一根指标值给支撑阻力用
        ind_last = {}
        kf = ev.get("key_facts") or {}
        # cycle.json 未保存完整指标，用 evidence 的 close 与斜率信息近似支撑位
        # 真正均线值从 stage_series_tail 无法取，故在 run_scenario 中补传
        out[code] = {"name": d.get("name", code), "scenario": None,
                     "_stage_code": stage_code, "_hist": hist, "_ev": ev}
    return out
