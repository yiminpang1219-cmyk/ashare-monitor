"""指标公式与无未来函数验证。"""

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.indicators import boll, compute, detect_signals, ema, kdj, macd, rsi, sma  # noqa: E402


class TestFormulas(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])

    def test_ema(self):
        vals = ema([1, 2, 3], 3)  # alpha=0.5
        self.assertEqual(vals[0], 1.0)
        self.assertAlmostEqual(vals[1], 1.5)
        self.assertAlmostEqual(vals[2], 2.25)

    def test_rsi_extremes(self):
        up = rsi(list(range(1, 40)), 6)
        down = rsi(list(range(40, 1, -1)), 6)
        self.assertAlmostEqual(up[-1], 100.0)
        self.assertAlmostEqual(down[-1], 0.0)

    def test_macd_flat_market(self):
        closes = [100.0] * 60
        dif, dea, hist = macd(closes)
        self.assertAlmostEqual(dif[-1], 0.0)
        self.assertAlmostEqual(hist[-1], 0.0)

    def test_kdj_starts_at_50(self):
        highs = [10 + i * 0.1 for i in range(20)]
        lows = [9 + i * 0.1 for i in range(20)]
        closes = [9.5 + i * 0.1 for i in range(20)]
        k, d, j = kdj(highs, lows, closes)
        self.assertIsNone(k[0])
        rsv = (closes[8] - min(lows[:9])) / (max(highs[:9]) - min(lows[:9])) * 100
        self.assertAlmostEqual(k[8], (2 * 50 + rsv) / 3)
        self.assertAlmostEqual(d[8], (2 * 50 + k[8]) / 3)
        self.assertAlmostEqual(j[8], 3 * k[8] - 2 * d[8])

    def test_boll_symmetry(self):
        closes = [100.0] * 30
        upper, mid, lower, width = boll(closes)
        self.assertAlmostEqual(upper[-1], mid[-1])
        self.assertAlmostEqual(lower[-1], mid[-1])
        self.assertAlmostEqual(width[-1], 0.0)


class TestNoLookahead(unittest.TestCase):
    def test_truncated_series_matches_prefix(self):
        n = 160
        rows = []
        price = 1000.0
        for i in range(n):
            price *= 1 + 0.002 * math.sin(i / 7)
            rows.append({
                "date": f"2025-{i + 1:03d}", "open": price * 0.999, "close": price,
                "high": price * 1.003, "low": price * 0.997, "volume": 1e8,
                "amount": None, "pct_change": None, "source": "test",
            })
        full = compute(rows)
        prefix = compute(rows[:100])
        fields = [k for k in full[0] if k not in ("date",)]
        for i in range(100):
            for key in fields:
                a, b = full[i][key], prefix[i][key]
                if a is None or b is None:
                    self.assertEqual(a, b, f"field {key} at {i}")
                else:
                    self.assertAlmostEqual(a, b, places=9, msg=f"field {key} at {i}")

    def test_signals_do_not_depend_on_future(self):
        n = 90
        rows = []
        for i in range(n):
            p = 1000 + i * 2 - (40 if i > 60 else 0)
            rows.append({
                "date": f"D{i:03d}", "open": p - 1, "close": p, "high": p + 3, "low": p - 3,
                "volume": 1e8, "amount": None, "pct_change": None, "source": "test",
            })
        full_sig = detect_signals(rows, compute(rows))
        prefix_sig = detect_signals(rows[:70], compute(rows[:70]))
        for i in range(70):
            self.assertEqual(full_sig[i], prefix_sig[i], f"signals at {i}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
