"""六阶段周期模型与双评分单元测试。"""

import unittest

from src import cycle_model, indicators


def make_rows(closes, high=None, low=None, volume=None, start="2024-01-02"):
    import datetime as dt
    d0 = dt.date.fromisoformat(start)
    rows = []
    for i, c in enumerate(closes):
        rows.append({
            "date": (d0 + dt.timedelta(days=i)).isoformat(),
            "open": c, "close": c,
            "high": high[i] if high else c * 1.01,
            "low": low[i] if low else c * 0.99,
            "volume": volume[i] if volume else 1e6,
            "amount": None,
        })
    return rows


class TestNoLookahead(unittest.TestCase):
    def test_truncated_series_same_prefix(self):
        """截断未来数据后，历史阶段的判定必须完全一致。"""
        closes = [100 + 0.3 * i + 2 * ((i // 20) % 2) for i in range(200)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        full = cycle_model.analyze_index(rows, ind, sigs)
        cut = 150
        rows2 = rows[:cut]
        ind2 = indicators.compute(rows2)
        sigs2 = indicators.detect_signals(rows2, ind2)
        part = cycle_model.analyze_index(rows2, ind2, sigs2)
        for i in range(60, cut):
            self.assertEqual(full["stages"][i], part["stages"][i], f"stage at {i} changed")
            self.assertEqual(full["top_scores"][i], part["top_scores"][i], f"top score at {i} changed")
            self.assertEqual(full["bottom_scores"][i], part["bottom_scores"][i], f"bottom score at {i} changed")


class TestScoresIndependent(unittest.TestCase):
    def test_top_bottom_not_complement(self):
        """顶部分与底部分独立计算，不能简单 100 互减。"""
        closes = [100 + 0.5 * i for i in range(120)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        res = cycle_model.analyze_index(rows, ind, sigs)
        ev = res["evidence"]
        self.assertIsNotNone(ev)
        self.assertNotAlmostEqual(ev["top_score"] + ev["bottom_score"], 100, places=0)

    def test_scores_in_range(self):
        closes = [100 + 3 * ((i % 17) - 8) for i in range(150)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        res = cycle_model.analyze_index(rows, ind, sigs)
        for s in res["top_scores"][60:]:
            self.assertIsNotNone(s)
            self.assertTrue(0 <= s <= 100)
        for s in res["bottom_scores"][60:]:
            self.assertIsNotNone(s)
            self.assertTrue(0 <= s <= 100)


class TestStageRules(unittest.TestCase):
    def _res(self, closes):
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        return cycle_model.analyze_index(rows, ind, sigs)

    def test_uptrend_stage(self):
        closes = [100 + i * 0.5 for i in range(150)]
        res = self._res(closes)
        self.assertEqual(res["stages"][-1], "S1")

    def test_downtrend_stage(self):
        # 先涨后持续下跌，跌破MA20且MA20下行
        closes = [100 + i * 0.5 for i in range(100)] + [150 - i * 1.2 for i in range(60)]
        res = self._res(closes)
        self.assertIn(res["stages"][-1], ("S3", "S4"))

    def test_stage_names_all_defined(self):
        for code in ("S1", "S2", "S3", "S4", "S5", "S6"):
            self.assertIn("name", cycle_model.STAGES[code])


class TestAggregate(unittest.TestCase):
    def test_insufficient_data(self):
        r = cycle_model.aggregate_market({})
        self.assertEqual(r["status"], "insufficient")

    def test_aggregate_shape(self):
        closes = [100 + i * 0.4 for i in range(150)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        res = cycle_model.analyze_index(rows, ind, sigs)
        agg = cycle_model.aggregate_market({"000001": res})
        self.assertEqual(agg["status"], "ok")
        self.assertIn(agg["stage"], cycle_model.STAGES)
        self.assertTrue(0 <= agg["top_score"] <= 100)
        self.assertTrue(0 <= agg["bottom_score"] <= 100)
        self.assertTrue(len(agg["watch_next"]) >= 3)


if __name__ == "__main__":
    unittest.main()
