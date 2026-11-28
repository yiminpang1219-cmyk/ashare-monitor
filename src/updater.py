"""更新主流程：抓取 → 合并 → 质量检查 → 交叉验证 → 落盘 → 生成网页快照。

运行方式：
    python run_update.py              # 收盘全量更新
    python run_update.py --mode intraday  # 盘中轻量刷新（只更新快照，不写历史）

只用真实抓取的数据。任何源失败都会写进 source_health.json，前端必须显示。
"""

import argparse
import datetime as dt
import json
import time

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR, ensure_dirs
from src import quality, sources, storage
from src.http_client import HttpClient


def _now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _brief_error(exc):
    return f"{type(exc).__name__}: {exc}"[:400]


def _pct(rows, days):
    """从真实收盘价计算区间涨跌幅，不修改历史记录本身。"""
    if len(rows) <= days:
        return None
    base = rows[-1 - days].get("close")
    cur = rows[-1].get("close")
    if not base or not cur:
        return None
    return round((cur / base - 1) * 100, 4)


def _history(client, index, availability):
    """按优先级尝试历史源；某源本轮首次失败后不再重复尝试。"""
    attempts = []
    for name, fn in (
        ("eastmoney_history", sources.fetch_eastmoney_history),
        ("sina_history", sources.fetch_sina_history),
        ("tencent_history", sources.fetch_tencent_history),
    ):
        if availability.get(name) is False:
            attempts.append({"source": name, "status": "skipped", "detail": "本轮该源已失败，跳过"})
            continue
        started = time.time()
        try:
            rows, meta = fn(client, index)
            if not rows:
                raise RuntimeError("解析结果为空")
            availability[name] = True
            attempts.append({
                "source": name,
                "status": "ok",
                "rows": len(rows),
                "elapsed_sec": round(time.time() - started, 2),
                "meta": meta,
            })
            return rows, name, attempts
        except Exception as exc:  # noqa: BLE001 - 逐源隔离
            availability[name] = False
            attempts.append({
                "source": name,
                "status": "error",
                "detail": _brief_error(exc),
                "elapsed_sec": round(time.time() - started, 2),
            })
    return [], None, attempts


