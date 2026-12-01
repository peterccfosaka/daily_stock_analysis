import unittest
from shortline_capital_study import simulate


def row(symbol='A', entry='2026-01-02', exit='2026-01-03', ret=.1, strategy='x'):
    return dict(symbol=symbol, signal_date='2026-01-01', entry_date=entry,
                exit_date=exit, stock_net=ret, strategy=strategy)


class CapitalTests(unittest.TestCase):
    def test_net_cash(self):
        self.assertAlmostEqual(simulate([row()])['ending_cash'], 101000)

    def test_no_trades(self):
        self.assertEqual(simulate([])['terminal_return'], 0)

    def test_same_day_no_reuse(self):
        result = simulate([row(), row('B', '2026-01-03', '2026-01-04')], fraction=1, max_positions=2)
        self.assertEqual(result['executed'], 1)
        self.assertEqual(result['skipped']['insufficient_cash'], 1)

    def test_duplicate_open_symbol(self):
        result = simulate([row(), row(strategy='y')])
        self.assertEqual(result['skipped']['duplicate_open_symbol'], 1)

    def test_position_cap(self):
        result = simulate([row(str(i)) for i in range(6)])
        self.assertEqual(result['executed'], 5)
        self.assertAlmostEqual(result['peak_cost_basis_exposure'], .5)

    def test_loss(self):
        self.assertAlmostEqual(simulate([row(ret=-1)])['ending_cash'], 90000)

    def test_invalid_return(self):
        with self.assertRaises(ValueError):
            simulate([row(ret=float('nan'))])

    def test_duplicate_signal(self):
        with self.assertRaises(ValueError):
            simulate([row(), row()])

    def test_order_invariant(self):
        a, b = row('B'), row('A')
        self.assertEqual(simulate([a,b], max_positions=1), simulate([b,a], max_positions=1))
