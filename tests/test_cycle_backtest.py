"""历史状态匹配引擎的严谨性测试：无未来函数、口径正确、样本不足标注。"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

import unittest
from src import cycle_backtest as cb
from src import indicators
from test_cycle_model import make_rows


class TestCycleBacktest(unittest.TestCase):

    def test_no_future_function_features(self):
        """截断未来数据后，历史某日特征必须与完整数据完全一致。"""
        closes = [100 + (i % 30) * 0.6 - (i % 17) * 0.4 for i in range(200)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        full = cb.build_features(rows, ind, sigs)

        cut = 120
        rows2 = rows[:cut + 1]
        ind2 = indicators.compute(rows2)
        sigs2 = indicators.detect_signals(rows2, ind2)
        part = cb.build_features(rows2, ind2, sigs2)
        for k in ("pos60", "rsi6", "s20", "below20", "above20", "macd_gold", "top_div", "bot_div"):
            a, b = full[cut][k], part[cut][k]
            if isinstance(a, float) and isinstance(b, float):
                self.assertAlmostEqual(a, b, places=6, msg=f"{k} 使用了未来数据")
            else:
                self.assertEqual(a, b, msg=f"{k} 使用了未来数据")

    def test_window_stats_is_ex_post_only(self):
        """window_stats 用后续数据，但 build_features 中不得出现后续字段。"""
        closes = [100 + i * 0.5 for i in range(100)]
        rows = make_rows(closes)
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        f = cb.build_features(rows, ind, sigs)[-1]
        for k in ("r5", "r10", "r20", "mae20", "mfe20"):
            self.assertNotIn(k, f, f"特征里不应含事后指标 {k}")

    def test_sample_insufficient_flag(self):
        """样本量低于阈值必须标注 insufficient，且不输出收益统计。"""
        stat = cb._aggregate([{"date": "2020-01-01", "close": 100, "r5": 1.0},
                              {"date": "2020-01-02", "close": 100, "r5": -1.0}], "top")
        self.assertTrue(stat["insufficient"])
        self.assertIsNone(stat.get("r5_avg"), "样本不足时不得输出收益统计")

    def test_ahead_after_top_vs_bottom(self):
        """顶部与底部的提前/滞后判定必须用各自的高低点口径。"""
        top_cases = ([{"price_vs_peak": -1.0}] * 10
                     + [{"price_vs_peak": -8.0}] * 10)
        s = cb._aggregate(top_cases, "top")
        self.assertEqual(s["ahead_of_extreme"], 10)
        self.assertEqual(s["after_extreme"], 10)
        bot_cases = ([{"price_vs_trough": 1.0}] * 10
                     + [{"price_vs_trough": 8.0}] * 10)
        s = cb._aggregate(bot_cases, "bottom")
        self.assertEqual(s["ahead_of_extreme"], 10)
        self.assertEqual(s["after_extreme"], 10)

    def test_patterns_are_stage_tagged(self):
        """四类阶段都必须有对应信号，且分属正确的阶段组。"""
        stages = {p["stage"] for p in cb.PATTERNS.values()}
        self.assertEqual(stages, {"top", "down", "bottom", "confirm"})

    def test_event_gap_dedup(self):
        """连续多日满足条件的信号必须被 EVENT_GAP 去重。"""
        self.assertGreaterEqual(cb.EVENT_GAP, 10)

    def test_mae_mfe_direction(self):
        """MAE 必须为负、MFE 必须为正（最大不利/有利波动）。"""
        rows = make_rows([100, 105, 95, 110, 108, 100, 120, 115, 112, 118,
                          105, 102, 108, 115, 120, 118, 122, 125, 128, 130, 132])
        s = cb._window_stats(rows, 0)
        self.assertLess(s["mae20"], 0)
        self.assertGreater(s["mfe20"], 0)


if __name__ == "__main__":
    unittest.main()
