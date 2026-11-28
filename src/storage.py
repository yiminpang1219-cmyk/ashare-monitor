"""本地持久化：CSV 原子写入、按日期合并去重、网页快照生成。

的数据保存在 Git 仓库文件中，每次提交天然形成版本快照，可回滚、可迁移。
"""

import csv
import json
import os
import tempfile

from config import CSV_FIELDS


def read_csv(path):
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fp:
        reader = csv.DictReader(fp)
        rows = []
        for item in reader:
            row = {}
            for key in CSV_FIELDS:
                raw = item.get(key, "")
                if key == "date" or key == "source":
                    row[key] = raw
                else:
                    row[key] = float(raw) if raw not in ("", None) else None
            rows.append(row)
    return rows


def merge_rows(existing, incoming):
    """按日期合并：新数据覆盖同日旧数据，保留两边没有冲突的记录。"""
    merged = {row["date"]: row for row in existing if row.get("date")}
    for row in incoming:
        if not row.get("date"):
            continue
        old = merged.get(row["date"])
        # 若新记录缺少成交额而旧记录有，保留旧的成交额（真实数据来源，不重新估算）
        if old and old.get("amount") is not None and row.get("amount") is None:
            row = dict(row)
            row["amount"] = old["amount"]
        merged[row["date"]] = row
    return [merged[key] for key in sorted(merged)]


def write_csv_atomic(rows, path, fieldnames=None):
    """先写临时文件再替换，避免中途失败留下半截数据。

    fieldnames 可选：指标CSV等自定义表头需要显式传入，否则默认用行情字段。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    names = fieldnames or CSV_FIELDS
    fd, tmp_name = tempfile.mkstemp(prefix=path.stem + "_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=names, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                out = dict(row)
                for key in names:
                    if out.get(key) is None:
                        out[key] = ""  # 缺失留空，绝不写 0
                writer.writerow(out)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def read_json(path, default=None):
    if not path.exists():
        return default if default is not None else {}
    with path.open("r", encoding="utf-8") as fp:
        return json.load(fp)


def write_json(data, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.stem + "_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def write_snapshot(data, path):
    """生成网页可直接用 <script src> 加载的快照（file:// 下也能打开）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    text = "/* 自动生成，请勿手工修改 */\nwindow.__ASHARE_DATA__ = " + payload + ";\n"
    fd, tmp_name = tempfile.mkstemp(prefix=path.stem + "_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(text)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
