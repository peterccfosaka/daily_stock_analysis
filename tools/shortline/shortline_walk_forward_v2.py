"""Step 16B: expanding walk-forward with continuous marked-to-market replay.
Previously examined dates are exploratory, not independent holdout evidence.
No AI, live orders, parameter search or policy promotion.
"""
import argparse
import json
import math
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

TRAIN = 60
FOLD = 20
EMBARGO = 5
HOLD = 5
MIN_SIGNALS = 20
MIN_DAYS = 10
FEE = .0015
SLIP = .0005
PRIMARY = {"hk": "^HSI", "us": "^GSPC"}
SETTINGS = dict(capital=100000., fraction=.1, max_positions=5, hold=HOLD,
                stop_atr=2., fee_bps=15., slippage_bps=5.)
REGIMES = ("bullish", "mixed", "defensive")


def eligible(rows, cutoff):
    """Use only outcomes settled strictly before the embargo boundary."""
    groups = {}
    for row in rows:
        if row["exit_date"] >= cutoff or row["regime"] not in REGIMES:
            continue
        key = (row["strategy"], row["regime"])
        groups.setdefault(key, []).append(row)
    allowed, evidence = set(), []
    for key, items in sorted(groups.items()):
        n = len(items)
        days = len({r["signal_date"] for r in items})
        net = mean(r["net"] for r in items)
        excess = mean(r["excess"] for r in items)
        ok = n >= MIN_SIGNALS and days >= MIN_DAYS and net > 0 and excess > 0
        if ok:
            allowed.add(key)
        evidence.append(dict(strategy=key[0], regime=key[1], observations=n,
                             signal_days=days, mean_net=net, mean_excess=excess, allowed=ok))
    return allowed, evidence


def fold_plan(sessions):
    if sessions != sorted(set(sessions)) or len(sessions) <= TRAIN+HOLD:
        raise ValueError("need more than 65 unique ordered exchange sessions")
    return [(i, min(i+FOLD, len(sessions)), sessions[i-EMBARGO])
            for i in range(TRAIN, len(sessions), FOLD)]


def net_return(entry, exit_price):
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0
               for x in (entry, exit_price)):
        raise ValueError("invalid prices")
    return exit_price*(1-SLIP)*(1-FEE)/(entry*(1+SLIP)*(1+FEE))-1


def run(market, frames, sessions, history_sessions, resolver=None, scanner=None):
    import pandas as pd
    from hk_us_pullback import scan, symbol, TZ
    from shortline_signal_study import normalize, adjusted_price, MODES
    from shortline_portfolio_v21 import study
    from shortline_benchmark_sources import resolve, INDEXES
    from shortline_research_v21 import market_features
    resolver, scanner = resolver or resolve, scanner or scan
    plan = fold_plan(sessions)
    frames = {symbol(k, market): normalize(v) for k,v in frames.items()}
    if not 1 <= len(frames) <= 60 or not set(sessions).issubset(history_sessions):
        raise ValueError("invalid research universe/calendar")
    idx, meta = resolver(market, PRIMARY[market], history_sessions, None)
    if idx is None or meta.get("status") != "exact" or meta.get("provider") in (None, "user_csv"):
        raise ValueError("trusted exact primary benchmark with warmup required")
    cache = {}
    def day_scan(day):
        if day not in cache:
            past = {k: f.loc[f.index <= day].tail(90) if day in f.index else pd.DataFrame()
                    for k,f in frames.items()}
            def download(batch, **kwargs):
                return pd.concat({k: past[k] for k in batch}, axis=1)
            now = datetime.combine(day, time(17), tzinfo=ZoneInfo(TZ[market]))
            raw = scanner(market, list(frames), 5, now, download, adaptive=True, strategy=MODES["auto"])
            cache[day] = raw
        return cache[day]
    def regime(row, day):
        return market_features(frames[row["symbol"]], idx, history_sessions, day)[1]
    gates, folds = {}, []
    for start, stop, cutoff in plan:
        training, missing, low_coverage = [], 0, 0
        # Restrict data reads to completed training outcomes, before cutoff.
        for i in range(start):
            if i+HOLD >= start or sessions[i+HOLD] >= cutoff:
                break
            day, entry, exit_day = sessions[i], sessions[i+1], sessions[i+HOLD]
            raw = day_scan(day)
            if raw["valid_data_count"]/len(frames) < .8:
                low_coverage += 1
                continue
            for row in raw["candidates"]:
                if row.get("signal") != "qualified" or row.get("bar_date") != str(day):
                    continue
                try:
                    a = adjusted_price(frames[row["symbol"]], entry, "Open")
                    b = adjusted_price(frames[row["symbol"]], exit_day, "Close")
                    net = net_return(a,b)
                    op, cl = float(idx.loc[entry,"Open"]), float(idx.loc[exit_day,"Close"])
                    if not all(math.isfinite(x) and x > 0 for x in (op,cl)):
                        raise ValueError("missing benchmark")
                    excess = net-(cl/op-1)
                    if not math.isfinite(excess):
                        raise ValueError("invalid excess")
                except (KeyError, ValueError, TypeError, OverflowError):
                    missing += 1
                    continue
                training.append(dict(strategy=row["strategy"], regime=regime(row,day),
                                     signal_date=day, exit_date=exit_day, net=net, excess=excess))
        allowed, evidence = eligible(training, cutoff)
        # Fail closed on incomplete training evidence rather than choose a survivor.
        if missing or low_coverage:
            allowed = set()
        for day in sessions[start:stop]:
            gates[day] = allowed
        folds.append(dict(start=str(sessions[start]), end=str(sessions[stop-1]),
                          embargo_cutoff=str(cutoff), training_observations=len(training),
                          missing_training_outcomes=missing, low_coverage_training_days=low_coverage,
                          allowed_groups=[list(k) for k in sorted(allowed)], evidence=evidence))
    test = sessions[TRAIN:]
    benchmarks = {}
    for ticker in INDEXES[market]:
        if ticker == PRIMARY[market]:
            benchmarks[ticker] = (idx.loc[test], dict(meta))
        else:
            benchmarks[ticker] = resolver(market,ticker,test,None)
    def cached_resolver(m, ticker, days, csv_dir):
        if m != market or list(days) != test:
            raise ValueError("unexpected comparison calendar")
        frame, info = benchmarks[ticker]
        return frame, dict(info)
    def replay(adaptive):
        def wrapped(m, codes, limit, now, download, **kwargs):
            day = now.date()
            raw = day_scan(day)
            candidates = raw["candidates"]
            if adaptive:
                candidates = [r for r in candidates if r.get("signal") == "qualified"
                              and r.get("bar_date") == str(day)
                              and (r["strategy"], regime(r,day)) in gates[day]]
            return {**raw, "candidates": candidates}
        return study(market, frames, test, scanner=wrapped, resolver=cached_resolver, **SETTINGS)
    baseline, adaptive = replay(False), replay(True)
    return {"kind": "exploratory_continuous_walk_forward_v21", "market":market,
            "start":str(test[0]), "end":str(test[-1]), "settings":SETTINGS,
            "training_sessions":TRAIN, "fold_sessions":FOLD, "embargo_sessions":EMBARGO,
            "folds":folds, "baseline":baseline, "adaptive":adaptive,
            "live_approved":False,
            "limitations":["previously inspected dates, not independent holdout",
                "training is expanding, uses same five-session un-stopped hypothetical signals, net of modeled fees and slippage",
                "training group evidence is overlapping and not independent; index returns gross",
                "both test portfolios start flat on same date, carry cash and positions across folds",
                "fold policy gates new signals only; no forced liquidation or candidate refill",
                "training gaps block new signals for that fold; no zero return assigned to missing trade evidence",
                "current curated universe, retrospectively adjusted prices, fractional units, assumed fills",
                "no threshold optimization or automatic live promotion"]}


