"""行情数据源解析层。

只做三件事：把源站响应解析成统一结构、记录数据来源、明确标记缺失字段。
绝不填充估算值；缺失的成交额一律留空（None）。

统一记录字段：
    date        YYYY-MM-DD
    open/close/high/low  float，原始价格（指数不做复权）
    volume      float，单位：股
    amount      float 或 None，单位：元；源站未提供时为 None
    pct_change  float 或 None，单位：%
    source      str，来源标识
"""

import datetime as dt
import re

from config import HANDS_PER_SHARE, HISTORY_DAYS
from src.http_client import FetchError, build_url


def _num(value):
    """空值返回 None，不用 0 代替缺失。"""
    if value is None or value == "" or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso_date(value):
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text[:10]


# --------------------------------------------------------------------------
# 历史日线
# --------------------------------------------------------------------------

def fetch_eastmoney_history(client, index):
    """东方财富历史 K 线（主源）：含成交额，指数 fqt=0 不做复权。"""
    url = build_url(
        "https://push2his.eastmoney.com/api/qt/stock/kline/get",
        {
            "secid": index["em"],
            "ut": "fa5fd1943c7b386f172d6893dbbd1",
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": 101,
            "fqt": 0,
            "beg": "20100101",
            "end": "20500101",
        },
    )
    data = client.get_json(url, source="eastmoney_history").get("data")
    if not data or not data.get("klines"):
        raise FetchError("东财历史返回空数据", "eastmoney_history")
    name = data.get("name", "")
    rows = []
    for line in data["klines"]:
        parts = line.split(",")
        if len(parts) < 9:
            continue
        rows.append({
            "date": _iso_date(parts[0]),
            "open": _num(parts[1]),
            "close": _num(parts[2]),
            "high": _num(parts[3]),
            "low": _num(parts[4]),
            # f56 成交量单位为"手"
            "volume": (_num(parts[5]) or 0) * HANDS_PER_SHARE,
            "amount": _num(parts[6]),  # f57 成交额，单位元
            "pct_change": _num(parts[8]),
            "source": "eastmoney_history",
        })
    return rows, {"name": name, "dktotal": data.get("dktotal")}


def fetch_sina_history(client, index):
    """新浪历史日线（备份源）：成交量单位为股，不提供成交额。"""
    url = build_url(
        "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
        {"symbol": index["sina"], "scale": 240, "ma": "no", "datalen": HISTORY_DAYS},
    )
    payload = client.get_json(url, source="sina_history")
    if not isinstance(payload, list) or not payload:
        raise FetchError("新浪历史返回空数据", "sina_history")
    rows = []
    for item in payload:
        rows.append({
            "date": _iso_date(item.get("day")),
            "open": _num(item.get("open")),
            "close": _num(item.get("close")),
            "high": _num(item.get("high")),
            "low": _num(item.get("low")),
            "volume": _num(item.get("volume")),  # 已是股
            "amount": None,  # 源站不提供，禁止估算
            "pct_change": None,
            "source": "sina_history",
        })
    return rows, {"dktotal": len(rows)}


def fetch_tencent_history(client, index, count=640):
    """腾讯历史日线（备份源）：成交量单位为手，不提供成交额。"""
    today = dt.date.today().isoformat()
    url = build_url(
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
        {"param": f'{index["tencent"]},day,2010-01-01,{today},{count},qfq'},
    )
    payload = client.get_json(url, source="tencent_history")
    obj = (payload.get("data") or {}).get(index["tencent"])
    if not isinstance(obj, dict):
        raise FetchError("腾讯历史返回空数据", "tencent_history")
    series = obj.get("day") or obj.get("qfqday") or []
    if not series:
        raise FetchError("腾讯历史无日线序列", "tencent_history")
    rows = []
    for item in series:
        if len(item) < 6:
            continue
        # 腾讯数组顺序：[日期, 开, 收, 高, 低, 成交量(手)]
        rows.append({
            "date": _iso_date(item[0]),
            "open": _num(item[1]),
            "close": _num(item[2]),
            "high": _num(item[3]),
            "low": _num(item[4]),
            "volume": (_num(item[5]) or 0) * HANDS_PER_SHARE,
            "amount": None,
            "pct_change": None,
            "source": "tencent_history",
        })
    return rows, {"dktotal": len(rows)}


# --------------------------------------------------------------------------
# 实时快照（仅用于交叉验证与数据时效判断，不直接写入历史）
# --------------------------------------------------------------------------

def fetch_eastmoney_quotes(client, indices):
    secids = ",".join(i["em"] for i in indices)
    url = build_url(
        "https://push2.eastmoney.com/api/qt/ulist.np/get",
        {"fltt": 2, "secids": secids, "fields": "f2,f3,f4,f6,f12,f14,f124"},
    )
    payload = client.get_json(url, source="eastmoney_quote")
    diff = (payload.get("data") or {}).get("diff") or []
    result = {}
    for item in diff:
        code = str(item.get("f12", ""))
        result[code] = {
            "price": _num(item.get("f2")),
            "pct_change": _num(item.get("f3")),
            "amount": _num(item.get("f6")),
            "timestamp": item.get("f124"),
            "source": "eastmoney_quote",
        }
    return result


