"""运行大盘 + 板块预警：python run_alerts.py [--no-fetch]

流程：本地六大指数 CSV → 指标/信号/特征 → 实时板块快照 → 综合评分
      → 写入预警历史 → 生成网页快照与中文诊断报告。
板块数据抓取失败时保留上一次有效板块快照，并明确标注数据延迟。
"""

import datetime as dt
import json
import sys

from config import INDICES, INDICES_DIR, META_DIR, WEB_DIR, ensure_dirs
from escape_top_bottom import build_features
from src import indicators, storage
from src.alert_engine import build_alert, describe
from src.http_client import HttpClient
from src.sources import fetch_tencent_sw_boards

BOARD_DIR = META_DIR.parent / "boards"
BOARD_HISTORY = META_DIR / "board_history.json"
ALERT_HISTORY = META_DIR / "alert_history.json"
MAX_HISTORY = 500


def load_index_data():
    data = {}
    for index in INDICES:
        code = index["code"]
        rows = storage.read_csv(INDICES_DIR / (code + ".csv"))
        if len(rows) < 250:
            print(f"[警告] {index['short']} 历史数据不足：{len(rows)} 行")
            continue
        ind = indicators.compute(rows)
        sig = indicators.detect_signals(rows, ind)
        feat = build_features(rows, ind, sig)
        data[code] = {"rows": rows, "ind": ind, "sig": sig, "feat": feat}
    return data


def get_boards(fetch=True):
    """优先实时抓取；失败时使用最近一次真实板块快照，并标注延迟。"""
    if fetch:
        try:
            client = HttpClient()
            boards = fetch_tencent_sw_boards(client)
            day = dt.date.today().isoformat()
            storage.write_json({"date": day, "boards": boards}, BOARD_DIR / (day + ".json"))
            return boards, {"fresh": True, "source": "tencent_sw_board", "date": day}
        except Exception as exc:  # noqa: BLE001 - 失败降级，不伪造数据
            print(f"[警告] 板块实时抓取失败：{type(exc).__name__}: {exc}")
    if BOARD_HISTORY.exists():
        hist = storage.read_json(BOARD_HISTORY, {})
        if hist.get("boards"):
            return hist["boards"], {
                "fresh": False, "source": "last_valid_snapshot", "date": hist.get("date"),
                "note": "板块数据非实时，显示为最近一次有效快照",
            }
    if BOARD_DIR.exists():
        files = sorted(BOARD_DIR.glob("*.json"))
        if files:
            snap = storage.read_json(files[-1], {})
            if snap.get("boards"):
                return snap["boards"], {
                    "fresh": False, "source": "last_valid_snapshot", "date": snap.get("date"),
                    "note": "板块数据非实时，显示为最近一次有效快照",
                }
    raise RuntimeError("板块数据不可用：实时抓取失败且没有历史快照，拒绝生成预警")


def main(argv=None):
    argv = argv or sys.argv[1:]
    no_fetch = "--no-fetch" in argv
    ensure_dirs()
    BOARD_DIR.mkdir(parents=True, exist_ok=True)

    data = load_index_data()
    if len(data) < 6:
        raise RuntimeError("六大指数数据不完整，拒绝生成预警")

    boards, board_meta = get_boards(fetch=not no_fetch)
    history = storage.read_json(ALERT_HISTORY, [])
    if not isinstance(history, list):
        history = []
    data_date = data["000001"]["rows"][-1]["date"]

    # 先剔除同日旧记录，保证"昨日对比"总是对比上一个交易日，而不是同日重复运行
    history = [h for h in history if h.get("data_date") != data_date]
    alert = build_alert(data, boards, history)
    alert["board_data_status"] = board_meta
    alert["generated_by"] = "run_alerts.py"

    history.append(alert)
    storage.write_json(history[-MAX_HISTORY:], ALERT_HISTORY)

    board_snapshot = {
        "date": board_meta["date"], "boards": boards,
        "status": board_meta, "generated_at": alert["generated_at"],
    }
    storage.write_json(board_snapshot, BOARD_HISTORY)

    diagnosis = describe(alert)
    (META_DIR / "daily_diagnosis.txt").write_text(diagnosis, encoding="utf-8")

    snap = {
        "alert": alert,
        "history": [{"date": a.get("data_date"), "score": a.get("overall", {}).get("score"),
                     "level": a.get("overall", {}).get("level"),
                     "name": a.get("overall", {}).get("name")}
                    for a in history[-60:]],
        "boards": boards,
        "board_status": board_meta,
        "diagnosis": diagnosis,
    }
    storage.write_snapshot(snap, WEB_DIR / "alerts_snapshot.js")

    o = alert["overall"]
    print(f"[{alert['data_date']}] 综合风险 {o['score']}分 {o['level']}{o['name']}")
    print("分项：" + " / ".join(f"{k}={v}" for k, v in alert["score_parts"].items()))
    print("板块情景：" + ("；".join(s["title"] for s in alert["board_scenarios"]) or "无"))
    print(f"板块数据：{board_meta['source']}（{board_meta['date']}）")
    print(f"诊断报告：{META_DIR / 'daily_diagnosis.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
