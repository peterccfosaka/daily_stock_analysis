import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
import pandas as pd
from hk_us_pullback import evaluate, scan, symbol, completed_cutoff

CUTOFF = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 17, tzinfo=ZoneInfo('Asia/Hong_Kong'))


def bars():
    close = [100 + i * .6 for i in range(30)] + [115.0]
    return pd.DataFrame({'Close': close, 'Adj Close': close, 'Volume': [1_000_000]*30+[500_000]}, index=pd.bdate_range(end=CUTOFF, periods=31))


class PullbackTests(unittest.TestCase):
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