def fetch_tencent_quotes(client, indices):
    codes = ",".join(i["tencent"] for i in indices)
    text = client.get_text("https://qt.gtimg.cn/q=" + codes, source="tencent_quote")
    result = {}
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_"):
            continue
        left, _, right = line.partition("=")
        code = left[2:]
        fields = right.strip().strip('"').split("~")
        if len(fields) < 38:
            continue
        stamp = fields[30]
        iso_stamp = None
        if len(stamp) >= 14 and stamp.isdigit():
            iso_stamp = (f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} "
                         f"{stamp[8:10]}:{stamp[10:12]}:{stamp[12:14]}")
        result[code] = {
            "name": fields[1],
            "price": _num(fields[3]),
            "prev_close": _num(fields[4]),
            "open": _num(fields[5]),
            "high": _num(fields[33]),
            "low": _num(fields[34]),
            "pct_change": _num(fields[32]),
            "amount": (_num(fields[37]) or 0) * 10000 if _num(fields[37]) is not None else None,
            "timestamp": iso_stamp,
            "source": "tencent_quote",
        }
    return result


def fetch_sina_quotes(client, indices):
    codes = ",".join("s_" + i["sina"] for i in indices)
    text = client.get_text(
        "https://hq.sinajs.cn/list=" + codes,
        source="sina_quote",
        headers={"Referer": "https://finance.sina.com.cn/"},
    )
    result = {}
    for line in text.split(";"):
        line = line.strip()
        if "hq_str_s_" not in line:
            continue
        left, _, right = line.partition("=")
        code = left.split("hq_str_s_")[-1].strip()
        fields = right.strip().strip('"').split(",")
        if len(fields) < 6:
            continue
        result[code] = {
            "name": fields[0],
            "price": _num(fields[1]),
            "change": _num(fields[2]),
            "pct_change": _num(fields[3]),
            "amount": (_num(fields[5]) or 0) * 10000 if _num(fields[5]) is not None else None,
            "timestamp": None,
            "source": "sina_quote",
        }
    return result


def fetch_tencent_sw_boards(client):
    """腾讯财经申万一级行业排行（31个），含主力净流入与板块内涨跌家数。

    来源：2026-11-04 旧项目 quotes-server.js 中记录的接口，2026-11-28 复测可用。
    口径提示：zljlr 是"主力净流入"，按单笔成交金额分档统计，
    不等于真实资金净流入，只能作为方向参考，不得写成已证实的资金流向。
    """
    url = build_url(
        "https://proxy.finance.qq.com/cgi/cgi-bin/rank/pt/getRank",
        {"board_type": "hy", "sort_type": "price", "direct": "down",
         "offset": 0, "count": 200},
    )
    payload = client.get_json(
        url, source="tencent_sw_board", headers={"Referer": "https://gu.qq.com/"}
    )
    if payload.get("code") != 0:
        raise FetchError(f"腾讯申万接口返回 code={payload.get('code')}", "tencent_sw_board")
    rows = payload.get("data", {}).get("rank_list") or []
    if len(rows) < 20:
        raise FetchError(f"申万一级行业数量异常：{len(rows)}", "tencent_sw_board")

    result = []
    for b in rows:
        up_down = str(b.get("zgb", "")).split("/")
        result.append({
            "code": b.get("code"),
            "name": b.get("name"),
            "taxonomy": "shenwan_l1",  # 严格区分：申万一级，非东财细分行业
            "pct_change": _num(b.get("zdf")),
            "pct_5d": _num(b.get("zdf_d5")),
            "pct_20d": _num(b.get("zdf_d20")),
            "pct_60d": _num(b.get("zdf_d60")),
            "main_net_inflow": (_num(b.get("zljlr")) or 0) * 10000,  # 万元→元
            "main_net_5d": (_num(b.get("zljlr_d5")) or 0) * 10000,
            "main_net_20d": (_num(b.get("zljlr_d20")) or 0) * 10000,
            "turnover": (_num(b.get("turnover")) or 0) * 10000,  # 万元→元
            "up_count": int(up_down[0]) if len(up_down) > 1 and up_down[0].isdigit() else None,
            "down_count": int(up_down[1]) if len(up_down) > 1 and up_down[1].isdigit() else None,
            "source": "tencent_sw_board",
        })
    return result


def fetch_all_quotes(client, indices):
    """逐源抓取快照，单个源失败不影响其他源；失败信息由调用方记录。"""
    result = {}
    errors = {}
    for name, fn in (
        ("eastmoney_quote", fetch_eastmoney_quotes),
        ("tencent_quote", fetch_tencent_quotes),
        ("sina_quote", fetch_sina_quotes),
    ):
        try:
            result[name] = fn(client, indices)
        except Exception as exc:  # noqa: BLE001 - 逐源隔离，错误写入健康检查
            errors[name] = f"{type(exc).__name__}: {exc}"
            result[name] = {}
    return result, errors
