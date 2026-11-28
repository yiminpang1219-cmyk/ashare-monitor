"""把第三步指标与信号计算结果落盘，并生成网页快照。"""

import datetime as dt
import json

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR, ensure_dirs
from src import indicators, storage


def _fmt(v, digits=6):
    if v is None:
        return ""
    return round(float(v), digits)


def run():
    ensure_dirs()
    indicator_dir = INDICES_DIR.parent / "indicators"
    indicator_dir.mkdir(parents=True, exist_ok=True)

    snapshot = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "indices": {},
        "signal_info": {k: {"name": v[0], "explain": v[1], "class": v[2]}
                        for k, v in indicators.SIGNAL_INFO.items()},
    }

    for index in INDICES:
        rows = storage.read_csv(INDICES_DIR / f"{index['code']}.csv")
        if not rows:
            continue
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        keys = [k for k in ind[0].keys() if k != "date"]
        fields = ["date"] + keys + ["signal_count", "signals"]
        out = []
        for i, item in enumerate(ind):
            row = {"date": item["date"]}
            for key in keys:
                row[key] = _fmt(item[key])
            active = [k for k, v in sigs[i].items() if v]
            row["signal_count"] = len(active)
            row["signals"] = "|".join(active)
            out.append(row)
        storage.write_csv_atomic(out, indicator_dir / f"{index['code']}.csv", fieldnames=fields)

        last_i = len(rows) - 1
        snapshot["indices"][index["code"]] = {
            "short": index["short"],
            "last_date": rows[last_i]["date"],
            "latest_indicators": {k: _fmt(ind[last_i][k], 4) for k in keys},
            "active_signals": [k for k, v in sigs[last_i].items() if v],
            "recent_signals": [
                {"date": rows[i]["date"],
                 "signals": [k for k, v in sigs[i].items() if v]}
                for i in range(max(0, last_i - 20), last_i + 1)
                if any(sigs[i].values())
            ],
        }
        print(f"[{index['code']}] {index['short']:<8} 指标行={len(out)} "
              f"最新信号={len(snapshot['indices'][index['code']]['active_signals'])}")

    storage.write_snapshot(snapshot, WEB_DIR / "indicators.js")
    storage.write_json(snapshot, META_DIR / "indicators_latest.json")
    print("指标计算完成")


if __name__ == "__main__":
    run()
