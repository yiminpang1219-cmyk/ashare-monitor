"""运行市场周期与拐点模型：python run_cycle.py

读取六大指数历史，计算六阶段状态与顶部/底部双评分，
输出 data/meta/cycle.json 供首页诊断卡片使用。
"""

import datetime as dt

from config import INDICES, INDICES_DIR, META_DIR
from src import cycle_model, indicators, storage


def main():
    per_index = {}
    dates = {}
    for idx in INDICES:
        code = idx["code"]
        path = INDICES_DIR / f"{code}.csv"
        rows = storage.read_csv(path)
        if len(rows) < 60:
            print(f"[跳过] {code} 历史不足（{len(rows)}根）")
            continue
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        res = cycle_model.analyze_index(rows, ind, sigs)
        per_index[code] = res
        ev = res.get("evidence") or {}
        print(f"[{code}] {idx['short']:<8} 阶段={ev.get('stage_name', '?'):<12} "
              f"顶分={ev.get('top_score', '?')} 底分={ev.get('bottom_score', '?')}")
        dates[code] = ev.get("date")

    if not per_index:
        print("没有可用指数数据，未生成周期报告。")
        return 0

    market = cycle_model.aggregate_market(per_index)

    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "market": market,
        "indices": {
            code: {
                "name": next((i["short"] for i in INDICES if i["code"] == code), code),
                "evidence": res.get("evidence"),
                "credibility": res.get("credibility"),
                "stage_series_tail": [
                    {"date": d, "stage": s, "top": t, "bottom": b}
                    for d, s, t, b in zip(res["dates"][-60:], res["stages"][-60:],
                                          res["top_scores"][-60:], res["bottom_scores"][-60:])
                ],
            }
            for code, res in per_index.items()
        },
        "method": {
            "stages": cycle_model.STAGES,
            "confirmation": "close_confirmed",
            "confirmation_note": ("本报告的阶段与评分只用收盘数据计算，盘中刷新不会重算；"
                                  "盘中价格临时波动不构成新信号。"),
            "note": ("六阶段为技术状态判定，非涨跌预测；顶部风险分与底部机会分独立计算；"
                     "成交额缺失时量价项不计入并降低可信度；超卖不等于底部，金叉不等于买点。"),
        },
    }

    storage.write_json(report, META_DIR / "cycle.json")
    print(f"\n市场阶段：{market.get('stage_name')}  "
          f"顶部风险{market.get('top_score')}  底部机会{market.get('bottom_score')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
