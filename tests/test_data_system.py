"""核心数据逻辑单元测试：不依赖网络，禁止用真实行情做断言。"""

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import quality, sources, storage  # noqa: E402
from config import INDICES  # noqa: E402


def make_rows(n=800, start="2020-01-01", with_amount=True):
    rows = []
    day = dt.date.fromisoformat(start)
    price = 3000.0
    while len(rows) < n:
        if day.weekday() < 5:
            price *= 1.0001
            rows.append({
                "date": day.isoformat(),
                "open": round(price * 0.999, 3),
                "close": round(price, 3),
                "high": round(price * 1.002, 3),
                "low": round(price * 0.998, 3),
                "volume": 1e8,
                "amount": 1e11 if with_amount else None,
                "pct_change": 0.01,
                "source": "test",
            })
        day += dt.timedelta(days=1)
    return rows


class TestStorage(unittest.TestCase):
    def test_merge_keeps_newest_and_sorted(self):
        old = make_rows(3)
        new = [dict(old[1]), dict(old[0])]
        new[0]["close"] = 999.0
        merged = storage.merge_rows(old, new)
        self.assertEqual(len(merged), 3)
        self.assertEqual(merged[1]["close"], 999.0)
        self.assertEqual([r["date"] for r in merged], sorted(r["date"] for r in merged))

    def test_merge_preserves_real_amount(self):
        old = make_rows(2, with_amount=True)
        new = make_rows(2, with_amount=False)
        merged = storage.merge_rows(old, new)
        self.assertEqual(merged[0]["amount"], old[0]["amount"])

    def test_csv_roundtrip_missing_amount_stays_empty(self):
        rows = make_rows(2, with_amount=False)
        path = ROOT / "tmp_test.csv"
        try:
            storage.write_csv_atomic(rows, path)
            text = path.read_text(encoding="utf-8")
            self.assertIn(",,0.01,test", text)  # amount 留空，不是 0
            loaded = storage.read_csv(path)
            self.assertIsNone(loaded[0]["amount"])
        finally:
            if path.exists():
                path.unlink()


class TestQuality(unittest.TestCase):
    def test_valid_history_passes(self):
        result = quality.check_history(make_rows())
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["stats"]["rows"], 800)

    def test_duplicate_date_is_error(self):
        rows = make_rows()
        rows[1] = dict(rows[0])
        result = quality.check_history(rows)
        self.assertFalse(result["ok"])
        self.assertTrue(any("日期重复" in e for e in result["errors"]))

    def test_contradictory_high_low_is_error(self):
        rows = make_rows()
        rows[10]["high"] = rows[10]["close"] - 10
        result = quality.check_history(rows)
        self.assertFalse(result["ok"])
        self.assertTrue(any("矛盾" in e for e in result["errors"]))

    def test_missing_amount_is_warning_not_error(self):
        result = quality.check_history(make_rows(with_amount=False))
        self.assertTrue(result["ok"])
        self.assertTrue(any("成交额" in w for w in result["warnings"]))

    def test_short_history_is_error(self):
        result = quality.check_history(make_rows(10))
        self.assertFalse(result["ok"])
        self.assertTrue(any("跨度不足" in e for e in result["errors"]))

    def test_cross_validation_requires_two_matching_sources(self):
        idx = INDICES[0]
        rows = make_rows(20)
        quotes = {
            "eastmoney_quote": {"000001": {"price": rows[-1]["close"]}},
            "tencent_quote": {"000001": {"price": rows[-1]["close"]}},
            "sina_quote": {"000001": {"price": rows[-1]["close"] * 1.05}},
        }
        result = quality.cross_validate(rows, quotes, idx)
        self.assertFalse(result["ok"])
        self.assertTrue(any(c["status"] == "mismatch" for c in result["checks"]))


class TestSourceParsing(unittest.TestCase):
    def test_sina_history_volume_is_shares_and_amount_missing(self):
        class FakeClient:
            def get_json(self, url, source=""):
                return [{"day": "2026-11-27", "open": "1", "close": "2",
                         "high": "3", "low": "0.5", "volume": "63462696600"}]

        rows, _ = sources.fetch_sina_history(FakeClient(), INDICES[0])
        self.assertEqual(rows[0]["volume"], 63462696600)
        self.assertIsNone(rows[0]["amount"])

    def test_tencent_history_volume_hands_converted(self):
        class FakeClient:
            def get_json(self, url, source=""):
                return {"data": {"sh000001": {"day": [
                    ["2026-11-27", "1", "2", "3", "0.5", "100"]]}}}

        rows, _ = sources.fetch_tencent_history(FakeClient(), INDICES[0])
        self.assertEqual(rows[0]["volume"], 10000)
        self.assertEqual(rows[0]["close"], 2.0)  # 腾讯顺序是 开,收,高,低

    def test_eastmoney_history_amount_in_yuan(self):
        class FakeClient:
            def get_json(self, url, source=""):
                return {"data": {"name": "上证指数", "dktotal": 1, "klines": [
                    "2026-11-27,1,2,3,0.5,100,929777242144,4.12,3.73,1.2,0.5"]}}

        rows, _ = sources.fetch_eastmoney_history(FakeClient(), INDICES[0])
        self.assertEqual(rows[0]["volume"], 10000)
        self.assertEqual(rows[0]["amount"], 929777242144)
        self.assertEqual(rows[0]["pct_change"], 3.73)


if __name__ == "__main__":
    unittest.main(verbosity=2)
