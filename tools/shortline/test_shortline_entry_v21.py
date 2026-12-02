import unittest
from shortline_entry_v21 import ENTRY_GATES, entry_allowed


class EntryTests(unittest.TestCase):
    def test_atr(self):
        self.assertTrue(entry_allowed({"atr_pct": 3}, "entry_atr_cap"))
        for v in (0, -1, 3.01, None, float("nan"), True, "2"):
            self.assertFalse(entry_allowed({"atr_pct": v}, "entry_atr_cap"))

    def test_momentum(self):
        self.assertTrue(entry_allowed({"macd_histogram_adjusted": .01}, "entry_momentum"))
        for v in (0, -1, None, float("inf"), True):
            self.assertFalse(entry_allowed({"macd_histogram_adjusted": v}, "entry_momentum"))

    def test_rsi(self):
        for v in (45, 55, 65):
            self.assertTrue(entry_allowed({"rsi14": v}, "entry_rsi_band"))
        for v in (44.99, 65.01, None, -1, 101, True):
            self.assertFalse(entry_allowed({"rsi14": v}, "entry_rsi_band"))

    def test_missing_and_unknown(self):
        for gate in ENTRY_GATES:
            self.assertFalse(entry_allowed({}, gate))
        with self.assertRaises(ValueError):
            entry_allowed({}, "unknown")


if __name__ == "__main__":
    unittest.main()
