import unittest
from datetime import date, timedelta

import pandas as pd
from shortline_benchmark_sources import resolve
from shortline_portfolio_v21 import simulate, metrics, study

D = [date(2026, 6, 1)+timedelta(days=i) for i in range(5)]


def frame(values):
    return pd.DataFrame({"Open": values, "Close": values, "Adj Close": values,
                         "Volume": [100]*len(values)}, index=D[:len(values)])


def signal(day):
    return [{"symbol": "A", "strategy": "test"}] if day == D[0] else []


class PortfolioTests(unittest.TestCase):
    def test_nav_and_drawdown(self):
        r = simulate(D, {"A": frame([100,100,80,120,120])}, signal,
                     capital=1000, fraction=1, hold=3, fee_bps=0, slippage_bps=0)
        self.assertEqual([x["nav"] for x in r["daily"]], [1000,1000,800,1200,1200])
        self.assertAlmostEqual(r["metrics"]["max_drawdown"], .2)
        self.assertAlmostEqual(r["metrics"]["terminal_return"], .2)
        self.assertEqual(r["daily"][2]["market_value"], 800)
        self.assertAlmostEqual(r["daily"][2]["unrealized_pnl"], -200)

    def test_costs(self):
        r = simulate(D, {"A": frame([100]*5)}, signal, capital=1000, fraction=1,
                     hold=1, fee_bps=10, slippage_bps=10)
        self.assertAlmostEqual(r["daily"][-1]["nav"], 1000*(.999/1.001)**2)
        self.assertAlmostEqual(r["modeled_costs"], 1000-r["daily"][-1]["nav"])
        self.assertEqual(r["metrics"]["profit_factor"], 0)

    def test_missing_held_price_fails(self):
        with self.assertRaisesRegex(ValueError, "missing held close"):
            simulate(D, {"A": frame([100,100])}, signal, hold=3)

    def test_no_trade_metrics(self):
        r = simulate(D, {}, lambda day: [])
        self.assertEqual(r["metrics"]["max_drawdown"], 0)
        self.assertIsNone(r["metrics"]["sharpe"])
        self.assertIsNone(r["metrics"]["sortino"])
        self.assertIsNone(r["metrics"]["profit_factor"])

    def test_position_limit_and_no_same_day_cash_reuse(self):
        def signals(day):
            return [{"symbol": k, "strategy": "x"} for k in ("A","B")]
        r = simulate(D, {k:frame([100]*5) for k in ("A","B")}, signals,
                     max_positions=1, hold=2, fee_bps=0, slippage_bps=0)
        self.assertEqual(r["metrics"]["trades"], 2)
        self.assertEqual(r["skipped"]["position_limit"], 3)
        self.assertEqual(r["skipped"]["duplicate_open_symbol"], 1)

    def test_gap_stop(self):
        f = frame([100,100,80,120,120])
        f["High"], f["Low"] = f["Close"], f["Close"]
        def signals(day):
            return [{"symbol": "A", "strategy": "test", "atr_adjusted": 5}] if day == D[0] else []
        r = simulate(D, {"A": f}, signals, capital=1000, fraction=1,
                     hold=3, fee_bps=0, slippage_bps=0, stop_atr=2)
        self.assertEqual(r["trades"][0]["exit_reason"], "gap_stop")
        self.assertAlmostEqual(r["metrics"]["terminal_return"], -.2)

    def test_intraday_stop(self):
        f = frame([100]*5)
        f["High"], f["Low"] = 100, 100
        f.loc[D[1], "Low"] = 85
        r = simulate(D, {"A": f}, lambda day: [{"symbol": "A", "strategy": "test",
            "atr_adjusted": 5}] if day == D[0] else [], capital=1000, fraction=1,
            hold=3, fee_bps=0, slippage_bps=0, stop_atr=2)
        self.assertEqual(r["trades"][0]["exit_reason"], "intraday_stop")
        self.assertAlmostEqual(r["metrics"]["terminal_return"], -.1)

    def test_exit_target_and_ambiguous_bar(self):
        f = frame([100]*5)
        f["High"], f["Low"] = 100, 100
        f.loc[D[1], "High"] = 112
        def signals(day):
            return [{"symbol":"A","strategy":"x","atr_adjusted":5}] if day == D[0] else []
        def run():
            return simulate(D, {"A":f}, signals, hold=3, capital=1000, fraction=1,
                            fee_bps=0, slippage_bps=0, stop_atr=2, exit_mode="take_profit_2atr")
        self.assertEqual(run()["trades"][0]["exit_reason"], "intraday_target")
        self.assertAlmostEqual(run()["metrics"]["terminal_return"], .1)
        f.loc[D[1], "Low"] = 89
        self.assertEqual(run()["trades"][0]["exit_reason"], "intraday_stop")
        self.assertAlmostEqual(run()["metrics"]["terminal_return"], -.1)

    def test_exit_updates_next_session(self):
        f = frame([100,110,101,101,101])
        f.loc[D[1], "Open"] = 100
        f["High"] = f[["Open","Close"]].max(axis=1)
        f["Low"] = f[["Open","Close"]].min(axis=1)
        f.loc[D[1], "Low"] = 95
        f.loc[D[2], "Low"] = 99
        def signals(day):
            return [{"symbol":"A","strategy":"x","atr_adjusted":5}] if day == D[0] else []
        for mode in ("trail_close_2atr","breakeven_1atr"):
            r = simulate(D, {"A":f}, signals, hold=3, capital=1000, fraction=1,
                         fee_bps=0, slippage_bps=0, stop_atr=2, exit_mode=mode)
            self.assertEqual(r["trades"][0]["exit_date"],str(D[2]))
            self.assertEqual(r["trades"][0]["exit_reason"],"intraday_stop")
            self.assertAlmostEqual(r["metrics"]["terminal_return"],0)

    def test_exit_rejects_wrong_baseline(self):
        with self.assertRaises(ValueError):
            simulate(D, {}, lambda day: [], exit_mode="trail_close_2atr")

    def test_signal_history_and_low_coverage(self):
        def scanner(market, codes, limit, now, download, **kwargs):
            data = download(codes)
            self.assertLessEqual(max(data.index), now.date())
            return {"valid_data_count": 0, "candidates": []}
        r = study("us", {"AAPL": frame([100]*5)}, D, scanner=scanner,
                  resolver=lambda *args: (None, {"status": "unavailable"}), hold=1)
        self.assertEqual(r["status"], "insufficient_coverage")
        self.assertEqual(r["metrics"]["trades"], 0)

    def test_risk_ratios(self):
        r = metrics(100, [110,99,108.9], [10,-11,9.9])
        self.assertAlmostEqual(r["max_drawdown"], .1)
        self.assertAlmostEqual(r["profit_factor"], 19.9/11)
        self.assertGreater(r["sharpe"], 0)
        self.assertGreater(r["sortino"], 0)


class BenchmarkTests(unittest.TestCase):
    def test_exact_secondary_provider(self):
        f, m = resolve("hk","^HSTECH",D, fetch=lambda *a: frame([1]*4),
                       hk_fetch=lambda *a: frame([2]*5))
        self.assertEqual(m["status"], "exact")
        self.assertEqual(m["provider"], "akshare_eastmoney")
        self.assertEqual(len(f), 5)

    def test_proxy_is_not_index(self):
        def fetch(ticker,*args):
            return frame([1]*5) if ticker=="3067.HK" else frame([1]*4)
        f, m = resolve("hk","^HSTECH",D,fetch=fetch,hk_fetch=lambda *a: frame([1]*4), sina_fetch=lambda *a: frame([1]*4))
        self.assertEqual(m["status"], "proxy")
        self.assertEqual(m["symbol"], "3067.HK")
        self.assertEqual(len(m["attempts"]), 4)

    def test_missing_not_filled(self):
        f, m = resolve("us","^GSPC",D,fetch=lambda *a: frame([1]*4))
        self.assertIsNone(f)
        self.assertEqual(m["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
