"""个股近期态势分析（最多 10 支，用户自己在 watchlist.json 中维护）。

复权口径：
- 指数：不做复权；
- 个股：腾讯 qfq 前复权为首选（消除分红送转造成的价格断点），
        新浪历史接口返回不复权价作为备份，并在结果中标注调整为"不复权"，
        两种口径的均线数值不可直接比较。

只做态势描述，不给买卖建议。所有结论区分：实际数据 / 指标计算 / 系统信号 / 模型推断。
"""

import datetime as dt
import urllib.request

from config import HISTORY_DAYS, USER_AGENT
from src import indicators
from src.http_client import FetchError, build_url
from src.sources import _iso_date, _num

MAX_STOCKS = 10


def market_prefix(code):
    """按代码首位推断沪深市场；ETF/其他代码也可覆盖。"""
    code = str(code).strip()
    if code.startswith(("6", "9", "5")):
        return "sh" + code
    if code.startswith(("0", "3", "1", "2")):
        return "sz" + code
    return "sh" + code


def fetch_tencent_stock(client, code, count=640):
    """腾讯前复权日线：qfqday 字段。"""
    sym = market_prefix(code)
    today = dt.date.today().isoformat()
    url = build_url(
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
        {"param": f"{sym},day,2018-01-01,{today},{count},qfq"},
    )
    payload = client.get_json(url, source="tencent_stock")
    obj = (payload.get("data") or {}).get(sym) or {}
    series = obj.get("qfqday") or obj.get("day") or []
    if not series:
        raise FetchError(f"{code} 腾讯无日线数据", "tencent_stock")
    rows = []
    for item in series:
        if len(item) < 6:
            continue
        rows.append({
            "date": _iso_date(item[0]),
            "open": _num(item[1]), "close": _num(item[2]),
            "high": _num(item[3]), "low": _num(item[4]),
            # 腾讯返回"手"，统一转换为股
            "volume": (_num(item[5]) or 0) * 100,
            "amount": None, "pct_change": None,
            "source": "tencent_stock_qfq",
        })
    return rows, "前复权"


def fetch_sina_stock(client, code):
    """新浪日线备份源：不复权，成交量单位为股。"""
    sym = market_prefix(code)
    url = build_url(
        "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
        {"symbol": sym, "scale": 240, "ma": "no", "datalen": min(HISTORY_DAYS, 1000)},
    )
    payload = client.get_json(url, source="sina_stock")
    if not isinstance(payload, list) or not payload:
        raise FetchError(f"{code} 新浪无日线数据", "sina_stock")
    rows = []
    for item in payload:
        rows.append({
            "date": _iso_date(item.get("day")),
            "open": _num(item.get("open")), "close": _num(item.get("close")),
            "high": _num(item.get("high")), "low": _num(item.get("low")),
            "volume": _num(item.get("volume")),
            "amount": None, "pct_change": None, "source": "sina_stock_raw",
        })
    return rows, "不复权"


def fetch_stock_history(client, code):
    """腾讯前复权优先，失败降级新浪；返回 (rows, 复权口径, 数据源, 错误列表)。"""
    errors = []
    for name, fn in (("tencent", fetch_tencent_stock), ("sina", fetch_sina_stock)):
        try:
            rows, adj = fn(client, code)
            if len(rows) < 60:
                raise FetchError(f"{code} {name} 历史不足 {len(rows)} 根", name)
            return rows, adj, rows[-1]["source"], errors
        except Exception as exc:  # noqa: BLE001 - 逐源隔离
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    raise FetchError(f"{code} 所有数据源均失败：{errors}", "stock_history")


def fetch_stock_name(client, code, retry_errors=None):
    """腾讯快照取股票名称：该接口返回 GBK，必须单独按 GBK 解码。"""
    sym = market_prefix(code)
    try:
        req = urllib.request.Request(
            "https://qt.gtimg.cn/q=" + sym,
            headers={"User-Agent": USER_AGENT, "Referer": "https://gu.qq.com/"},
        )
        raw = urllib.request.urlopen(req, timeout=30).read().decode("gbk", errors="replace")
        fields = raw.strip().strip(";").strip('"').split("~")
        if len(fields) > 1 and fields[1]:
            return fields[1]
    except Exception as exc:  # noqa: BLE001 - 名称获取失败不影响分析
        if retry_errors is not None:
            retry_errors.append(f"name: {type(exc).__name__}: {exc}")
    return ""


