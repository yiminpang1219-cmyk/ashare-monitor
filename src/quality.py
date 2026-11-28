"""数据质量检查与三源交叉验证。

原则：
1. 错误（error）= 数据不可用，前端不得把它当作正常行情展示。
2. 警告（warning）= 数据可用但有缺口，必须在界面上说明。
3. 极端涨跌幅只标记待复核，不自动判定为错误（实测存在单日 +15% 的真实行情）。
"""

import datetime as dt

from config import CSV_FIELDS


def _is_num(value):
    return isinstance(value, (int, float)) and value == value  # 排除 NaN


def check_history(rows, min_years=3):
    """检查单个指数的历史序列。"""
    errors = []
    warnings = []
    if not rows:
        return {"ok": False, "errors": ["无任何历史数据"], "warnings": [], "stats": {}}

    seen = set()
    for idx, row in enumerate(rows):
        tag = f"第{idx + 1}条 {row.get('date', '?')}"
        date = row.get("date", "")
        if not date:
            errors.append(f"{tag}: 缺少日期")
        elif date in seen:
            errors.append(f"{tag}: 日期重复")
        seen.add(date)

        missing_basic = False
        for field in ("open", "close", "high", "low", "volume"):
            value = row.get(field)
            if not _is_num(value):
                errors.append(f"{tag}: {field} 缺失或不是数字")
                missing_basic = True
        if missing_basic:
            continue  # 基础字段缺失时，后续逻辑运算无意义

        o, c, h, low = (row.get(k) for k in ("open", "close", "high", "low"))
        if all(_is_num(x) for x in (o, c, h, low)):
            if min(o, c, h, low) <= 0:
                errors.append(f"{tag}: 价格出现非正数")
            if h + 0.01 < max(o, c) or low - 0.01 > min(o, c):
                errors.append(f"{tag}: 最高/最低价与开收盘价矛盾")
        if _is_num(row.get("volume")) and row["volume"] < 0:
            errors.append(f"{tag}: 成交量为负")

    dates = [r["date"] for r in rows if r.get("date")]
    if dates and dates != sorted(dates):
        warnings.append("历史数据日期不是升序，已由存储层排序")

    if len(dates) >= 2:
        first = dt.date.fromisoformat(dates[0])
        last = dt.date.fromisoformat(dates[-1])
        if (last - first).days < min_years * 365:
            errors.append(f"历史跨度不足 {min_years} 年（{dates[0]} 至 {dates[-1]}）")
        gap = (dt.date.today() - last).days
        if gap > 7:
            warnings.append(f"最新数据距今 {gap} 个自然日，可能尚未更新或处于长期休市")

    # 涨跌幅一致性：只有源站提供涨跌幅时才校验
    checked = 0
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1], rows[i]
        reported = cur.get("pct_change")
        if not _is_num(reported) or not _is_num(prev.get("close")) or not _is_num(cur.get("close")):
            continue
        calc = (cur["close"] / prev["close"] - 1) * 100
        checked += 1
        if abs(calc - reported) > 0.15:
            warnings.append(f"{cur['date']}: 源站涨跌幅 {reported:.2f}% 与前后收盘价计算值 {calc:.2f}% 不一致")

    amount_count = sum(1 for r in rows if _is_num(r.get("amount")) and r["amount"] > 0)
    if amount_count == 0:
        warnings.append("数据源未提供成交额，量价类指标暂不可用（未用估算值填充）")
    elif amount_count < len(rows) * 0.9:
        warnings.append(f"成交额覆盖率仅 {amount_count}/{len(rows)}，量价指标需谨慎使用")

    extremes = []
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1], rows[i]
        if _is_num(prev.get("close")) and _is_num(cur.get("close")) and prev["close"] > 0:
            pct = (cur["close"] / prev["close"] - 1) * 100
            if abs(pct) >= 15:
                extremes.append(f"{cur['date']} {pct:+.2f}%")
    if extremes:
        warnings.append("存在极端单日涨跌，已标记待复核（不自动判定为错误）：" + ", ".join(extremes[-5:]))

    stats = {
        "rows": len(rows),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "amount_coverage": round(amount_count / len(rows), 4),
        "pct_checked": checked,
        "extreme_days": len(extremes),
    }
    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "stats": stats}


def cross_validate(history_rows, quotes_by_source, index):
    """把各实时快照的最新价与历史最新收盘价交叉对比。"""
    if not history_rows:
        return {"ok": False, "reason": "无历史数据可对比", "checks": []}
    last = history_rows[-1]
    base = last.get("close")
    if not _is_num(base):
        return {"ok": False, "reason": "历史最新收盘价缺失", "checks": []}

    code = index["code"]
    checks = []
    for source, payload in quotes_by_source.items():
        # 东财用纯数字代码，腾讯/新浪用带市场前缀代码，兼容两种键名
        quote = (payload.get(code)
                 or payload.get(index.get("tencent", ""))
                 or payload.get(index.get("sina", "")))
        if not quote or not _is_num(quote.get("price")):
            checks.append({"source": source, "status": "unavailable", "price": None})
            continue
        diff_pct = (quote["price"] / base - 1) * 100
        status = "match" if abs(diff_pct) < 0.1 else ("minor_diff" if abs(diff_pct) < 0.6 else "mismatch")
        checks.append({
            "source": source,
            "status": status,
            "price": round(quote["price"], 4),
            "diff_pct": round(diff_pct, 4),
            "timestamp": quote.get("timestamp"),
        })

    matched = [c for c in checks if c["status"] == "match"]
    conflicting = [c for c in checks if c["status"] == "mismatch"]
    ok = len(matched) >= 2 and not conflicting
    return {
        "ok": ok,
        "base_date": last["date"],
        "base_close": round(base, 4),
        "checks": checks,
        "note": ("至少两个独立来源与历史收盘价一致"
                 if ok else "交叉验证未通过：可用来源不足或存在明显冲突，前端必须显示数据异常"),
    }
