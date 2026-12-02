import unittest
from shortline_diagnosis_v21 import diagnose, summarize


class DiagnosisTests(unittest.TestCase):
    def report(self):
        return {'kind':'daily_portfolio_research_v21', 'settings':{'capital':1000},
                'daily':[{'date':'2026-01-05','nav':1000}, {'date':'2026-01-06','nav':1010}, {'date':'2026-01-07','nav':990}],
                'modeled_costs':3, 'trades':[
                    dict(symbol='A',strategy='s',entry_date='2026-01-05',exit_date='2026-01-06',allocated=100,realized_pnl=10,exit_reason='time_exit',modeled_cost=1),
                    dict(symbol='A',strategy='s',entry_date='2026-01-07',exit_date='2026-01-07',allocated=200,realized_pnl=-20,exit_reason='gap_stop',modeled_cost=2)]}

    def test_groups_and_payoff(self):
        d = diagnose(self.report())
        self.assertEqual(d['total']['net_pnl'], -10)
        self.assertEqual(d['total']['profit_factor'], .5)
        self.assertEqual(d['total']['payoff_ratio'], 1)
        self.assertEqual(d['by_strategy']['s']['reentry_0_to_5']['net_pnl'], -20)
        self.assertEqual(d['by_strategy']['s']['holding_sessions:2']['trades'], 1)
        self.assertEqual(d['total']['top3_loss_share'], 1)

    def test_legacy_costs(self):
        r = self.report()
        del r['trades'][0]['modeled_cost']
        self.assertIsNone(diagnose(r)['total']['modeled_costs'])

    def test_reconciliation(self):
        r = self.report()
        r['daily'][-1]['nav'] = 999
        with self.assertRaises(ValueError): diagnose(r)

    def test_cost_reconciliation(self):
        r = self.report()
        r['modeled_costs'] = 99
        with self.assertRaises(ValueError): diagnose(r)

    def test_overlap(self):
        r = self.report()
        r['trades'][1]['entry_date'] = '2026-01-05'
        with self.assertRaises(ValueError): diagnose(r)

    def test_empty(self):
        self.assertIsNone(summarize([])['profit_factor'])
        self.assertIsNone(summarize([])['mean_net_return'])
