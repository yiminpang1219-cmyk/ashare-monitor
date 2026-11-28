"""刷新个股态势：python run_stocks.py

读取根目录 watchlist.json（用户维护，≤10支），抓取真实历史并计算态势，
写入 data/meta/stocks.json 与 web/stocks_snapshot.js。
"""

import datetime as dt
import sys

from config import INDICES_DIR, META_DIR, ROOT, WEB_DIR
from src import storage
from src.http_client import HttpClient
from src.stocks import (
    MAX_STOCKS, analyze_stock, benchmark_returns,
    fetch_stock_history, fetch_stock_name,
)


def main(argv=None):
    watch = storage.read_json(ROOT / "watchlist.json", {})
    stocks = watch.get("stocks", [])[:MAX_STOCKS]
    if not stocks:
        print("watchlist.json 中没有股票，未生成个股态势。")
        return 0

    client = HttpClient()
    hs300 = storage.read_csv(INDICES_DIR / "000300.csv")
    if not hs300:
        raise RuntimeError("沪深300历史数据缺失，无法计算个股相对强弱")
    b5, b20 = benchmark_returns(hs300)

    out = []
    errors = []
    for item in stocks:
        code = str(item.get("code", "")).strip()
        if not code.isdigit() or len(code) != 6:
            errors.append(f"{code or '(空)'}：代码不是6位数字")
            continue
        try:
            rows, adjustment, source, _ = fetch_stock_history(client, code)
            name = item.get("name") or fetch_stock_name(client, code)
            out.append(analyze_stock(code, rows, adjustment, source, name,
                                     item.get("sector", ""), b5, b20))
            print(f"[OK] {code} {name or ''} {source} {len(rows)}根")
        except Exception as exc:  # noqa: BLE001 - 单支失败不影响其他股票
            errors.append(f"{code}: {type(exc).__name__}: {exc}")
            print(f"[FAIL] {code} {type(exc).__name__}: {exc}")

    report = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "benchmark": "沪深300", "benchmark_5d": b5, "benchmark_20d": b20,
        "max_stocks": MAX_STOCKS, "count": len(out),
        "stocks": out, "errors": errors,
        "note": ("个股使用腾讯前复权，新浪备份为不复权；名称来自腾讯快照。"
                 "相对强弱以沪深300为基准，不含板块内部相对位置。"
                 "所有内容为态势描述，不构成买卖建议。"),
    }
    storage.write_json(report, META_DIR / "stocks.json")
    storage.write_snapshot(report, WEB_DIR / "stocks_snapshot.js")
    print(f"已分析 {len(out)} 支，失败 {len(errors)} 支。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
