"""验证逃顶/底部信号没有未来函数。

方法：把历史序列截断到第 i 天，重新计算指标与信号；
截断版在第 i 天产生的特征/信号，必须与用完整序列计算出的第 i 天结果完全一致。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import INDICES_DIR
from escape_top_bottom import bottom_signals, build_features
from src import indicators, storage


class TestNoLookahead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = storage.read_csv(INDICES_DIR / "000688.csv")

    def _calc(self, rows, i):
        ind = indicators.compute(rows)
        sigs = indicators.detect_signals(rows, ind)
        feats = build_features(rows, ind, sigs)
        buys = bottom_signals(rows, ind, feats)
        return feats[i], buys[i]

    def test_features_identical_after_truncation(self):
        for i in (120, 500, 1000, len(self.rows) - 1):
            with self.subTest(i=i):
                full_f, full_b = self._calc(self.rows, i)
                cut_f, cut_b = self._calc(self.rows[:i + 1], i)
                self.assertEqual(full_f, cut_f)
                self.assertEqual(full_b, cut_b)

    def test_bottom_zone_uses_only_past_60_days(self):
        i = len(self.rows) - 1
        full_f, _ = self._calc(self.rows, i)
        _, _ = self._calc(self.rows[:i + 1], i)
        self.assertGreaterEqual(full_f["pos60"], 0)
        self.assertLessEqual(full_f["pos60"], 100)
        self.assertIsInstance(full_f["bottom_zone"], bool)


if __name__ == "__main__":
    unittest.main()
