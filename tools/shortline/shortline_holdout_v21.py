"""Step 16A: prospective, frozen research protocol. No live policy changes."""
import argparse
import json
import math
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

FROZEN_COMMIT = "fedfe03cdc204dfc86d0b5e04f70e5e9510d5415"
START = date(2026, 12, 3)
END = date(2027, 3, 31)
FIRST_RUN = date(2027, 4, 1)
CANDIDATES = {"hk": "regime_pair", "us": "regime_pair_take_profit"}
INDEXES = {"hk": ("^HSI", "^HSTECH"), "us": ("^GSPC", "^IXIC")}
SETTINGS = {"capital": 100000., "fraction": .1, "max_positions": 5,
            "hold": 5, "stop_atr": 2, "fee_bps": 15., "slippage_bps": 5.}
THRESHOLDS = {"min_daily_observations": 60, "min_trades": 30,
              "max_drawdown": .05, "sharpe": 1., "sortino": 1.5,
              "profit_factor": 1.3}

def protocol():
    return {"kind": "prospective_protocol_v21", "frozen_commit": FROZEN_COMMIT,
            "start": str(START), "end": str(END), "first_run_utc": str(FIRST_RUN),
            "candidates": CANDIDATES, "settings": SETTINGS, "thresholds": THRESHOLDS,
            "rules": ["positive net return and improvement over baseline",
                      "both market benchmarks must be exact and not user CSV",
                      "fixed candidate per market; no winner selection on holdout",
                      "insufficient trades or coverage is inconclusive",
                      "no live promotion; cost stress and benchmark excess need separate review",
                      "current frozen universe, revised vendor histories and assumed fills remain limitations"]}

def finite(x):
    return type(x) in (float, int) and math.isfinite(x)

def ready(today):
    if today < FIRST_RUN:
        raise ValueError("prospective window has not ended; no partial acceptance")

def assess(report, market):
    if market not in CANDIDATES or report.get("market") != market or report.get("kind") != "portfolio_regime_experiments_v21":
        raise ValueError("wrong market or report kind")
    start, end = date.fromisoformat(report["start"]), date.fromisoformat(report["end"])
    if not START <= start <= START.replace(day=10) or not date(2027, 3, 25) <= end <= END:
        raise ValueError("unexpected report window")
    baseline = report["baseline"]
    selected = report["scenarios"][CANDIDATES[market]]
    reasons = []
    for index in INDEXES[market]:
        meta = report.get("benchmarks", {}).get(index, {})
        if meta.get("status") != "exact" or meta.get("provider") in (None, "user_csv"):
            reasons.append("untrusted benchmark: "+index)
    hist = report.get("benchmark_history", {})
    if hist.get("status") != "exact" or hist.get("provider") in (None, "user_csv"):
        reasons.append("untrusted benchmark warmup")
    for name, case in (("baseline", baseline), ("candidate", selected)):
        if case.get("status") != "complete":
            reasons.append(name+": incomplete")
        if any(case.get("settings", {}).get(k) != v for k,v in SETTINGS.items()):
            reasons.append(name+": changed settings")
        obs = case.get("metrics", {}).get("daily_observations")
        if not finite(obs) or obs < THRESHOLDS["min_daily_observations"]:
            reasons.append(name+": insufficient sessions")
    b, s = baseline.get("metrics", {}), selected.get("metrics", {})
    count = s.get("trades")
    if not finite(count) or count < THRESHOLDS["min_trades"]:
        reasons.append("insufficient candidate trades")
    if b.get("daily_observations") != s.get("daily_observations"):
        reasons.append("different session counts")
    keys = ("terminal_return", "max_drawdown", "sharpe", "sortino", "profit_factor")
    if not finite(b.get("terminal_return")) or not all(finite(s.get(k)) for k in keys):
        reasons.append("undefined metrics")
    failures = []
    if not reasons:
        if s["terminal_return"] <= 0: failures.append("nonpositive net return")
        if s["terminal_return"] <= b["terminal_return"]: failures.append("no baseline improvement")
        if not 0 <= s["max_drawdown"] <= THRESHOLDS["max_drawdown"]: failures.append("drawdown")
        for key in ("sharpe", "sortino", "profit_factor"):
            if s[key] < THRESHOLDS[key]: failures.append(key)
    return {"candidate": CANDIDATES[market], "status": ("inconclusive" if reasons else
             "failed" if failures else "preliminary_pass"), "data_issues": reasons,
            "failed_thresholds": failures, "baseline_metrics": b, "candidate_metrics": s,
            "live_approved": False}