def analyze_stock(code, rows, adjustment, source, name, sector, benchmark_5d, benchmark_20d):
    """计算个股态势。benchmark_* 为沪深300对应区间涨幅（%）。"""
    ind = indicators.compute(rows)
    sig = indicators.detect_signals(rows, ind)
    last, prev = rows[-1], rows[-2]
    x, s = ind[-1], sig[-1]

    # 区间收益：用真实收盘价，不用均线近似
    def ret(n):
        if len(rows) <= n:
            return None
        base = rows[-1 - n]["close"]
        return (last["close"] / base - 1) * 100 if base else None

    r5, r20, r60 = ret(5), ret(20), ret(60)

    # 60 日区间位置
    w = rows[-60:]
    hi = max(r["high"] for r in w)
    lo = min(r["low"] for r in w)
    pos = 50.0 if hi == lo else (last["close"] - lo) / (hi - lo) * 100

    # 均线状态
    above = [k for k in ("ma5", "ma10", "ma20", "ma60") if x[k] is not None and last["close"] > x[k]]
    if x["ma5"] and x["ma20"] and x["ma60"]:
        if last["close"] > x["ma5"] > x["ma20"] > x["ma60"]:
            trend = "多头排列"
        elif last["close"] < x["ma5"] < x["ma20"] < x["ma60"]:
            trend = "空头排列"
        elif last["close"] > x["ma20"]:
            trend = "震荡偏强"
        else:
            trend = "震荡偏弱"
    else:
        trend = "数据不足"

    # 风险信号（顶部：高位区超买/顶背离；趋势：跌破MA20/60）
    warnings = []
    if pos >= 90 and x["rsi6"] is not None and x["rsi6"] >= 75:
        warnings.append("处于近60日高位且RSI6偏热，需留意动能衰减")
    if s["macd_top_div"]:
        warnings.append("MACD顶背离（价格创新高而动能未同步）")
    if s["below_ma20"]:
        warnings.append("收盘跌破MA20，短期走势转弱")
    if s["below_ma60"]:
        warnings.append("收盘跌破MA60，中期趋势需关注")
    if s["macd_death"]:
        warnings.append("MACD出现死叉")
    if s["big_bearish"]:
        warnings.append("出现大阴线（按近期波动判断，非固定跌幅）")
    if s["atr_spike"]:
        warnings.append("ATR异常放大，波动加剧")

    # 金叉识别：指标模块只提供了死叉，这里按同样的上穿定义独立计算金叉。
    prev_x = ind[-2] if len(ind) >= 2 else {}
    macd_golden = (
        prev_x.get("dif") is not None and prev_x.get("dea") is not None
        and x["dif"] is not None and x["dea"] is not None
        and prev_x["dif"] <= prev_x["dea"] and x["dif"] > x["dea"]
    )
    kdj_golden = (
        prev_x.get("k") is not None and prev_x.get("d") is not None
        and x["k"] is not None and x["d"] is not None
        and prev_x["k"] <= prev_x["d"] and x["k"] > x["d"]
    )
    bottom_zone = pos <= 25
    ma20_reclaim = (
        x["ma20"] is not None and last["close"] > x["ma20"]
        and prev.get("close", 0) <= (prev_x.get("ma20") or 0)
    )

    positives = []
    if macd_golden and bottom_zone:
        positives.append("底部区域出现MACD金叉（历史统计中单独金叉不等于买点，需等待站稳确认）")
    elif macd_golden:
        positives.append("MACD出现金叉（非底部区域，不必等同于低风险买点）")
    if kdj_golden and bottom_zone:
        positives.append("底部区域KDJ金叉")
    if ma20_reclaim:
        positives.append("重新站上MA20")
    if x["ma20"] and last["close"] > x["ma20"] and not s["ma20_slope_down"]:
        positives.append("站稳MA20且MA20未下行")
    if r20 is not None and benchmark_20d is not None:
        excess = r20 - benchmark_20d
        if excess > 5:
            positives.append(f"近20日跑赢沪深300 {excess:.1f}个百分点")

    # 相对强弱
    excess5 = (r5 - benchmark_5d) if (r5 is not None and benchmark_5d is not None) else None
    excess20 = (r20 - benchmark_20d) if (r20 is not None and benchmark_20d is not None) else None

    summary = (
        f"{name or code} 最新收盘 {last['close']:.2f}（{last['date']}，{adjustment}口径）。"
        f"当前{trend}，处于近60日区间 {pos:.0f}/100 位置；"
        f"收盘{'在' if last['close'] > x['ma20'] else '跌破'}MA20、"
        f"{'在' if last['close'] > x['ma60'] else '跌破'}MA60。"
    )
    if excess20 is not None:
        summary += f"近20日{'跑赢' if excess20 >= 0 else '跑输'}沪深300 {abs(excess20):.1f}个百分点。"
    summary += ("风险信号：" + "；".join(warnings) + "。" if warnings else "当前未识别到明显风险信号。")

    return {
        "code": code, "name": name or code, "sector": sector or "未填写",
        "date": last["date"], "close": last["close"], "adjustment": adjustment,
        "source": source, "trend": trend, "pos60": round(pos, 1),
        "return_5d": round(r5, 2) if r5 is not None else None,
        "return_20d": round(r20, 2) if r20 is not None else None,
        "return_60d": round(r60, 2) if r60 is not None else None,
        "excess_5d_vs_hs300": round(excess5, 2) if excess5 is not None else None,
        "excess_20d_vs_hs300": round(excess20, 2) if excess20 is not None else None,
        "ma5": x["ma5"], "ma20": x["ma20"], "ma60": x["ma60"],
        "rsi6": x["rsi6"], "macd_hist": x["macd_hist"],
        "above_ma": above, "warnings": warnings, "positives": positives,
        "macd_golden": macd_golden, "kdj_golden": kdj_golden,
        "bottom_zone": bottom_zone, "ma20_reclaim": ma20_reclaim,
        "summary": summary,
        "note": "态势描述基于技术指标，不构成买卖建议。" + (
            "本股使用不复权价格，与指数或其他股票的前复权均线不可直接比较。" if adjustment == "不复权" else ""),
    }


def benchmark_returns(index_rows):
    """沪深300 近 5/20 日真实涨幅。"""
    rows = index_rows
    def ret(n):
        if len(rows) <= n:
            return None
        base = rows[-1 - n]["close"]
        return (rows[-1]["close"] / base - 1) * 100 if base else None
    return ret(5), ret(20)
