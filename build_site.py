"""构建统一网站数据：把所有模块数据整合成前端共用的单一快照。

输出 web/site_data.js，包含：
- meta：数据时间、来源健康、免责声明
- overview：风险等级、评分分项、诊断文本、指数最新状态
- indices：六大指数的图表序列（保留最近 CHART_DAYS 个交易日）与指标序列
- sectors：申万一级行业快照与板块历史
- stocks：个股态势
- alerts：预警历史
- backtest：回测与校准结论摘要
- quality：数据源状态与质量问题

所有数值来自真实抓取的数据，缺失字段保留 null，不填估算值。
"""

import datetime as dt

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR
from escape_top_bottom import build_features
from src import indicators, storage

CHART_DAYS = 250  # 约一年交易日，足够画日K与均线


def _round(v, digits=4):
    if v is None:
        return None
    try:
        f = float(v)
        if f != f:  # NaN
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def _series(rows, ind, sigs, feats):
    """生成图表序列：日期、OHLC、成交量、均线、各指标、信号标记。"""
    start = max(0, len(rows) - CHART_DAYS)
    out = []
    for i in range(start, len(rows)):
        r, x, s, f = rows[i], ind[i], sigs[i], feats[i]
        out.append({
            "d": r["date"],
            "o": _round(r["open"], 2), "c": _round(r["close"], 2),
            "h": _round(r["high"], 2), "l": _round(r["low"], 2),
            "v": _round(r["volume"], 0), "a": _round(r["amount"], 0),
            "pct": _round(r["pct_change"], 2),
            "ma5": _round(x["ma5"], 2), "ma10": _round(x["ma10"], 2),
            "ma20": _round(x["ma20"], 2), "ma60": _round(x["ma60"], 2),
            "ma120": _round(x["ma120"], 2), "ma250": _round(x["ma250"], 2),
            "dif": _round(x["dif"]), "dea": _round(x["dea"]),
            "hist": _round(x["macd_hist"]),
            "rsi6": _round(x["rsi6"], 2), "rsi12": _round(x["rsi12"], 2),
            "k": _round(x["k"], 2), "kd": _round(x["d"], 2), "j": _round(x["j"], 2),
            "bu": _round(x["boll_upper"], 2), "bm": _round(x["boll_mid"], 2),
            "bl": _round(x["boll_lower"], 2),
            "atr": _round(x["atr"], 2), "atrp": _round(x["atr_pct"], 2),
            "pos": f.get("pos60"),
            "sig": [k for k, v in s.items() if v],
        })
    return out


