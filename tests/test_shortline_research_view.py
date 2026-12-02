import json
import tempfile
import unittest
from pathlib import Path
from src.shortline_research_view import dashboard


class ResearchViewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def save(self, name, data):
        p = self.root / name
        p.write_text(json.dumps(data))
        return p

    def portfolio(self):
        return {'kind': 'daily_portfolio_research_v21', 'market': 'hk', 'status': 'partial_data',
                'metrics': {'terminal_return': -.01, 'sharpe': None},
                'daily': [{'date': '2026-11-30', 'nav': 99, 'cash': 49, 'market_value': 50, 'drawdown': -.01}],
                'benchmarks': {'^HSTECH': {'status': 'unavailable'}}, 'secret': 'do not expose'}

    def test_missing_is_not_zero(self):
        d = dashboard(self.root, 'hk')
        self.assertTrue(d['research_only'])
        self.assertEqual(d['reports']['portfolio']['state'], 'missing')
        self.assertIsNone(d['reports']['portfolio']['data'])

    def test_portfolio_read_only(self):
        p = self.save('hk_portfolio_v21.json', self.portfolio())
        before = p.read_bytes()
        d = dashboard(self.root, 'hk')['reports']['portfolio']['data']
        self.assertEqual(d['daily'][0]['nav'], 99)
        self.assertEqual(d['status'], 'partial_data')
        self.assertIsNone(d['metrics']['sharpe'])
        self.assertEqual(d['benchmarks']['^HSTECH']['status'], 'unavailable')
        self.assertNotIn('secret', d)
        self.assertEqual(p.read_bytes(), before)

    def test_wrong_market_and_invalid_nav(self):
        d = self.portfolio()
        d['market'] = 'us'
        self.save('hk_portfolio_v21.json', d)
        self.assertEqual(dashboard(self.root, 'hk')['reports']['portfolio']['state'], 'invalid')
        d['market'] = 'hk'
        d['daily'][0]['nav'] = 101
        self.save('hk_portfolio_v21.json', d)
        self.assertEqual(dashboard(self.root, 'hk')['reports']['portfolio']['state'], 'invalid')

    def test_no_path_traversal_or_symlink(self):
        with self.assertRaises(ValueError):
            dashboard(self.root, '../hk')
        target = self.save('other.json', self.portfolio())
        (self.root / 'hk_portfolio_v21.json').symlink_to(target)
        self.assertEqual(dashboard(self.root, 'hk')['reports']['portfolio']['state'], 'invalid')

    def test_scenario_no_trade_is_not_missing_report(self):
        self.save('hk_cost_stress_v21.json', {'kind': 'walkforward_cost_stress_v21', 'market': 'hk',
                  'scenarios': {'100': {'baseline': {'metrics': {'terminal_return': -.04}},
                                        'adaptive': {'metrics': {'terminal_return': 0, 'trades': 0}}}}})
        d = dashboard(self.root, 'hk')['reports']['cost_stress']['data']['scenarios']['100% adaptive']
        self.assertEqual(d['metrics']['trades'], 0)
        self.assertIsNone(d['metrics']['profit_factor'])

    def test_malformed_isolated(self):
        (self.root / 'hk_portfolio_v21.json').write_text('{')
        self.save('hk_attribution_v21.json', {'kind': 'portfolio_attribution_v21', 'market': 'hk',
                                            'by_strategy': {'s': {'net_pnl': -10}}})
        d = dashboard(self.root, 'hk')['reports']
        self.assertEqual(d['portfolio']['state'], 'invalid')
        self.assertEqual(d['attribution']['data']['by_strategy']['s']['net_pnl'], -10)