def run(market, output):
    ready(datetime.now(timezone.utc).date())
    output = output.resolve()
    if output.exists():
        raise ValueError("existing report preserved")
    root = Path(__file__).resolve().parents[2]
    packages = {}
    for name in ("pandas", "numpy", "yfinance", "akshare", "exchange-calendars"):
        try: packages[name] = version(name)
        except PackageNotFoundError: packages[name] = None
    with tempfile.TemporaryDirectory(prefix="v21-holdout-") as tmp:
        work = Path(tmp) / "source"
        raw = Path(tmp) / "research.json"
        subprocess.run(["git", "-C", str(root), "worktree", "add", "--detach", str(work), FROZEN_COMMIT], check=True)
        try:
            subprocess.run([sys.executable, "tools/shortline/shortline_research_v21.py",
                            "--regime-study", "--market", market, "--start", str(START),
                            "--end", str(END), "--output", str(raw)], cwd=work,
                           check=True, stdout=subprocess.DEVNULL)
            report = json.loads(raw.read_text(encoding="utf-8"))
            result = {"protocol": protocol(), "assessment": assess(report, market),
                      "package_versions": packages, "generated_at": datetime.now(timezone.utc).isoformat(),
                      "research": report}
            payload = json.dumps(result, indent=2, allow_nan=False)+"\n"
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8") as stream:
                stream.write(payload)
            print(json.dumps(result["assessment"], indent=2, allow_nan=False))
        finally:
            subprocess.run(["git", "-C", str(root), "worktree", "remove", "--force", str(work)], check=True)

def self_test():
    import unittest
    from copy import deepcopy
    class Tests(unittest.TestCase):
        def fixture(self):
            metrics = {"terminal_return": .04, "max_drawdown": .04, "sharpe": 1.2,
                       "sortino": 1.8, "profit_factor": 1.4, "trades": 35,
                       "daily_observations": 80}
            case = {"status": "complete", "metrics": metrics, "settings": dict(SETTINGS)}
            meta = {"status": "exact", "provider": "yfinance"}
            r = {"kind": "portfolio_regime_experiments_v21", "market": "hk",
                 "start": str(START), "end": str(END), "baseline": deepcopy(case),
                 "scenarios": {"regime_pair": deepcopy(case)},
                 "benchmarks": {k: dict(meta) for k in INDEXES["hk"]},
                 "benchmark_history": dict(meta)}
            r["baseline"]["metrics"]["terminal_return"] = -.02
            return r
        def test_future_gate(self):
            with self.assertRaises(ValueError): ready(END)
            ready(FIRST_RUN)
        def test_pass_is_not_approval(self):
            a = assess(self.fixture(), "hk")
            self.assertEqual(a["status"], "preliminary_pass")
            self.assertFalse(a["live_approved"])
        def test_loss(self):
            r = self.fixture()
            r["scenarios"]["regime_pair"]["metrics"]["terminal_return"] = -.01
            self.assertEqual(assess(r, "hk")["status"], "failed")
        def test_insufficient_trades(self):
            r = self.fixture()
            r["scenarios"]["regime_pair"]["metrics"]["trades"] = 2
            self.assertEqual(assess(r, "hk")["status"], "inconclusive")
        def test_proxy(self):
            r = self.fixture()
            r["benchmarks"]["^HSTECH"]["status"] = "proxy"
            self.assertEqual(assess(r, "hk")["status"], "inconclusive")
        def test_settings(self):
            r = self.fixture()
            r["scenarios"]["regime_pair"]["settings"]["fee_bps"] = 0
            self.assertEqual(assess(r, "hk")["status"], "inconclusive")
        def test_no_winner_selection(self):
            r = self.fixture()
            r["scenarios"]["regime_pair"]["metrics"]["sharpe"] = -1
            r["scenarios"]["other"] = deepcopy(r["baseline"])
            self.assertEqual(assess(r, "hk")["status"], "failed")
        def test_missing_metric(self):
            r = self.fixture()
            r["scenarios"]["regime_pair"]["metrics"]["profit_factor"] = None
            self.assertEqual(assess(r, "hk")["status"], "inconclusive")
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    return 0 if result.wasSuccessful() else 1

def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--show-protocol", action="store_true")
    group.add_argument("--self-test", action="store_true")
    group.add_argument("--market", choices=CANDIDATES)
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    if a.self_test: return self_test()
    if a.show_protocol:
        print(json.dumps(protocol(), indent=2))
        return 0
    if not a.output: p.error("--output required for market run")
    try: run(a.market, a.output)
    except ValueError as exc: p.error(str(exc))
    return 0

if __name__ == "__main__":
    sys.exit(main())