def build():
    site = {
        "meta": {
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "chart_days": CHART_DAYS,
            "disclaimer": ("本网站基于公开行情数据的量化统计与规则判断，仅供个人市场监测参考，"
                           "不构成投资建议，不自动交易。市场有风险，投资需谨慎；过往表现不预示未来收益。"),
            # 盘中与收盘确认信号分离（任务书第九条第4点）
            "signal_status": {
                "quote": {
                    "label": "行情快照",
                    "may_be_intraday": True,
                    "note": ("行情快照在盘中每15–30分钟刷新，盘中价格是临时的、收盘前可能变化；"
                             "快照页面的'数据截止'日期是交易日，不代表当时是收盘价。"),
                },
                "confirmed": {
                    "label": "收盘确认信号",
                    "may_be_intraday": False,
                    "note": ("技术指标、六阶段周期、顶部/底部评分、预警历史、回测、相似案例、"
                             "板块领先性，全部只在收盘后全量计算一次，使用收盘确认数据；"
                             "盘中刷新不会重算这些信号，因此它们不会因盘中波动而闪烁。"),
                },
                "rule": ("盘中只看行情快照与已确认的收盘信号，不把盘中临时价格当作新信号；"
                         "新信号以收盘后全量更新为准。"),
            },
        },
        "indices": {},
        "overview": {},
    }

    # ---- 指数、指标、信号 ----
    for index in INDICES:
        code = index["code"]
        rows = storage.read_csv(INDICES_DIR / (code + ".csv"))
        if not rows:
            continue
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        feats = build_features(rows, ind, sigs)
        last, x, s = rows[-1], ind[-1], sigs[-1]

        def ret(n):
            if len(rows) <= n:
                return None
            base = rows[-1 - n]["close"]
            return _round((last["close"] / base - 1) * 100, 2) if base else None

        site["indices"][code] = {
            "code": code, "name": index["name"], "short": index["short"],
            "type": index["type"],
            "last": {"date": last["date"], "open": _round(last["open"], 2),
                     "high": _round(last["high"], 2), "low": _round(last["low"], 2),
                     "close": _round(last["close"], 2), "volume": _round(last["volume"], 0),
                     "amount": _round(last["amount"], 0), "pct": _round(last["pct_change"], 2)},
            "returns": {"d5": ret(5), "d10": ret(10), "d20": ret(20), "d60": ret(60)},
            "indicators": {k: _round(x[k], 4) for k in x if k != "date"},
            "signals": [k for k, v in s.items() if v],
            "signal_info": {k: {"name": v[0], "explain": v[1], "class": v[2]}
                            for k, v in indicators.SIGNAL_INFO.items()},
            "history_rows": len(rows),
            "series": _series(rows, ind, sigs, feats),
        }

    # ---- 预警（从 JSON 元数据读取，JS 快照仅供旧页面使用） ----
    hist = storage.read_json(META_DIR / "alert_history.json", [])
    site["overview"]["alert"] = hist[-1] if hist else None
    site["overview"]["history"] = [
        {"date": h.get("data_date"), "score": h.get("overall", {}).get("score"),
         "level": h.get("overall", {}).get("level"), "name": h.get("overall", {}).get("name"),
         "score_parts": h.get("score_parts"),
         "scenarios": [sc.get("title") for sc in h.get("board_scenarios", [])]}
        for h in hist
    ]
    diag = META_DIR / "daily_diagnosis.txt"
    site["overview"]["diagnosis"] = diag.read_text(encoding="utf-8") if diag.exists() else ""

    # ---- 板块 ----
    board_snap = storage.read_json(META_DIR / "board_history.json", {})
    site["sectors"] = {
        "date": board_snap.get("date"),
        "generated_at": board_snap.get("generated_at"),
        "boards": board_snap.get("boards", []),
        "taxonomy": "申万一级行业（31个）",
        "note": ("主力净额按单笔成交金额分档统计，不等于真实资金净流入；"
                 "板块涨跌家数为申万一级行业成分股汇总。"),
    }
    # 板块历史（多日快照）
    board_files = sorted((META_DIR.parent / "boards").glob("*.json"))
    site["sectors"]["history"] = [
        {"date": p.stem, "boards": storage.read_json(p, {}).get("boards", [])}
        for p in board_files[-30:]
    ]

    # ---- 个股 ----
    site["stocks"] = storage.read_json(META_DIR / "stocks.json", {})

    # ---- 市场周期与拐点（第二阶段新增） ----
    cycle = storage.read_json(META_DIR / "cycle.json", {})
    site["cycle"] = {
        "generated_at": cycle.get("generated_at"),
        "market": cycle.get("market", {}),
        "indices": cycle.get("indices", {}),
        "method": cycle.get("method", {}),
    }

    # ---- 第二阶段第二批次：情景 / 回测 / 相似案例 / 板块领先 ----
    cbt = storage.read_json(META_DIR / "cycle_backtest.json", {})
    site["cycle_backtest"] = {
        "generated_at": cbt.get("generated_at"),
        "method": cbt.get("method", {}),
        "patterns": cbt.get("patterns", {}),
        "indices": cbt.get("indices", {}),
        "market_sample_counts": cbt.get("market_sample_counts", {}),
    }
    site["scenario"] = storage.read_json(META_DIR / "scenario.json", {})
    site["similar"] = storage.read_json(META_DIR / "similar_cases.json", {})
    site["sector_lead"] = storage.read_json(META_DIR / "sector_leadership.json", {})

    # ---- 数据源健康 ----
    health = storage.read_json(META_DIR / "source_health.json", {})
    site["quality"] = {
        "overall_status": health.get("overall_status"),
        "generated_at": health.get("generated_at"),
        "source_notes": health.get("checks", {}),
        "indices": {code: {
                        "quality": health.get("indices", {}).get(code, {}).get("quality", {}),
                        "cross_validation": health.get("indices", {}).get(code, {}).get("cross_validation", {}),
                        "history_source": health.get("indices", {}).get(code, {}).get("history_source") or "见 source_health.json",
                    }
                    for code in site["indices"]},
    }

    # ---- 回测与校准摘要 ----
    bt = storage.read_json(META_DIR / "backtest_2025_2026.json", {})
    cal = storage.read_json(META_DIR / "alert_calibration.json", {})
    esc = storage.read_json(META_DIR / "escape_top_bottom.json", {})
    site["research"] = {
        "backtest_summary": {
            "generated_at": bt.get("generated_at"),
            "indices": {code: {"name": v.get("name"), "events": len(v.get("events", []))}
                        for code, v in bt.get("indices", {}).items()},
        },
        "calibration_summary": {
            "generated_at": cal.get("generated_at"),
            "note": "预警窗口收窄到5—10个交易日后，只有高位区超买/顶背离仍能有效提示逃顶。",
        },
        "escape_summary": {
            "generated_at": esc.get("generated_at"),
            "note": ("顶部分超买顶与反弹失败顶；底部区MACD金叉统计上不是买点，"
                     "站回MA20且MA20转上略稳健。"),
        },
    }

    site_dir = WEB_DIR / "site"
    site_dir.mkdir(parents=True, exist_ok=True)
    storage.write_snapshot(site, site_dir / "site_data.js")
    # 把验证报告一并收拢到站点目录，保证本地预览与云端部署路径一致
    import shutil
    for name in ("backtest_report.html", "escape_top_bottom_report.html", "alert_calibration.html"):
        src = WEB_DIR / name
        if src.exists():
            shutil.copyfile(src, site_dir / name)
    size = (site_dir / "site_data.js").stat().st_size
    print(f"网站数据已生成：{size} 字节，六大指数，每个指数 {CHART_DAYS} 日图表序列")
    print(f"站点目录：{site_dir}")
    return site


if __name__ == "__main__":
    build()
