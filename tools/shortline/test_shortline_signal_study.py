import unittest
from datetime import date
import pandas as pd
from shortline_signal_study import study, adjusted_price, normalize
from hk_us_pullback import PRIMARY


class SignalStudyTests(unittest.TestCase):
    def setUp(self):
        self.days = list(pd.bdate_range("2026-01-05", periods=5).date)
        self.frame = pd.DataFrame({"Open":[100,110,120,130,140], "Close":[100,110,120,130,140],
                                   "Adj Close":[50,55,60,65,70], "Volume":[1000]*5}, index=self.days)

    def scanner(self, market, tickers, limit, now, downloader, **kwargs):
        day = now.date()
        data = downloader(tickers)
        assert all(d <= day for d in data.index)
        return {"valid_data_count":len(tickers), "status":"complete",
                "candidates":[{"symbol":tickers[0], "strategy":PRIMARY, "bar_date":str(day)}]}

    def test_next_open_and_horizon(self):
        r=study("hk", {"5":self.frame}, self.days[0], self.days[-1], hold=2, fee_bps=0, scanner=self.scanner)
        self.assertEqual(len(r["observations"]),3)
        first=r["observations"][0]
        self.assertEqual(first["entry_date"],str(self.days[1]))
        self.assertEqual(first["exit_date"],str(self.days[2]))
        self.assertAlmostEqual(first["net_return"],120/110-1)
        self.assertEqual(r["summary"]["win_rate"],1)

    def test_fees_and_adjustment(self):
        r=study("hk", {"5":self.frame}, self.days[0], self.days[-1], hold=1, fee_bps=15, scanner=self.scanner)
        self.assertAlmostEqual(r["observations"][0]["net_return"],.9985/1.0015-1)
        self.assertEqual(adjusted_price(normalize(self.frame), self.days[1],"Open"),55)

    def test_missing_outcomes(self):
        self.frame.loc[self.days[1],"Open"]=float("nan")
        r=study("hk", {"5":self.frame},self.days[0],self.days[-1],hold=1,scanner=self.scanner)
        self.assertEqual(len(r["missing_outcomes"]),1)
        self.assertEqual(r["summary"]["observations"],3)

    def test_insufficient_coverage(self):
        def no_coverage(*args,**kwargs):
            r=self.scanner(*args,**kwargs)
            r["valid_data_count"]=0
            return r
        r=study("hk",{"5":self.frame},self.days[0],self.days[-1],hold=1,scanner=no_coverage)
        self.assertEqual(r["summary"]["observations"],0)
        self.assertIsNone(r["summary"]["win_rate"])
        self.assertTrue(all(x["status"]=="insufficient_coverage" for x in r["daily"]))

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            study("hk",{"5":self.frame},self.days[0],self.days[-1],hold=0)


if __name__ == "__main__":
    unittest.main()
