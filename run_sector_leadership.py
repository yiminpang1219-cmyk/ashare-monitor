"""运行板块领先性横截面分析：python run_sector_leadership.py

同时把当日快照追加到 data/meta/board_history_archive.json，
逐日累积后未来可做真正的板块领先性历史验证。
"""

import datetime as dt

from config import META_DIR
from src import sector_leadership, storage


def main():
    bh = storage.read_json(META_DIR / "board_history.json", {})
    boards = bh.get("boards", [])
    cycle = storage.read_json(META_DIR / "cycle.json", {})
    market = cycle.get("market", {})
    stage = market.get("stage_code") or market.get("stage") or ""

    res = sector_leadership.analyze(boards, stage)
    res["generated_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    res["confirmation"] = "snapshot_based"
    res["confirmation_note"] = ("板块排名基于当日快照；若快照来自盘中，排名为临时值，"
                                "收盘后全量更新才算确认。")
    res["date"] = bh.get("date")
    res["market_stage"] = market.get("stage_name")
    storage.write_json(res, META_DIR / "sector_leadership.json")

    # 累积每日快照（按日期去重）
    archive = storage.read_json(META_DIR / "board_history_archive.json", {})
    snaps = archive.get("snapshots", [])
    date = bh.get("date")
    if date and not any(s.get("date") == date for s in snaps):
        snaps.append({"date": date, "boards": boards})
        snaps = snaps[-500:]
        storage.write_json({"snapshots": snaps}, META_DIR / "board_history_archive.json")
        print(f"[累积] 已记录 {date} 板块快照，累计 {len(snaps)} 天")
    else:
        print(f"[累积] {date} 快照已存在，跳过")

    print(f"\n市场阶段：{res.get('market_stage')}")
    print(f"上涨板块：{res['breadth']['up']}/{res['breadth']['total']} ({res['breadth']['up_ratio']}%)")
    print("领先止跌榜：", [x["name"] for x in res.get("rebound_leaders", [])[:5]])
    print("趋势修复榜：", [x["name"] for x in res.get("repair_leaders", [])[:5]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
