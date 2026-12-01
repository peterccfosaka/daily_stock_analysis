import unittest
import pandas as pd
from shortline_benchmark_study import compare, regime


class BenchmarkStudyTests(unittest.TestCase):
    def setUp(self):
        self.days = list(pd.bdate_range("2026-01-01", periods=55).date)
        self.frame = pd.DataFrame({"Open": range(100,155), "Close":range(100,155)}, index=self.days)
        self.report = {"kind":"overlapping_signal_study_not_portfolio","end":str(self.days[-1]),"observations":[
            {"symbol":"TEST","strategy":"pullback","signal_date":str(self.days[49]),
             "entry_date":str(self.days[50]),"exit_date":str(self.days[54]),"net_return":.05}]}

    def test_bullish(self):
        self.assertEqual(regime(self.frame,self.days[49]),"bullish")

    def test_defensive(self):
        f=self.frame.copy()
        f["Close"]=range(155,100,-1)
        self.assertEqual(regime(f,self.days[49]),"defensive")

    def test_no_future_regime(self):
        self.frame.loc[self.days[50]:,"Close"]=1
        self.assertEqual(regime(self.frame,self.days[49]),"bullish")

    def test_missing_history(self):
        self.assertEqual(regime(self.frame,self.days[20]),"unknown")

    def test_paired_dates(self):
        r=compare(self.report,self.frame)
        self.assertEqual(r["summary"]["observations"],1)
        self.assertAlmostEqual(r["summary"]["mean_excess"],.05-(154/150-1))
        self.assertEqual(r["by_regime"]["bullish"]["observations"],1)

    def test_missing_exit(self):
        r=compare(self.report,self.frame.iloc[:-1])
        self.assertEqual(r["summary"]["observations"],0)
        self.assertEqual(len(r["missing"]),1)

    def test_unknown_not_bullish(self):
        f=self.frame.drop(self.days[49])
        r=compare(self.report,f)
        self.assertEqual(r["by_regime"]["unknown"]["observations"],1)

    def test_invalid_dates(self):
        self.report["observations"][0]["entry_date"]=str(self.days[49])
        with self.assertRaises(ValueError):
            compare(self.report,self.frame)


if __name__ == "__main__":
    unittest.main()
