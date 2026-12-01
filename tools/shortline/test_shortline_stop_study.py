import unittest
import pandas as pd
from shortline_signal_study import stop_scenario, study
from hk_us_pullback import PRIMARY


class StopScenarioTests(unittest.TestCase):
    def setUp(self):
        self.days = list(pd.bdate_range("2026-01-05", periods=4).date)
        self.frame = pd.DataFrame({"Open":[100,100,96,100], "High":[105,104,101,105],
                                   "Low":[95,97,94,98], "Close":[100,101,100,104],
                                   "Adj Close":[50,50.5,50,52], "Volume":[1000]*4}, index=self.days)

    def run_stop(self):
        return stop_scenario(self.frame, self.days[0], self.days[1:], 2, 2)

    def test_gap_stop(self):
        self.frame.loc[self.days[2],"Open"]=92
        self.frame.loc[self.days[2],"Low"]=91
        r=self.run_stop()
        self.assertEqual(r["exit_reason"],"gap_stop")
        self.assertAlmostEqual(r["exit_price"],46)

    def test_intraday_stop(self):
        self.frame.loc[self.days[2],"Open"]=98
        r=self.run_stop()
        self.assertEqual(r["exit_reason"],"intraday_stop")
        self.assertAlmostEqual(r["exit_price"],48)

    def test_time_exit(self):
        self.frame.loc[self.days[2],["Open","Low"]]=[99,98]
        r=self.run_stop()
        self.assertEqual(r["exit_reason"],"time_exit")
        self.assertAlmostEqual(r["exit_price"],52)

    def test_invalid_ohlc(self):
        self.frame.loc[self.days[1],"Low"]=102
        self.assertIsNone(self.run_stop())

    def test_paired_baseline(self):
        def scanner(market,tickers,limit,now,downloader,**kwargs):
            return {"valid_data_count":1,"status":"complete","candidates":[
                {"symbol":tickers[0],"strategy":PRIMARY,"bar_date":str(now.date()),"atr14_raw":2}]}
        r=study("hk",{"5":self.frame},self.days[0],self.days[-1],hold=3,fee_bps=0,scanner=scanner,stop_atr=2)
        c=r["stop_comparison"]["paired"]
        self.assertEqual(c["baseline"]["observations"],1)
        self.assertAlmostEqual(c["baseline"]["mean_net_return"],.04)
        self.assertAlmostEqual(c["with_stop"]["mean_net_return"],-.04)
        self.assertEqual(c["stop_exits"],1)

    def test_missing_atr(self):
        self.assertIsNone(stop_scenario(self.frame,self.days[0],self.days[1:],None))


if __name__ == "__main__":
    unittest.main()
