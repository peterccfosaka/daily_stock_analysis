import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
import pandas as pd
from hk_us_pullback import (evaluate, scan, symbol, completed_cutoff, POOLS,
                            pool_regime, fallback_order, BREAKOUT, RECOVERY, risk_indicators)

CUTOFF = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 17, tzinfo=ZoneInfo('Asia/Hong_Kong'))


def bars():
    close = [100 + i * .6 for i in range(30)] + [115.0]
    return pd.DataFrame({'Close': close, 'Adj Close': close, 'Volume': [1_000_000]*30+[500_000]}, index=pd.bdate_range(end=CUTOFF, periods=31))


class PullbackTests(unittest.TestCase):
    def test_expanded_pools_and_batches(self):
        for market, pool in POOLS.items():
            self.assertEqual(len(pool), 60)
            self.assertEqual(len({symbol(t, market) for t in pool}), 60)
            calls = []
            def download(batch, **kwargs):
                calls.append(len(batch))
                return pd.concat({ticker: bars() for ticker in batch}, axis=1)
            result = scan(market, pool, 5, NOW, download)
            self.assertEqual(calls, [10] * 6)
            self.assertEqual(result["universe_size"], 60)
            self.assertLessEqual(len(result["candidates"]), 5)

    def test_pool_regime_boundaries(self):
        self.assertEqual(pool_regime(.34, 60, 60), "defensive")
        self.assertEqual(pool_regime(.35, 60, 60), "mixed")
        self.assertEqual(pool_regime(.60, 48, 60), "constructive")
        self.assertEqual(pool_regime(.80, 47, 60), "insufficient_coverage")
        self.assertEqual(pool_regime(.90, 5, 5), "small_sample")

    def test_fallback_regime_order(self):
        options = {BREAKOUT: [1, 2, 3], RECOVERY: [1]}
        self.assertEqual(fallback_order("defensive", options), [RECOVERY])
        self.assertEqual(fallback_order("mixed", options), [RECOVERY, BREAKOUT])
        self.assertEqual(fallback_order("constructive", options), [BREAKOUT, RECOVERY])
        self.assertEqual(fallback_order("insufficient_coverage", options), [])
        self.assertEqual(fallback_order("small_sample", options), [BREAKOUT, RECOVERY])

    def test_fallback_fill_and_dedup(self):
        from unittest.mock import patch
        import hk_us_pullback as engine
        def download(batch, **kwargs):
            return pd.concat({ticker: bars() for ticker in batch}, axis=1)
        def fake_alternative(f, strategy):
            code = f["symbol"]
            allowed = {RECOVERY: {"0001.HK", "0002.HK"},
                       BREAKOUT: {"0002.HK", "0003.HK", "0004.HK"}}
            if code in allowed[strategy]:
                return {"symbol": code, "score": 50, "strategy": strategy, "signal": "qualified"}
        with patch.object(engine, "_strict", return_value=(None, "trend_filter")), \
                patch.object(engine, "pool_regime", return_value="mixed"), \
                patch.object(engine, "_alternative", side_effect=fake_alternative):
            result = scan("hk", ["1", "2", "3", "4"], 5, NOW, download)
        self.assertEqual(result["selected_fallbacks"], [RECOVERY, BREAKOUT])
        self.assertEqual([r["symbol"] for r in result["candidates"]],
                         ["0001.HK", "0002.HK", "0003.HK", "0004.HK"])
        self.assertEqual(result["qualified_count"], 4)

    def test_risk_indicators_known_atr_and_rsi(self):
        h = bars()
        h["Close"] = h["Adj Close"] = list(range(100, 131))
        h["High"], h["Low"] = h["Close"] + 2, h["Close"] - 2
        r = risk_indicators(h, h)
        self.assertEqual(r["rsi14"], 100)
        self.assertEqual(r["atr14_raw"], 4)
        self.assertEqual(r["illustrative_stop"], 122)
        self.assertEqual(r["prior20_resistance"], 131)
        self.assertEqual(r["reward_risk_ratio"], .12)
        self.assertIsNone(r["macd_signal_adjusted"])

    def test_risk_indicators_macd_and_flat_rsi(self):
        h = bars().reindex(pd.bdate_range(end=CUTOFF, periods=40))
        h["Close"] = h["Adj Close"] = 100.
        h["High"], h["Low"] = 102., 98.
        r = risk_indicators(h, h)
        self.assertEqual(r["rsi14"], 50)
        self.assertEqual(r["macd_histogram_adjusted"], 0)
        self.assertEqual(r["atr14_raw"], 4)

    def test_risk_indicators_invalid_ohlc(self):
        h = bars()
        h["High"], h["Low"] = h["Close"] - 1, h["Close"] + 1
        r = risk_indicators(h, h)
        self.assertIsNone(r["atr14_raw"])
        self.assertIsNone(r["illustrative_stop"])
        self.assertEqual(r["risk_status"], "missing_or_invalid_ohlc")

    def test_risk_no_overhead_resistance(self):
        h = bars()
        h["Close"] = h["Adj Close"] = list(range(100, 131))
        h["High"] = h["Low"] = h["Close"]
        r = risk_indicators(h, h)
        self.assertIsNone(r["reward_risk_ratio"])
        self.assertEqual(r["risk_status"], "no_overhead_resistance")

    def test_risk_adjusted_scale(self):
        h = bars()
        h["Adj Close"] = list(range(100, 131))
        h["Close"] = 2 * h["Adj Close"]
        h["High"], h["Low"] = h["Close"] + 4, h["Close"] - 4
        r = risk_indicators(h, h)
        self.assertEqual(r["atr14_raw"], 8)
        self.assertEqual(r["illustrative_stop"], 244)

    def test_data_failure_symbol(self):
        r = scan("hk", ["5"], 5, NOW, lambda *a, **k: pd.DataFrame())
        self.assertEqual(r["data_failures"], {"0005.HK": "missing_columns"})

    def test_codes(self):
        self.assertEqual(symbol('hk01810', 'hk'), '1810.HK')
        self.assertEqual(symbol('5', 'hk'), '0005.HK')
        self.assertEqual(symbol('nvda', 'us'), 'NVDA')
        with self.assertRaises(ValueError): symbol('NVDA', 'hk')

    def test_pass(self):
        result, reason = evaluate(bars(), '1810.HK', 'hk', CUTOFF)
        self.assertEqual(reason, 'passed')
        self.assertEqual(result['volume_ratio_prior20'], .5)
        self.assertTrue(0 <= result['score'] <= 100)

    def test_high_volume(self):
        h = bars(); h.iloc[-1, h.columns.get_loc('Volume')] = 1_200_000
        self.assertEqual(evaluate(h, '1810.HK', 'hk', CUTOFF)[1], 'volume_filter')

    def test_downtrend(self):
        h = bars(); h['Adj Close'] = list(range(150, 119, -1))
        self.assertEqual(evaluate(h, '1810.HK', 'hk', CUTOFF)[1], 'trend_filter')

    def test_stale(self):
        h = bars(); h.index -= pd.Timedelta(days=8)
        self.assertEqual(evaluate(h, '1810.HK', 'hk', CUTOFF)[1], 'stale_data')

    def test_future_bar_excluded(self):
        h = bars(); future = h.iloc[[-1]].copy(); future.index = [pd.Timestamp('2026-12-01')]
        future['Adj Close'] = 9999
        self.assertEqual(evaluate(h, '1810.HK', 'hk', CUTOFF), evaluate(pd.concat([h, future]), '1810.HK', 'hk', CUTOFF))

    def test_before_close(self):
        self.assertEqual(completed_cutoff('hk', NOW.replace(hour=14)), date(2026, 11, 29))
        self.assertEqual(completed_cutoff('hk', NOW), CUTOFF)
        self.assertEqual(completed_cutoff('us', NOW), date(2026, 11, 29))

    def test_rank_limit_and_dedup(self):
        def download(batch, **kwargs): return pd.concat({t: bars() for t in batch}, axis=1)
        r = scan('hk', ['5', '0005', '700', '1810', '388', '939', '941'], 5, NOW, download)
        self.assertEqual(r['universe_size'], 6)
        self.assertEqual(r['passed'], 6)
        self.assertEqual(len(r['candidates']), 5)
        self.assertEqual(r['candidates'][0]['symbol'], '0005.HK')

    def test_empty(self):
        def download(batch, **kwargs): return pd.DataFrame()
        r = scan('hk', ['5'], 5, NOW, download)
        self.assertEqual(r['candidates'], [])
        self.assertEqual(r['diagnostics'], {'missing_columns': 1})
        self.assertEqual(r['status'], 'data_unavailable')

    def test_download_failure(self):
        def download(batch, **kwargs): raise RuntimeError('offline')
        r = scan('us', ['NVDA'], 5, NOW, download)
        self.assertEqual(r['diagnostics'], {'download_error': 1})


    def test_adaptive_breakout(self):
        h = bars()
        h.iloc[-1, h.columns.get_loc('Close')] = 119.0
        h.iloc[-1, h.columns.get_loc('Adj Close')] = 119.0
        h.iloc[-1, h.columns.get_loc('Volume')] = 2_000_000
        def download(batch, **kwargs): return pd.concat({t: h for t in batch}, axis=1)
        r = scan('hk', ['5'], 5, NOW, download)
        self.assertEqual(r['passed'], 0)
        self.assertEqual(r['selected_fallback'], 'volume_breakout_pilot')
        self.assertEqual(r['candidates'][0]['signal'], 'qualified')
        self.assertEqual(r['qualified_count'], 1)
        strict = scan('hk', ['5'], 5, NOW, download, adaptive=False)
        self.assertEqual(strict['candidates'], [])

    def test_near_miss_not_qualified(self):
        h = bars()
        h.iloc[-1, h.columns.get_loc('Volume')] = 900_000
        def download(batch, **kwargs): return pd.concat({t: h for t in batch}, axis=1)
        r = scan('hk', ['5'], 5, NOW, download)
        self.assertEqual(r['candidates'], [])
        self.assertEqual(r['watchlist'][0]['signal'], 'watch_only')
        self.assertIn('volume_not_contracting', r['watchlist'][0]['unmet_conditions'])

    def test_weak_trend_no_forced_candidates(self):
        h = bars()
        h['Adj Close'] = list(range(150,119,-1))
        def download(batch, **kwargs): return pd.concat({t: h for t in batch}, axis=1)
        r = scan('hk', ['5'], 5, NOW, download)
        self.assertEqual(r['candidates'], [])
        self.assertEqual(r['watchlist'], [])

    def test_missing_data_no_fallback(self):
        r = scan('hk', ['5'], 5, NOW, lambda *a, **k: pd.DataFrame())
        self.assertEqual(r['status'], 'data_unavailable')
        self.assertIsNone(r['selected_fallback'])
        self.assertEqual(r['watchlist'], [])


    def test_manual_breakout(self):
        h = bars()
        h.loc[h.index[-1], ['Close', 'Adj Close']] = 119.0
        h.loc[h.index[-1], 'Volume'] = 2_000_000
        def download(batch, **kwargs): return pd.concat({t: h for t in batch}, axis=1)
        r = scan('hk', ['5'], 5, NOW, download, strategy='volume_breakout_pilot')
        self.assertFalse(r['adaptive'])
        self.assertEqual(r['strategy'], 'volume_breakout_pilot')
        self.assertEqual(r['qualified_count'], 1)
        self.assertIsNone(r['selected_fallback'])
        self.assertEqual(r['watchlist'], [])

    def test_auto_keeps_primary_identity(self):
        r = scan('hk', ['5'], 5, NOW, lambda batch, **kw: pd.concat({t: bars() for t in batch}, axis=1))
        self.assertEqual(r['strategy'], 'shrink_pullback_pilot')

    def test_invalid_manual_strategy(self):
        with self.assertRaises(ValueError):
            scan('hk', ['5'], strategy='unknown')


if __name__ == '__main__':
    unittest.main()