def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def rows(self):
            return [dict(strategy="s", regime="bullish", signal_date=i//2, exit_date=i//2+5,
                         net=.02, excess=.01) for i in range(20)]
        def test_positive(self):
            self.assertEqual(eligible(self.rows(), 20)[0], {("s","bullish")})
        def test_embargo(self):
            self.assertEqual(eligible(self.rows(), 14)[0], set())
        def test_negative_excess(self):
            rows=self.rows()
            for r in rows: r["excess"]=-.01
            self.assertFalse(eligible(rows,20)[0])
        def test_unknown(self):
            rows=self.rows()
            for r in rows: r["regime"]="unknown"
            self.assertFalse(eligible(rows,20)[0])
        def test_concentrated_days(self):
            rows=self.rows()
            for r in rows: r["signal_date"]=0
            self.assertFalse(eligible(rows,20)[0])
        def test_folds(self):
            self.assertEqual(fold_plan(list(range(107))), [(60,80,55),(80,100,75),(100,107,95)])
        def test_short_calendar(self):
            with self.assertRaises(ValueError): fold_plan(list(range(65)))
        def test_costs(self):
            self.assertLess(net_return(100,100),0)
            with self.assertRaises(ValueError): net_return(None,100)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    return 0 if result.wasSuccessful() else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--market",choices=PRIMARY)
    p.add_argument("--start",type=date.fromisoformat)
    p.add_argument("--end",type=date.fromisoformat)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.self_test: return self_test()
    if not all((a.market,a.start,a.end,a.output)): p.error("market, start, end, output required")
    if a.output.exists(): p.error("existing report preserved")
    from hk_us_pullback import completed_cutoff
    from shortline_portfolio_v21 import calendar, download_frames
    # Keep Step 16A prospective window untouched by this exploratory runner.
    if not 0 <= (a.end-a.start).days <= 366 or a.end > min(completed_cutoff(a.market), date(2026,11,30)):
        p.error("exploratory interval must end by 2026-11-30")
    out=run(a.market,download_frames(a.market,a.start,a.end),calendar(a.market,a.start,a.end),
            calendar(a.market,a.start-timedelta(days=120),a.end))
    payload=json.dumps(out,indent=2,allow_nan=False)+"\n"
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x",encoding="utf-8") as stream: stream.write(payload)
    print(json.dumps({"start":out["start"],"end":out["end"],
                      "baseline":out["baseline"]["metrics"],"baseline_status":out["baseline"]["status"],
                      "adaptive":out["adaptive"]["metrics"],"adaptive_status":out["adaptive"]["status"],
                      "folds":[{k:v for k,v in f.items() if k!="evidence"} for f in out["folds"]]},
                     indent=2,allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
