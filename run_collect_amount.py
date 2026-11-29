"""运行成交额采集：python run_collect_amount.py

通常在收盘后（UTC 08 之后）运行。非交易日快照仍返回上一交易日数值，
因此本脚本用指数CSV最后一个交易日的日期作为入库日期，避免把快照日期写错。
"""

import datetime as dt

from config import INDICES_DIR, META_DIR
from src import amount_collector, storage


def main():
    # 以上证指数最后一个交易日期为准
    rows = storage.read_csv(INDICES_DIR / "000001.csv")
    if not rows:
        print("无指数数据，跳过")
        return 0
    date = rows[-1]["date"]

    parsed = amount_collector.collect()
    if not parsed:
        print("腾讯快照未返回可用指数成交额")
        return 1

    ok = {c: r for c, r in parsed.items() if r.get("check") == "ok"}
    bad = {c: r for c, r in parsed.items() if r.get("check") != "ok"}
    print(f"解析到 {len(parsed)} 个指数，交叉校验通过 {len(ok)}，不一致 {len(bad)}")
    for code, r in bad.items():
        print(f"  [丢弃] {code} 字段差异 {r.get('diff_pct')}%")

    store, backfilled = amount_collector.update_store(ok, date)
    print(f"已入库日期 {date}，回填CSV: {backfilled or '无（当日amount已有值）'}")
    print(f"累计记录交易日数: {len(store['by_date'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