def run(mode="full"):
    ensure_dirs()
    client = HttpClient(timeout=30, retries=2, pause=0.6)
    started_at = _now()
    availability = {}
    quotes, quote_errors = sources.fetch_all_quotes(client, INDICES)

    index_summaries = []
    index_health = {}
    history_attempts = {}
    any_error = False

    for index in INDICES:
        code = index["code"]
        path = INDICES_DIR / f"{code}.csv"
        existing = storage.read_csv(path)

        if mode == "intraday":
            rows = existing
            primary = existing[-1].get("source") if existing else None
            attempts = [{"source": "intraday", "status": "reuse_local_history"}]
        else:
            fetched, primary, attempts = _history(client, index, availability)
            history_attempts[code] = attempts
            if fetched:
                rows = storage.merge_rows(existing, fetched)
                storage.write_csv_atomic(rows, path)
            else:
                rows = existing  # 抓取全失败时保留上次有效数据，绝不伪造
                any_error = True

        qc = quality.check_history(rows)
        if not qc["ok"]:
            any_error = True
        cross = quality.cross_validate(rows, quotes, index)
        if not cross["ok"]:
            any_error = True

        latest = rows[-1] if rows else {}
        summary = {
            "code": code,
            "name": index["name"],
            "short": index["short"],
            "last": {
                "date": latest.get("date"),
                "open": latest.get("open"),
                "high": latest.get("high"),
                "low": latest.get("low"),
                "close": latest.get("close"),
                "volume": latest.get("volume"),
                "amount": latest.get("amount"),
                "pct_change": _pct(rows, 1),
            },
            "returns_pct": {
                "d5": _pct(rows, 5),
                "d10": _pct(rows, 10),
                "d20": _pct(rows, 20),
            },
            "history_source": primary,
            "rows": len(rows),
            "quality_ok": qc["ok"],
            "quality_errors": qc["errors"],
            "quality_warnings": qc["warnings"],
            "cross_validation": cross,
        }
        index_summaries.append(summary)
        index_health[code] = {
            "history_source": primary,
            "history_attempts": attempts,
            "quality": qc,
            "cross_validation": cross,
            "last_date": latest.get("date"),
        }
        print(f"[{code}] {index['short']:<8} 源={str(primary):<20} 行数={len(rows):<5} "
              f"最新={latest.get('date')} 质量={'OK' if qc['ok'] else 'ERROR'} "
              f"交叉验证={'OK' if cross['ok'] else 'FAIL'}")

    # 三源一致性汇总：快照之间两两比较，避免"和历史比"单点依赖
    quote_consistency = {}
    for index in INDICES:
        code = index["code"]
        prices = {}
        for source, payload in quotes.items():
            q = payload.get(code) or payload.get(index["tencent"])
            if q and isinstance(q.get("price"), (int, float)):
                prices[source] = round(q["price"], 4)
        values = list(prices.values())
        quote_consistency[code] = {
            "prices": prices,
            "spread_pct": round((max(values) - min(values)) / min(values) * 100, 4)
            if len(values) >= 2 else None,
            "sources_count": len(values),
        }

    latest_dates = [s["last"]["date"] for s in index_summaries if s["last"]["date"]]
    trading_date = max(latest_dates) if latest_dates else None
    today = dt.date.today().isoformat()
    if trading_date and trading_date < today and dt.date.today().weekday() < 5:
        note = (f"最新数据为 {trading_date}，今日（{today}，工作日）尚未见新数据；"
                "可能尚未收盘或数据源延迟，页面显示的不是实时行情。")
    else:
        note = f"数据截止 {trading_date or '未知'}，页面显示的不是实时行情。"

    health = {
        "generated_at": started_at,
        "mode": mode,
        "overall_status": "error" if any_error else "ok",
        "checks": {
            "quote_sources": {
                name: {"status": "ok" if not err and quotes.get(name) else "error",
                       "detail": err or f"返回 {len(quotes.get(name, {}))} 个指数"}
                for name, err in quote_errors.items()
            } | {
                name: {"status": "ok", "detail": f"返回 {len(payload)} 个指数"}
                for name, payload in quotes.items() if name not in quote_errors
            },
            "history_sources": history_attempts,
            "quote_consistency": quote_consistency,
        },
        "indices": index_health,
        "ssl_compat_used": client.ssl_compat_used,
        "notes": [note],
    }
    storage.write_json(health, META_DIR / "source_health.json")

    log_path = META_DIR / "update_log.json"
    logs = storage.read_json(log_path) if log_path.exists() else []
    logs.append({
        "started_at": started_at,
        "finished_at": _now(),
        "mode": mode,
        "status": health["overall_status"],
        "trading_date": trading_date,
        "index_count": len(index_summaries),
    })
    storage.write_json(logs[-100:], log_path)

    snapshot = {
        "generated_at": started_at,
        "mode": mode,
        "trading_date": trading_date,
        "data_status": health["overall_status"],
        "note": note,
        "indices": index_summaries,
        "quote_consistency": quote_consistency,
        "source_notes": {
            "eastmoney_history": "主源，含成交额；不可用时自动降级到新浪/腾讯（无成交额）",
            "sina_history": "备份源，提供 OHLCV，成交额字段为空",
            "tencent_history": "备份源，提供 OHLCV，成交额字段为空",
        },
    }
    storage.write_snapshot(snapshot, WEB_DIR / "snapshot.js")

    print(f"\n完成：状态={health['overall_status']} 数据日期={trading_date} 快照={WEB_DIR / 'snapshot.js'}")
    return health


def main():
    parser = argparse.ArgumentParser(description="A 股指数数据更新")
    parser.add_argument("--mode", choices=["full", "intraday"], default="full")
    args = parser.parse_args()
    health = run(args.mode)
    return 0 if health["overall_status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
