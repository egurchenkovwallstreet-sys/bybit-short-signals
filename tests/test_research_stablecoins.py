import unittest

from signal_engine.research.stablecoins import is_excluded_symbol


class ResearchStablecoinsTests(unittest.TestCase):
    def test_stable_blocked(self) -> None:
        self.assertTrue(is_excluded_symbol("USDCUSDT"))
        self.assertTrue(is_excluded_symbol("USDEUSDT"))
        self.assertTrue(is_excluded_symbol("DAIUSDT"))

    def test_normal_allowed(self) -> None:
        self.assertFalse(is_excluded_symbol("BTCUSDT"))
        self.assertFalse(is_excluded_symbol("ETHUSDT"))


if __name__ == "__main__":
    unittest.main()