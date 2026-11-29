"""运行三窗口情景分析：python run_scenario.py

读取 cycle.json 的当前阶段 + 真实均线值 + cycle_backtest 的历史统计，
生成 data/meta/scenario.json。
"""

import datetime as dt

from config import INDICES, INDICES_DIR, META_DIR
from src import indicators, scenario, storage


def main():
    cycle = storage.read_json(META_DIR / "cycle.json", {})
    bt = storage.read_json(META_DIR / "cycle_backtest.json", {})

    stage_to_pattern = {
        "S2": "T3_超买衰减", "S3": "T2_破位下行", "S4": "D1_恐慌急跌",
        "S5": "B1_超卖底背离", "S6": "B3_趋势修复",
    }

    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "purpose": ("未来1-5/5-10/10-20交易日条件式情景推演，不预测涨跌；"
                    "历史统计仅在样本充足时展示并注明样本量。"),
        "confirmation": "close_confirmed",
        "confirmation_note": "情景基于收盘确认的技术状态生成，盘中刷新不重算。",
        "indices": {},
    }

    for idx in INDICES:
        code = idx["code"]
        d = cycle.get("indices", {}).get(code)
        if not d:
            continue
        ev = d.get("evidence") or {}
        rows = storage.read_csv(INDICES_DIR / f"{code}.csv")
        if not rows:
            continue
        ind_last = indicators.compute(rows)[-1]
        stage_code = str(ev.get("stage_code") or ev.get("stage") or "").upper()
        pat = stage_to_pattern.get(stage_code)
        hist = None
        if pat and code in bt.get("indices", {}):
            hist = bt["indices"][code]["patterns"].get(pat, {}).get("oos")

        sc = scenario.build_scenarios(ev, ind_last, hist)
        report["indices"][code] = {
            "name": idx["short"],
            "stage_code": stage_code,
            "pattern": pat,
            "scenario": sc,
        }
        if not sc.get("insufficient"):
            print(f"[{code}] {idx['short']:<8} {sc['stage']:<12} "
                  f"支撑={[x['value'] for x in sc['support_resistance']['support']]} "
                  f"阻力={[x['value'] for x in sc['support_resistance']['resistance']]}")
        else:
            print(f"[{code}] {idx['short']} 信号不足：{sc.get('reason')}")

    storage.write_json(report, META_DIR / "scenario.json")
    print("\n已生成 scenario.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
