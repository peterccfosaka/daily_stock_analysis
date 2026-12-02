import unittest
from datetime import date, timedelta
import pandas as pd

from shortline_benchmark_sources import resolve
from shortline_research_v21 import (attribution, market_features, allowed, run,
                                    regime_allowed, market_volatility)

D = [date(2026, 1, 1)+timedelta(days=i) for i in range(60)]

def frame(values):
    return pd.DataFrame({"Open": values, "Close": values, "Adj Close": values,
                         "Volume": [100]*len(values)}, index=D[:len(values)])

def unavailable(*args):
    raise ValueError("offline fixture")

class ResearchTests(unittest.TestCase):
    def test_yahoo_alias(self):
        def fetch(ticker, *args):
            return frame([100]*60) if ticker == "HSTECH.HK" else frame([100]*3)
        _, m = resolve("hk", "^HSTECH", D, fetch=fetch, hk_fetch=unavailable, sina_fetch=unavailable)
        self.assertEqual((m["status"], m["symbol"]), ("exact", "HSTECH.HK"))

    def test_sina_exact(self):
        _, m = resolve("hk", "^HSTECH", D, fetch=unavailable,
                       hk_fetch=unavailable, sina_fetch=lambda *a: frame([100]*60))
        self.assertEqual((m["status"], m["provider"]), ("exact", "akshare_sina"))

    def test_second_proxy(self):
        def fetch(ticker, *args):
            return frame([100]*60) if ticker == "3033.HK" else frame([100]*3)
        _, m = resolve("hk", "^HSTECH", D, fetch=fetch, hk_fetch=unavailable, sina_fetch=unavailable)
        self.assertEqual((m["status"], m["symbol"]), ("proxy", "3033.HK"))

    def test_reject_missing_session(self):
        _, m = resolve("hk", "^HSTECH", D, fetch=lambda *a: frame([100]*59),
                       hk_fetch=unavailable, sina_fetch=unavailable)
        self.assertEqual(m["status"], "unavailable")

    def test_features_no_future(self):
        f, b = frame([100+i*2 for i in range(60)]), frame([100+i for i in range(60)])
        expected = market_features(f,b,D,D[49])
        self.assertGreater(expected[0], 0)
        self.assertEqual(expected[1], "bullish")
        f.loc[D[59], "Adj Close"] = 1
        b.loc[D[59], "Close"] = 1
        self.assertEqual(expected, market_features(f,b,D,D[49]))
        self.assertEqual(market_features(f,b,D,D[48]), (None,"unknown"))
        self.assertIsNone(market_features(f.drop(D[40]),b,D,D[49])[0])

    def test_gates_fail_closed(self):
        self.assertFalse(allowed({},None,"unknown","relative_strength"))
        self.assertFalse(allowed({},None,"unknown","non_defensive"))
        self.assertFalse(allowed({"reward_risk_ratio":1.49},None,"mixed","reward_risk"))
        self.assertTrue(allowed({"reward_risk_ratio":1.5},None,"mixed","reward_risk"))

    def test_attribution(self):
        report = {"kind":"daily_portfolio_research_v21","settings":{"capital":1000},
                  "daily":[{"date":str(d),"nav":1005} for d in D[:5]],
                  "trades":[{"symbol":"A","strategy":"x","entry_date":str(D[0]),
                             "exit_date":str(D[1]),"allocated":100,"realized_pnl":10,"exit_reason":"time_exit"},
                            {"symbol":"A","strategy":"y","entry_date":str(D[2]),
                             "exit_date":str(D[3]),"allocated":100,"realized_pnl":-5,"exit_reason":"gap_stop"}],
                  "modeled_costs":2,"skipped":{}}
        r = attribution(report)
        self.assertEqual(r["net_pnl"],5)
        self.assertEqual(r["reentries_within_5_sessions"],1)
        self.assertAlmostEqual(r["by_strategy"]["x"]["capital_return_contribution"],.01)
        report["daily"][-1]["nav"] = 1010
        with self.assertRaises(ValueError):
            attribution(report)

    def test_replay_costs_and_no_proxy_gate(self):
        def resolver(m,index,days,csv):
            return frame([100]*60).loc[days], {"status":"proxy","provider":"fixture"}
        calls = []
        def scanner(m,codes,n,now,download,**kwargs):
            calls.append(now.date())
            return {"valid_data_count":1,"candidates":[{"symbol":"AAPL","bar_date":str(now.date()),
                     "signal":"qualified","strategy":"x","reward_risk_ratio":1.0}]}
        r = run("us",{"AAPL":frame([100]*60)},D[50:],D,resolver=resolver,scanner=scanner,
                hold=1,fee_bps=15,slippage_bps=5)
        self.assertEqual(len(calls),len(set(calls)))
        self.assertLess(r["baseline"]["metrics"]["terminal_return"],0)
        self.assertAlmostEqual(r["scenarios"]["zero_cost"]["metrics"]["terminal_return"],0)
        self.assertEqual(r["scenarios"]["reward_risk"]["metrics"]["trades"],0)
        self.assertEqual(r["scenarios"]["relative_strength"]["status"],"unavailable")
        x = r["baseline"]["attribution"]
        self.assertAlmostEqual(x["by_strategy"]["x"]["modeled_costs"], x["modeled_costs"])
        self.assertIn("unknown", r["baseline"]["by_strategy_regime"]["x"])

    def test_entry_study_uses_same_signals_and_costs(self):
        def resolver(m,index,days,csv):
            return frame([100]*60).loc[days], {"status":"proxy","provider":"fixture"}
        calls = []
        def scanner(m,codes,n,now,download,**kwargs):
            calls.append(now.date())
            return {"valid_data_count":1,"candidates":[{"symbol":"AAPL","bar_date":str(now.date()),
                     "signal":"qualified","strategy":"x","atr_pct":4,
                     "macd_histogram_adjusted":1,"rsi14":55}]}
        r = run("us",{"AAPL":frame([100]*60)},D[50:],D,resolver=resolver,scanner=scanner,
                hold=1,fee_bps=15,slippage_bps=5,entry_study=True)
        self.assertEqual(len(calls),len(set(calls)))
        self.assertEqual(r["kind"],"portfolio_entry_experiments_v21")
        self.assertEqual(set(r["scenarios"]),{"entry_atr_cap","entry_momentum","entry_rsi_band"})
        self.assertGreater(r["baseline"]["metrics"]["trades"],0)
        self.assertEqual(r["scenarios"]["entry_atr_cap"]["metrics"]["trades"],0)
        self.assertEqual(r["scenarios"]["entry_momentum"]["metrics"],r["baseline"]["metrics"])
        self.assertEqual(r["scenarios"]["entry_rsi_band"]["metrics"],r["baseline"]["metrics"])

    def test_exit_study_reuses_candidates(self):
        f = frame([100]*60)
        f["High"], f["Low"] = 100, 100
        calls = []
        def scanner(m,codes,n,now,download,**kwargs):
            calls.append(now.date())
            return {"valid_data_count":1,"candidates":[{"symbol":"AAPL","bar_date":str(now.date()),
                     "signal":"qualified","strategy":"x","atr14_raw":2}]}
        def resolver(m,index,days,csv):
            return f.loc[days], {"status":"proxy","provider":"fixture"}
        r = run("us",{"AAPL":f},D[50:],D,resolver=resolver,scanner=scanner,
                hold=2,stop_atr=2,fee_bps=15,slippage_bps=5,exit_study=True)
        self.assertEqual(len(calls),len(set(calls)))
        self.assertEqual(r["kind"],"portfolio_exit_experiments_v21")
        self.assertGreater(r["baseline"]["metrics"]["trades"],0)
        self.assertEqual(set(r["scenarios"]),{"take_profit_2atr","trail_close_2atr","breakeven_1atr"})
        for scenario in r["scenarios"].values():
            self.assertEqual(scenario["metrics"],r["baseline"]["metrics"])

    def test_fixed_regime_pairing(self):
        p = {"strategy": "shrink_pullback_pilot"}
        b = {"strategy": "volume_breakout_pilot"}
        r = {"strategy": "trend_recovery_pilot"}
        for row in (p, b, r):
            for regime in ("defensive", "unknown", "unexpected"):
                self.assertFalse(regime_allowed(row, regime, .1, "regime_pair"))
        self.assertTrue(regime_allowed(p, "bullish", None, "regime_pair"))
        self.assertTrue(regime_allowed(b, "bullish", .1, "regime_pair"))
        self.assertFalse(regime_allowed(r, "bullish", .1, "regime_pair"))
        self.assertTrue(regime_allowed(r, "mixed", .1, "regime_pair"))
        self.assertFalse(regime_allowed(p, "mixed", .1, "regime_pair"))
        self.assertFalse(regime_allowed({}, "mixed", .1, "regime_pair"))
        for vol in (None, float("nan"), float("inf"), -.1, .30, .5):
            self.assertFalse(regime_allowed(p, "bullish", vol, "regime_pair_volcap"))
        self.assertTrue(regime_allowed(p, "bullish", .299, "regime_pair_volcap"))
        with self.assertRaises(ValueError):
            regime_allowed(p, "bullish", .1, "invalid")

    def test_market_volatility_exact_completed_sessions(self):
        f = frame([100+i for i in range(60)])
        result = market_volatility(f, D, D[49])
        self.assertGreater(result, 0)
        f.loc[D[59], "Close"] = 10000
        self.assertEqual(result, market_volatility(f, D, D[49]))
        self.assertIsNone(market_volatility(f.drop(D[40]), D, D[49]))
        self.assertIsNone(market_volatility(f, D, D[19]))
        f.loc[D[40], "Close"] = float("nan")
        self.assertIsNone(market_volatility(f, D, D[49]))

    def test_regime_study_reuses_signals_and_fails_closed(self):
        stock = frame([100]*60)
        stock["High"], stock["Low"] = 100, 100
        index = frame([100+i for i in range(60)])
        calls = []
        def scanner(m,codes,n,now,download,**kwargs):
            calls.append(now.date())
            return {"valid_data_count":1,"candidates":[
                {"symbol":"AAPL","bar_date":str(now.date()),"signal":"qualified",
                 "strategy":"shrink_pullback_pilot","atr14_raw":2}]}
        def exact(m,index_name,days,csv):
            return index.loc[days], {"status":"exact","provider":"fixture"}
        def proxy(m,index_name,days,csv):
            return index.loc[days], {"status":"proxy","provider":"fixture"}
        args = dict(scanner=scanner, regime_study=True, hold=2, stop_atr=2,
                    fee_bps=15, slippage_bps=5)
        result = run("us",{"AAPL":stock},D[50:],D,resolver=exact,**args)
        self.assertEqual(len(calls),len(set(calls)))
        self.assertEqual(result["kind"],"portfolio_regime_experiments_v21")
        self.assertEqual(set(result["scenarios"]),
            {"regime_pair","regime_pair_volcap","regime_pair_take_profit"})
        self.assertGreater(result["baseline"]["metrics"]["trades"],0)
        for case in result["scenarios"].values():
            self.assertEqual(case["metrics"],result["baseline"]["metrics"])
            self.assertGreater(case["gate_counts"]["regime:bullish"],0)
        calls.clear()
        blocked = run("us",{"AAPL":stock},D[50:],D,resolver=proxy,**args)
        self.assertGreater(blocked["baseline"]["metrics"]["trades"],0)
        self.assertTrue(all(x["status"]=="unavailable" for x in blocked["scenarios"].values()))


if __name__ == "__main__":
    unittest.main()
