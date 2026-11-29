"""成交额采集器的严谨性测试：交叉校验、脏数据拒绝、映射正确。"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from src import amount_collector as ac


class TestAmountCollector(unittest.TestCase):

    def _make_quote(self, symbol, amt_yuan, amt_wan):
        parts = [""] * 40
        parts[1] = "测试"
        parts[35] = f"3606.49/634626966/{amt_yuan}"
        parts[37] = str(amt_wan)
        return f'v_{symbol}="' + "~".join(parts) + '";'

    def test_parse_snapshot_cross_check_ok(self):
        """字段35第三段与字段37换算一致时应通过校验。"""
        amt_yuan = 929777242144
        text = self._make_quote("sh000001", amt_yuan, amt_yuan / 10000)
        out = ac.parse_snapshot(text)
        self.assertIn("000001", out)
        self.assertEqual(out["000001"]["check"], "ok")
        self.assertAlmostEqual(out["000001"]["amount"], amt_yuan, delta=1)

    def test_parse_snapshot_reject_mismatch(self):
        """两个字段不一致时必须标记为 mismatch，不能入库。"""
        text = self._make_quote("sh000001", 929777242144, 12345)
        out = ac.parse_snapshot(text)
        self.assertIn("000001", out)
        self.assertEqual(out["000001"]["check"], "mismatch")

    def test_parse_snapshot_ignores_unknown_symbol(self):
        """非配置指数应被忽略。"""
        text = self._make_quote("sh999999", 999999, 99)
        out = ac.parse_snapshot(text)
        self.assertEqual(out, {})

    def test_real_snapshot_format(self):
        """用真实格式片段验证解析（字段35/37）。"""
        # 取自本机实测 2026-11-27 上证快照
        parts = [""] * 40
        parts[1] = "上证指数"
        parts[35] = "3606.49/634626966/929777242144"
        parts[37] = "92977724"
        payload = "~".join(parts)
        text = f'v_sh000001="{payload}";'
        out = ac.parse_snapshot(text)
        self.assertEqual(out["000001"]["check"], "ok")
        self.assertAlmostEqual(out["000001"]["amount"] / 1e8, 9297.77, delta=1)


if __name__ == "__main__":
    unittest.main()
