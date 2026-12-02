"""Step 16C: matched stop training and fixed cost stress, research only.
Derived from Step 16B at 9b852b4b; original remains unchanged.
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

COST_MULTIPLIERS = (0., .5, 1., 1.5, 2.)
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


def exposure(result):
    daily = result["daily"]
    if not daily:
        raise ValueError("empty ledger")
    values = [r["market_value"]/r["nav"] for r in daily]
    if any(not math.isfinite(v) or not 0 <= v <= 1+1e-9 for v in values):
        raise ValueError("invalid exposure")
    return {"average_exposure": mean(values), "average_cash_fraction": 1-mean(values),
            "peak_exposure": max(values), "sessions": len(values)}


def scenario_settings(multiplier):
    if multiplier not in COST_MULTIPLIERS:
        raise ValueError("unregistered cost multiplier")
    return {**SETTINGS, "fee_bps": SETTINGS["fee_bps"]*multiplier,
            "slippage_bps": SETTINGS["slippage_bps"]*multiplier}


def stop_failure_detail(frame, signal_day, holding_days, atr_raw, price):
    """Explain a rejected stop outcome without changing eligibility or imputing data."""
    try:
        atr = float(atr_raw)
        if not math.isfinite(atr) or atr <= 0:
            return {"reason": "invalid_atr", "date": str(signal_day)}
    except (TypeError, ValueError, OverflowError):
        return {"reason": "invalid_atr", "date": str(signal_day)}
    for day, fields in [(signal_day, ("Close",)), *[(d, ("Open", "High", "Low", "Close")) for d in holding_days]]:
        if day not in frame.index:
            return {"reason": "missing_bar", "date": str(day)}
        values = {f: price(frame, day, f) for f in fields}
        bad = [f for f,v in values.items() if v is None]
        if bad:
            return {"reason": "invalid_adjusted_price_or_volume", "date": str(day), "fields": bad}
        if len(fields) == 4 and not values["Low"] <= min(values["Open"], values["Close"]) <= max(values["Open"], values["Close"]) <= values["High"]:
            return {"reason": "invalid_ohlc_order", "date": str(day)}
    return {"reason": "stop_geometry_or_other_invalid_input", "date": str(signal_day)}


def run(market, frames, sessions, history_sessions, resolver=None, scanner=None):
    import pandas as pd
    from hk_us_pullback import scan, symbol, TZ
    from shortline_signal_study import normalize, adjusted_price, MODES, stop_scenario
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
        missing_details = []
        # Restrict data reads to completed training outcomes, before cutoff.
        for i in range(start):
            if i+HOLD >= start or sessions[i+HOLD] >= cutoff:
                break
            day, entry, scheduled_exit = sessions[i], sessions[i+1], sessions[i+HOLD]
            raw = day_scan(day)
            if raw["valid_data_count"]/len(frames) < .8:
                low_coverage += 1
                continue
            for row in raw["candidates"]:
                if row.get("signal") != "qualified" or row.get("bar_date") != str(day):
                    continue
                stage = "entry_price"
                detail = {}
                try:
                    a = adjusted_price(frames[row["symbol"]], entry, "Open")
                    stage = "stop_outcome"
                    stopped = stop_scenario(frames[row["symbol"]], day,
                                            sessions[i+1:i+HOLD+1], row.get("atr14_raw"), 2.)
                    if stopped is None:
                        detail = stop_failure_detail(frames[row["symbol"]], day, sessions[i+1:i+HOLD+1], row.get("atr14_raw"), adjusted_price)
                        raise ValueError("missing or invalid stopped outcome")
                    stage = "exit_date"
                    exit_day = date.fromisoformat(stopped["exit_date"])
                    if not entry <= exit_day <= scheduled_exit:
                        raise ValueError("invalid exit date")
                    stage = "net_return"
                    net = net_return(a, stopped["exit_price"])
                    # Same actual exit date; index close is only a proxy for intraday stop.
                    exit_field = "Open" if stopped["exit_reason"] == "gap_stop" else "Close"
                    stage = "benchmark"
                    op, cl = float(idx.loc[entry,"Open"]), float(idx.loc[exit_day,exit_field])
                    if not all(math.isfinite(x) and x > 0 for x in (op,cl)):
                        raise ValueError("missing benchmark")
                    excess = net-(cl/op-1)
                    if not math.isfinite(excess):
                        raise ValueError("invalid excess")
                except (KeyError, ValueError, TypeError, OverflowError) as exc:
                    missing += 1
                    missing_details.append(dict(symbol=row["symbol"], strategy=row["strategy"],
                        signal_date=str(day), entry_date=str(entry), scheduled_exit=str(scheduled_exit),
                        stage=stage, error_type=type(exc).__name__, **detail))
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
                          missing_training_outcomes=missing, missing_training_details=missing_details,
                          low_coverage_training_days=low_coverage,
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
    def replay(adaptive, multiplier):
        def wrapped(m, codes, limit, now, download, **kwargs):
            day = now.date()
            raw = day_scan(day)
            candidates = raw["candidates"]
            if adaptive:
                candidates = [r for r in candidates if r.get("signal") == "qualified"
                              and r.get("bar_date") == str(day)
                              and (r["strategy"], regime(r,day)) in gates[day]]
            return {**raw, "candidates": candidates}
        return study(market, frames, test, scanner=wrapped, resolver=cached_resolver, **scenario_settings(multiplier))
    scenarios = {}
    # Gates trained once at 100% modeled costs; keep identical gates at every stress level.
    for multiplier in COST_MULTIPLIERS:
        baseline, adaptive = replay(False, multiplier), replay(True, multiplier)
        for result in (baseline, adaptive):
            result["capital_usage"] = exposure(result)
        scenarios[str(int(multiplier*100))] = {"baseline":baseline, "adaptive":adaptive,
                                                "settings":scenario_settings(multiplier)}
    return {"kind":"walkforward_cost_stress_v21", "market":market,
            "start":str(test[0]), "end":str(test[-1]), "settings":SETTINGS,
            "training_sessions":TRAIN, "fold_sessions":FOLD, "embargo_sessions":EMBARGO,
            "folds":folds, "scenarios":scenarios,
            "cash_reference":{"terminal_return":0., "max_drawdown":0., "average_exposure":0.,
                              "sharpe":None, "sortino":None, "profit_factor":None, "trades":0},
            "live_approved":False,
            "limitations":["previously inspected interval; not independent holdout",
                "training uses five-session fixed 2 ATR stop with same entry and fee formulas as replay",
                "training hypothetical trades overlap and are not capital constrained",
                "index open used for gap exits; index close is only a proxy for intraday stop timing",
                "full planned holding window must precede embargo even for early stops",
                "gates fixed at base costs; stress cases replay capital and sizing, not cost addbacks",
                "end-of-day exposure does not capture intraday holdings; cash reference assumes zero interest",
                "training gaps block new signals; no forced liquidation or candidate refill",
                "current universe, retrospective adjusted prices, fractional units, assumed fills",
                "no threshold optimization, automatic best-case selection, or live promotion"]}


def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def rows(self):
            return [dict(strategy="s", regime="bullish", signal_date=i//2, exit_date=i//2+5,
                         net=.02, excess=.01) for i in range(20)]
        def test_exposure(self):
            x=exposure({"daily":[{"market_value":20,"nav":100},{"market_value":0,"nav":100}]})
            self.assertAlmostEqual(x["average_exposure"], .1)
            self.assertAlmostEqual(x["average_cash_fraction"], .9)
            with self.assertRaises(ValueError):
                exposure({"daily":[]})
        def test_cost_settings(self):
            self.assertEqual(scenario_settings(0)["fee_bps"], 0)
            self.assertEqual(scenario_settings(1), SETTINGS)
            self.assertEqual(scenario_settings(2)["slippage_bps"], 10)
            with self.assertRaises(ValueError):
                scenario_settings(.7)
        def test_diagnostic_missing_bar(self):
            from types import SimpleNamespace
            f=SimpleNamespace(index={1,2})
            self.assertEqual(stop_failure_detail(f,1,[2,3],1,lambda *args: 10),
                             {"reason":"missing_bar","date":"3"})
        def test_diagnostic_invalid_volume_or_price(self):
            from types import SimpleNamespace
            f=SimpleNamespace(index={1,2})
            self.assertEqual(stop_failure_detail(f,1,[2],1,lambda f,d,k: None if d==2 and k=="Low" else 10)["fields"],["Low"])
        def test_diagnostic_invalid_atr(self):
            self.assertEqual(stop_failure_detail(None,1,[2],None,None)["reason"],"invalid_atr")
        def test_diagnostic_ohlc_order(self):
            from types import SimpleNamespace
            f=SimpleNamespace(index={1,2})
            self.assertEqual(stop_failure_detail(f,1,[2],1,lambda f,d,k: 12 if k=="Low" else 10)["reason"],"invalid_ohlc_order")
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
                      "cash_reference":out["cash_reference"],
                      "scenarios":{level:{key:{"metrics":case[key]["metrics"],
                          "status":case[key]["status"],"modeled_costs":case[key]["modeled_costs"],
                          "capital_usage":case[key]["capital_usage"]}
                          for key in ("baseline","adaptive")} for level,case in out["scenarios"].items()},
                      "folds":[{k:v for k,v in f.items() if k!="evidence"} for f in out["folds"]]},
                     indent=2,allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
