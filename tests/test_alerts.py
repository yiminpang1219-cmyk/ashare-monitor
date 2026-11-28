"""预警引擎与个股态势的单元测试（不依赖网络）。"""

import unittest

from src.alert_engine import level_of, score_breadth, score_market, build_alert
from src.stocks import analyze_stock, market_prefix


def fake_index_data(below20=True, below60=False, top=False):
    rows = []
    for i in range(300):
        close = 100 + i * 0.1
        rows.append({"date": f"2025-01-{i+1:02d}" if i < 28 else f"2025-02-{i-27:02d}",
                     "open": close, "close": close, "high": close + 1, "low": close - 1,
                     "volume": 1000.0, "amount": None, "pct_change": 0.1, "source": "test"})
    rows[-1]["close"] = 80 if below20 else close
    ind = []
    for i, r in enumerate(rows):
        ind.append({"date": r["date"], "close": r["close"],
                    "ma5": 105 if below20 else r["close"] - 1,
                    "ma10": 106 if below20 else r["close"] - 2,
                    "ma20": 108 if below20 else r["close"] - 3,
                    "ma30": None, "ma60": 110 if below60 else r["close"] - 5,
                    "ma120": None, "ma250": None,
                    "dif": 1.0, "dea": 1.2, "macd_hist": -0.4,
                    "rsi6": 80 if top else 55, "rsi12": 55, "rsi24": 55,
                    "k": 50, "d": 50, "j": 50,
                    "boll_upper": None, "boll_mid": None, "boll_lower": None,
                    "boll_width": None, "atr": 1.0, "atr_pct": 1.0})
    sig = []
    for i, r in enumerate(rows):
        sig.append({"ma5_death_ma10": False, "ma20_death_ma60": False,
                    "below_ma20": below20, "below_ma60": below60, "below_ma120": False,
                    "bear_align": False, "ma20_slope_down": below20,
                    "macd_death": False, "macd_death_below_zero": False,
                    "macd_top_div": False, "macd_bottom_div": False,
                    "rsi_oversold": False, "kdj_high_death": False,
                    "boll_break_low": False, "atr_spike": False,
                    "big_bearish": False, "bearish_3": False,
                    "gap_down": False, "long_upper_shadow": False})
    from escape_top_bottom import build_features
    feat = build_features(rows, ind, sig)
    return {"rows": rows, "ind": ind, "sig": sig, "feat": feat}


class TestAlertEngine(unittest.TestCase):
    def test_level_boundaries(self):
        self.assertEqual(level_of(0)["level"], "一级")
        self.assertEqual(level_of(24)["level"], "一级")
        self.assertEqual(level_of(25)["level"], "二级")
        self.assertEqual(level_of(49)["level"], "二级")
        self.assertEqual(level_of(50)["level"], "三级")
        self.assertEqual(level_of(74)["level"], "三级")
        self.assertEqual(level_of(75)["level"], "四级")
        self.assertEqual(level_of(100)["level"], "四级")

    def test_score_is_traceable(self):
        data = {c: fake_index_data(below20=True) for c in
                ("000001", "000300", "000905", "000852", "399006", "000688")}
        m = score_market(data)
        self.assertIn("trend", m["categories"])
        self.assertIn("momentum", m["categories"])
        for cat in m["categories"].values():
            for item in cat["items"]:
                self.assertIn("reason", item)
                self.assertGreaterEqual(item["score"], 0)
                self.assertLessEqual(item["score"], item["max"] + 1e-6)

    def test_breadth_missing_counts_no_fake_score(self):
        boards = [{"name": f"行业{i}", "up_count": None, "down_count": None,
                   "pct_20d": 1.0, "pct_60d": 1.0} for i in range(31)]
        b = score_breadth(boards)
        self.assertIsNone(b["down_ratio"])
        self.assertEqual(b["items"][0]["score"], 0)
        self.assertIn("缺失", b["items"][0]["reason"])

    def test_breadth_down_ratio(self):
        boards = [{"name": f"行业{i}", "up_count": 20, "down_count": 80,
                   "pct_20d": -1.0, "pct_60d": -1.0} for i in range(31)]
        b = score_breadth(boards)
        self.assertAlmostEqual(b["down_ratio"], 0.8)
        self.assertEqual(b["items"][0]["score"], 10)
        self.assertEqual(b["score"], 25)

    def test_weights_sum_100(self):
        data = {c: fake_index_data(below20=False) for c in
                ("000001", "000300", "000905", "000852", "399006", "000688")}
        boards = [{"name": f"行业{i}", "up_count": 50, "down_count": 50,
                   "pct_20d": 1.0, "pct_60d": 1.0} for i in range(31)]
        alert = build_alert(data, boards)
        self.assertEqual(sum(alert["weights"].values()), 100)
        self.assertEqual(sum(round(v or 0, 2) for v in alert["score_parts"].values()),
                         alert["overall"]["score"])


class TestStockHelpers(unittest.TestCase):
    def test_market_prefix(self):
        self.assertEqual(market_prefix("600519"), "sh600519")
        self.assertEqual(market_prefix("000001"), "sz000001")
        self.assertEqual(market_prefix("300750"), "sz300750")
        self.assertEqual(market_prefix("688981"), "sh688981")

    def test_stock_analysis_uses_qfq_label(self):
        rows = []
        for i in range(300):
            c = 10 + i * 0.05
            rows.append({"date": f"D{i:03d}", "open": c, "close": c,
                         "high": c + 0.2, "low": c - 0.2,
                         "volume": 1000.0, "amount": None,
                         "pct_change": 0.5, "source": "test"})
        r = analyze_stock("000001", rows, "前复权", "tencent_stock_qfq",
                          "测试股", "电子", 1.0, 2.0)
        self.assertEqual(r["adjustment"], "前复权")
        self.assertIn("不构成买卖建议", r["note"])
        self.assertIsNotNone(r["return_20d"])
        self.assertIsNotNone(r["pos60"])
        self.assertIn("code", r)


if __name__ == "__main__":
    unittest.main()
