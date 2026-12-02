import unittest
from shortline_exit_v21 import exit_fill, next_stop


class ExitTests(unittest.TestCase):
    def test_open_precedes_range(self):
        self.assertEqual(exit_fill(85,115,80,90,110),(85,"gap_stop"))
        self.assertEqual(exit_fill(120,125,85,90,110),(110,"gap_target"))

    def test_ambiguous_range_is_conservative(self):
        self.assertEqual(exit_fill(100,115,85,90,110),(90,"intraday_stop"))
        self.assertEqual(exit_fill(100,115,95,90,110),(110,"intraday_target"))
        self.assertEqual(exit_fill(100,105,95,90,110),(None,None))

    def test_stop_never_loosens(self):
        self.assertEqual(next_stop("trail_close_2atr",90,100,5,115),105)
        self.assertEqual(next_stop("trail_close_2atr",105,100,5,110),105)
        self.assertEqual(next_stop("breakeven_1atr",90,100,5,104),90)
        self.assertEqual(next_stop("breakeven_1atr",90,100,5,105),100)
        self.assertEqual(next_stop("breakeven_1atr",100,100,5,99),100)


if __name__ == "__main__":
    unittest.main()
