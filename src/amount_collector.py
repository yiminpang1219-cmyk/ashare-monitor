"""成交额从今累积采集器。

背景：历史成交额无法补齐（东财被拒、新浪/腾讯历史只有OHLCV）。
腾讯实时快照 qt.gtimg.cn 提供当日成交额：
  字段[35] 形如 "价格/成交量/成交额(元)"
  字段[37] 为成交额(万元)
本模块每日抓取并交叉校验两个字段，一致才入库，避免脏数据。

入库：
  data/meta/amount_history.json  -> {date: {code: {amount, source, check}}}
  并回填指数CSV当日 amount 列（只补空值，不覆盖已有值）。
"""

import re

from config import INDICES, INDICES_DIR, META_DIR
from src import storage
from src.http_client import HttpClient

SNAPSHOT_URL = "https://qt.gtimg.cn/q="
TOLERANCE = 0.01  # 两个字段换算成交额允许的相对误差


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_snapshot(text):
    """解析腾讯快照，返回 {code: {amount, vol, check, raw}}。

    只取配置中的六大指数，其他返回项忽略。
    """
    symbol_to_code = {}
    for idx in INDICES:
        t = idx.get("tencent")
        if t:
            symbol_to_code[t.lower()] = idx["code"]

    out = {}
    for line in text.strip().split(";"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        left, _, payload = line.partition("=")
        sym = left.replace("v_", "").strip().lower()
        code = symbol_to_code.get(sym)
        if not code:
            continue
        parts = payload.strip('"').split("~")
        if len(parts) < 38:
            continue
        raw35 = parts[35]
        seg35 = raw35.split("/")
        amt_yuan = _num(seg35[2]) if len(seg35) >= 3 else None
        amt_wan = _num(parts[37])
        if amt_yuan is None or amt_wan is None:
            continue
        amt_from_wan = amt_wan * 10000
        if amt_from_wan <= 0:
            continue
        diff = abs(amt_yuan - amt_from_wan) / amt_from_wan
        out[code] = {
            "amount": round(amt_from_wan, 2),
            "amount_yuan": round(amt_yuan, 2),
            "volume": _num(seg35[1]) if len(seg35) >= 2 else None,
            "check": "ok" if diff <= TOLERANCE else "mismatch",
            "diff_pct": round(diff * 100, 4),
            "symbol": sym,
        }
    return out


def collect(client=None):
    """抓取当日成交额，返回 (records, report)。"""
    client = client or HttpClient(timeout=15, retries=2, pause=0.2)
    codes = [i["tencent"] for i in INDICES if i.get("tencent")]
    text = client.get_text(SNAPSHOT_URL + ",".join(codes), source="tencent_amount")
    parsed = parse_snapshot(text)
    return parsed


def update_store(parsed, date):
    """把当日成交额写入 amount_history.json 并回填指数CSV。

    返回 (store, backfilled_codes)。
    """
    store = storage.read_json(META_DIR / "amount_history.json", {})
    store.setdefault("by_date", {})
    store.setdefault("method", (
        "腾讯实时快照 qt.gtimg.cn 字段[35]第三段(元)与字段[37](万元)交叉校验，"
        "相对误差≤1%才入库。历史成交额无法补齐，本库从建立之日起累积。"
    ))
    day = store["by_date"].setdefault(date, {})
    backfilled = []
    for code, rec in parsed.items():
        if rec.get("check") != "ok":
            continue
        day[code] = {
            "amount": rec["amount"],
            "source": "tencent_snapshot",
            "check": rec["check"],
            "diff_pct": rec["diff_pct"],
        }
        # 回填 CSV 当日 amount（只补空值）
        path = INDICES_DIR / f"{code}.csv"
        rows = storage.read_csv(path)
        changed = False
        for r in rows:
            if r.get("date") == date and (r.get("amount") in (None, "")):
                r["amount"] = rec["amount"]
                r["source"] = (r.get("source") or "") + "+tencent_amount"
                changed = True
        if changed:
            storage.write_csv_atomic(rows, path)
            backfilled.append(code)

    storage.write_json(store, META_DIR / "amount_history.json")
    return store, backfilled
