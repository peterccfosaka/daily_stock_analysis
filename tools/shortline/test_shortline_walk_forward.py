import unittest
from datetime import date, timedelta
from shortline_walk_forward import evaluate


class WalkForwardTests(unittest.TestCase):
    def setUp(self):
        self.start = date(2026,1,1)
        self.rows = [self.row(i, j) for i in range(10,20) for j in range(2)]
        self.rows.append(self.row(60,0,net=-.1))
        self.report = {"market":"us","start":str(self.start),"end":str(self.start+timedelta(days=100)),
                       "benchmarks":{"^GSPC":{"observations":self.rows,"missing":[]}}}

    def row(self,i,j,net=.02,regime="bullish",hold=5):
        return {"symbol":str(j),"strategy":"breakout","regime":regime,
                "signal_date":str(self.start+timedelta(days=i)),
                "entry_date":str(self.start+timedelta(days=i+1)),
                "exit_date":str(self.start+timedelta(days=i+hold)),
                "stock_net":net,"excess":net-.005}

    def test_select_uses_training_not_test_return(self):
        r=evaluate(self.report)
        self.assertEqual(r["selected"]["observations"],1)
        self.assertEqual(r["selected"]["mean_net"],-.1)

    def test_insufficient_signals(self):
        self.rows.pop(0)
        self.assertEqual(evaluate(self.report)["selected"]["observations"],0)

    def test_excludes_unfinished_training(self):
        self.rows[0]["exit_date"]=str(self.start+timedelta(days=60))
        self.assertEqual(evaluate(self.report)["selected"]["observations"],0)

    def test_unknown_regime_not_selected(self):
        self.rows[-1]["regime"]="unknown"
        self.assertEqual(evaluate(self.report)["selected"]["observations"],0)

    def test_no_positive_excess(self):
        for r in self.rows:
            r["excess"]=-.01
        self.assertEqual(evaluate(self.report)["selected"]["observations"],0)

    def test_no_benchmark_substitution(self):
        self.report["benchmarks"]={"^IXIC":{"observations":self.rows}}
        with self.assertRaises(ValueError):
            evaluate(self.report)

    def test_duplicate_rejected(self):
        self.rows.append(dict(self.rows[0]))
        with self.assertRaises(ValueError):
            evaluate(self.report)

    def test_empty_selection_is_null_not_zero_return(self):
        self.rows.clear()
        self.assertIsNone(evaluate(self.report)["selected"]["mean_net"])


if __name__=="__main__":
    unittest.main()
