"""运行历史状态匹配回测：python run_cycle_backtest.py

生成 data/meta/cycle_backtest.json（分阶段回测报告）
   + data/meta/similar_cases.json（历史相似行情案例库）
"""

import datetime as dt

from config import INDICES, INDICES_DIR, META_DIR
from src import cycle_backtest, indicators, storage


def main():
    data = {}
    for idx in INDICES:
        code = idx["code"]
        rows = storage.read_csv(INDICES_DIR / f"{code}.csv")
        if len(rows) < 80:
            print(f"[跳过] {code} 历史不足")
            continue
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        data[code] = {"name": idx["short"], "rows": rows, "ind": ind, "sigs": sigs}
        print(f"[载入] {code} {idx['short']} {len(rows)}根")

    if not data:
        print("无可用指数数据")
        return 0

    report = cycle_backtest.run(data)
    report["generated_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    report["confirmation"] = "close_confirmed"
    report["confirmation_note"] = "回测使用历史收盘数据，与盘中行情无关。"
    storage.write_json(report, META_DIR / "cycle_backtest.json")

    # 相似案例库：以每个指数当前状态为查询点，按 pos60/rsi6 距离找历史相似日
    similar = {
        "generated_at": report["generated_at"],
        "confirmation": "close_confirmed",
        "confirmation_note": "相似案例匹配使用历史收盘数据，盘中不影响结果。",
        "method": {
            "description": ("用信号当日的 60日区间位置 + RSI6 两个可追溯特征做相似匹配；"
                            "匹配案例限定在样本外(2014-2024)，统计后续5/10/20日表现。"
                            "相似是技术状态近似，不是精确历史重现；成交额缺失使量价项无法纳入。"),
            "features": ["pos60", "rsi6"], "top_n": 8,
        },
        "queries": {},
    }
    from src import cycle_backtest as cb
    for code, d in data.items():
        feats = cb.build_features(d["rows"], d["ind"], d["sigs"])
        cur = feats[-1]
        if not cb._valid(cur["pos60"]) or not cb._valid(cur["rsi6"]):
            continue
        pool = [f for f in feats[:-1]
                if cb._bucket(f["date"]) == "oos"
                and cb._valid(f["pos60"]) and cb._valid(f["rsi6"])
                and f["i"] >= 60]
        for f in pool:
            f["_dist"] = (abs(f["pos60"] - cur["pos60"]) / 20.0
                          + abs(f["rsi6"] - cur["rsi6"]) / 15.0)
        pool.sort(key=lambda x: x["_dist"])
        picked = []
        for f in pool[:8]:
            c = {"date": f["date"], "pos60": round(f["pos60"], 1),
                 "rsi6": round(f["rsi6"], 1),
                 "similarity_dist": round(f["_dist"], 2)}
            c.update(cb._window_stats(d["rows"], f["i"]))
            picked.append(c)
        similar["queries"][code] = {
            "name": d["name"],
            "current": {"date": cur["date"], "pos60": round(cur["pos60"], 1),
                        "rsi6": round(cur["rsi6"], 1)},
            "pool_size": len(pool),
            "insufficient": len(pool) < cb.MIN_SAMPLES,
            "cases": picked,
        }
        print(f"[相似] {code} 候选池={len(pool)} 取{len(picked)}例")

    storage.write_json(similar, META_DIR / "similar_cases.json")
    print(f"\n回测报告: cycle_backtest.json  相似案例: similar_cases.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
