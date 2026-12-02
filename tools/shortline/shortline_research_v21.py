"""V2.1 Step 14: offline attribution and predeclared portfolio experiments.
Research only. Never change live screening or choose a winner on this interval.
"""
import argparse
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, stdev

from shortline_benchmark_sources import INDEXES, resolve
from shortline_portfolio_v21 import study, calendar, download_frames
from shortline_signal_study import normalize, adjusted_price
from hk_us_pullback import symbol, completed_cutoff
from shortline_entry_v21 import ENTRY_GATES, entry_allowed
from shortline_exit_v21 import EXIT_MODES


def attribution(report):
    if report.get("kind") != "daily_portfolio_research_v21":
        raise ValueError("expected daily portfolio report")
    trades = report["trades"]
    daily = report["daily"]
    initial = float(report.get("settings", {}).get("capital", 100000))
    if not daily or not math.isfinite(initial) or initial <= 0:
        raise ValueError("invalid portfolio")
    groups = defaultdict(list)
    exits = defaultdict(list)
    reentries = 0
    last_exit = {}
    day_index = {r["date"]: i for i, r in enumerate(daily)}
    for t in sorted(trades, key=lambda r: (r["entry_date"], r["symbol"])):
        pnl = float(t["realized_pnl"])
        allocation = float(t["allocated"])
        if not math.isfinite(pnl) or not math.isfinite(allocation) or allocation <= 0:
            raise ValueError("invalid trade")
        groups[t["strategy"]].append(t)
        exits[t["exit_reason"]].append(t)
        entry, exit_day = day_index[t["entry_date"]], day_index[t["exit_date"]]
        if exit_day < entry:
            raise ValueError("invalid trade dates")
        if t["symbol"] in last_exit and 0 <= entry-last_exit[t["symbol"]] <= 5:
            reentries += 1
        last_exit[t["symbol"]] = exit_day
    def summarize(rows):
        pnls = [float(t["realized_pnl"]) for t in rows]
        loss = -sum(x for x in pnls if x < 0)
        cost = (sum(float(t["modeled_cost"]) for t in rows)
                if all("modeled_cost" in t for t in rows) else None)
        return {"trades": len(rows), "net_pnl": sum(pnls), "modeled_costs": cost,
                "pnl_plus_modeled_costs": sum(pnls)+cost if cost is not None else None,
                "capital_return_contribution": sum(pnls)/initial,
                "win_rate": mean(x > 0 for x in pnls),
                "profit_factor": sum(x for x in pnls if x > 0)/loss if loss else None}
    total = sum(float(t["realized_pnl"]) for t in trades)
    nav_change = float(daily[-1]["nav"])-initial
    if not math.isclose(total, nav_change, rel_tol=1e-8, abs_tol=1e-5):
        raise ValueError("closed trades do not reconcile to terminal NAV")
    if all("modeled_cost" in t for t in trades):
        if not math.isclose(sum(float(t["modeled_cost"]) for t in trades),
                            float(report["modeled_costs"]), rel_tol=1e-8, abs_tol=1e-5):
            raise ValueError("trade costs do not reconcile")
    return {"by_strategy": {k: summarize(v) for k,v in sorted(groups.items())},
            "by_exit_reason": {k: summarize(v) for k,v in sorted(exits.items())},
            "net_pnl": total, "modeled_costs": report["modeled_costs"],
            "entry_allocation_turnover": sum(float(t["allocated"]) for t in trades)/initial,
            "reentries_within_5_sessions": reentries,
            "trades_per_20_sessions": len(trades)*20/len(daily),
            "skipped": report["skipped"],
            "limitations": ["realized net PnL, not independent strategy returns",
                            "turnover is entry allocation / initial capital, not two-way traded notional",
                            "reentries are descriptive, not proof of overtrading",
                            "legacy reports lack per-trade costs; cost addback is not a replay"]}


def market_features(stock, benchmark, sessions, day):
    """Exact past sessions only; proxy data must not be passed to this function."""
    prior = [d for d in sessions if d <= day]
    if not prior or prior[-1] != day or len(prior) < 50 or benchmark is None:
        return None, "unknown"
    recent = prior[-50:]
    try:
        closes = [float(benchmark.loc[d, "Close"]) for d in recent]
        if not all(math.isfinite(x) and x > 0 for x in closes):
            return None, "unknown"
    except (KeyError, TypeError, ValueError):
        return None, "unknown"
    last, ma20, ma50 = closes[-1], mean(closes[-20:]), mean(closes)
    regime = "bullish" if last > ma20 > ma50 else "defensive" if last < ma20 < ma50 else "mixed"
    values = [adjusted_price(stock, d, "Close") for d in recent[-21:]]
    if any(x is None or not math.isfinite(x) or x <= 0 for x in values):
        return None, regime
    return values[-1]/values[0]-last/closes[-21], regime


REGIME_GATES = ("regime_pair", "regime_pair_volcap")
REGIME_STRATEGIES = {
    "bullish": frozenset(("shrink_pullback_pilot", "volume_breakout_pilot")),
    "mixed": frozenset(("trend_recovery_pilot",)),
    "defensive": frozenset(),
    "unknown": frozenset(),
}
MARKET_VOL_CAP = .30  # predeclared research hypothesis, not calibrated


def market_volatility(benchmark, sessions, day):
    """Annualized sample volatility from exactly 20 completed daily returns."""
    prior = [d for d in sessions if d <= day]
    if benchmark is None or len(prior) < 21 or prior[-1] != day:
        return None
    try:
        closes = [float(benchmark.loc[d, "Close"]) for d in prior[-21:]]
        if not all(math.isfinite(x) and x > 0 for x in closes):
            return None
        returns = [b/a-1 for a,b in zip(closes, closes[1:])]
        if not all(math.isfinite(x) for x in returns):
            return None
        result = stdev(returns)*math.sqrt(252)
        return result if math.isfinite(result) else None
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return None


def regime_allowed(row, regime, volatility, gate):
    if gate not in REGIME_GATES:
        raise ValueError("unknown regime gate")
    if row.get("strategy") not in REGIME_STRATEGIES.get(regime, ()):
        return False
    if gate == "regime_pair_volcap":
        return (isinstance(volatility, (int, float)) and
                math.isfinite(volatility) and 0 <= volatility < MARKET_VOL_CAP)
    return True


def allowed(row, relative, regime, gate):
    if gate in ENTRY_GATES:
        return entry_allowed(row, gate)
    if gate == "relative_strength":
        return relative is not None and relative > 0
    if gate == "reward_risk":
        value = row.get("reward_risk_ratio")
        return isinstance(value, (float, int)) and math.isfinite(value) and value >= 1.5
    if gate == "non_defensive":
        return regime in ("bullish", "mixed")
    if gate != "baseline":
        raise ValueError("unknown research gate")
    return True


def run(market, frames, sessions, history_sessions, csv_dir=None, resolver=resolve, scanner=None,
        entry_study=False, exit_study=False, regime_study=False, **settings):
    if sum((entry_study, exit_study, regime_study)) > 1:
        raise ValueError("choose one research study")
    from hk_us_pullback import scan
    scanner = scanner or scan
    frames = {symbol(k, market): normalize(v) for k,v in frames.items()}
    if not sessions or not set(sessions).issubset(history_sessions):
        raise ValueError("invalid research calendar")
    # Fetch each whole benchmark once, with warmup; fall back to evaluation-only
    # coverage if needed. No splicing, and no proxy-based regime/RS filters.
    benchmarks = {}
    primary = next(iter(INDEXES[market]))
    history, history_meta = resolver(market, primary, history_sessions, csv_dir)
    if history_meta["status"] == "exact" and history_meta["provider"] != "user_csv":
        research_index = history
    else:
        research_index = None
    for index in INDEXES[market]:
        if index == primary and history is not None and history_meta["status"] == "exact":
            benchmarks[index] = (history.loc[sessions], history_meta)
        else:
            benchmarks[index] = resolver(market, index, sessions, csv_dir)
    def cached_resolver(m, index, days, directory):
        if list(days) != list(sessions):
            raise ValueError("unexpected benchmark calendar")
        f, meta = benchmarks[index]
        return f, dict(meta)
    cache = {}
    def scenario(name, gate="baseline", fee=None, slip=None, limit=5, exit_mode=None):
        counts = defaultdict(int)
        def wrapped(m, codes, n, now, download, **kwargs):
            day = now.date()
            if day not in cache:
                cache[day] = scanner(m, codes, n, now, download, **kwargs)
            result = cache[day]
            rows = []
            for row in result["candidates"]:
                if row.get("signal") != "qualified" or row.get("bar_date") != str(day):
                    continue
                rel, regime = (None, "unknown")
                if gate in ("relative_strength", "non_defensive", *REGIME_GATES) and research_index is not None:
                    rel, regime = market_features(frames[row["symbol"]], research_index, history_sessions, day)
                counts["considered"] += 1
                if gate in REGIME_GATES:
                    volatility = market_volatility(research_index, history_sessions, day)
                    counts["regime:"+regime] += 1
                    permitted = regime_allowed(row, regime, volatility, gate)
                    if not permitted:
                        counts["filtered:"+regime] += 1
                else:
                    permitted = allowed(row, rel, regime, gate)
                if permitted:
                    rows.append(dict(row))
                else:
                    counts["filtered"] += 1
            return {**result, "candidates": rows[:limit]}
        options = dict(settings)
        if exit_mode is not None:
            options["exit_mode"] = exit_mode
        if fee is not None:
            options["fee_bps"] = fee
        if slip is not None:
            options["slippage_bps"] = slip
        r = study(market, frames, sessions, csv_dir=csv_dir, scanner=wrapped,
                  resolver=cached_resolver, **options)
        # Associate executed trades with the prior signal session, never exit-day regime.
        session_index = {str(d): i for i,d in enumerate(sessions)}
        by_regime = defaultdict(list)
        for trade in r["trades"]:
            day = sessions[session_index[trade["entry_date"]]-1]
            _, regime = market_features(frames[trade["symbol"]], research_index, history_sessions, day)
            by_regime[(trade["strategy"],regime)].append(float(trade["realized_pnl"]))
        regime_summary = {}
        for (strategy,regime), pnls in sorted(by_regime.items()):
            regime_summary.setdefault(strategy,{})[regime] = {
                "trades": len(pnls), "net_pnl": sum(pnls), "win_rate": mean(x > 0 for x in pnls)}
        return {"status": r["status"], "settings": r["settings"], "candidate_limit": limit,
                "by_strategy_regime": regime_summary,
                "gate": gate, "metrics": r["metrics"], "attribution": attribution(r),
                "gate_counts": dict(counts)}
    baseline = scenario("baseline")
    scenarios = {}
    # Fixed in advance, not optimized on this data.
    if regime_study:
        for name, gate, mode in (("regime_pair", "regime_pair", None),
                                 ("regime_pair_volcap", "regime_pair_volcap", None),
                                 ("regime_pair_take_profit", "regime_pair", "take_profit_2atr")):
            scenarios[name] = (scenario(name, gate=gate, exit_mode=mode)
                               if research_index is not None else
                               {"status": "unavailable", "reason": "no trusted exact benchmark warmup"})
    elif exit_study:
        for mode in EXIT_MODES:
            scenarios[mode] = scenario(mode, exit_mode=mode)
    elif entry_study:
        for gate in ENTRY_GATES:
            scenarios[gate] = scenario(gate, gate=gate)
    else:
        for name, fee, slip in (("zero_cost",0,0),("lower_cost",5,5),("higher_cost",25,10)):
            scenarios[name] = scenario(name, fee=fee, slip=slip)
        scenarios["top2_only"] = scenario("top2_only", limit=2)
        scenarios["reward_risk"] = scenario("reward_risk", gate="reward_risk")
        for gate in ("relative_strength", "non_defensive"):
            scenarios[gate] = (scenario(gate, gate=gate) if research_index is not None else
                               {"status": "unavailable", "reason": "no trusted exact benchmark warmup"})
    return {"kind": ("portfolio_regime_experiments_v21" if regime_study else
                     "portfolio_exit_experiments_v21" if exit_study else
                     "portfolio_entry_experiments_v21" if entry_study else "portfolio_experiments_v21"), "market": market,
            "start": str(sessions[0]), "end": str(sessions[-1]),
            "baseline": baseline, "scenarios": scenarios,
            **({"regime_policy": {k: sorted(v) for k,v in REGIME_STRATEGIES.items()},
                "market_vol_cap": MARKET_VOL_CAP} if regime_study else {}),
            "benchmark_history": history_meta,
            "benchmarks": {k: v[1] for k,v in benchmarks.items()},
            "limitations": ["same historical interval, not independent holdout",
                            "same cached top five original signals, gates never refill rejected candidates",
                            "cost cases resimulate capital and sizing, not simple cost addbacks",
                            "relative strength is 20-session adjusted stock return minus index price return",
                            "regime uses exact past 50 sessions; reward/risk is illustrative, not probability",
                            "no automated live policy change or best-scenario selection"] +
                           (["exit modes keep same five-session signal window and baseline entries; realized positions can differ",
                             "daily OHLC: open first, stop first on ambiguous same-day touches; target gaps fill at target",
                             "trailing and gross-entry stop updates are effective next session; fees still apply"] if exit_study or regime_study else []) +
                           (["regime pairing is fixed research only; defensive or unknown admits no new signals",
                             "volatility cap uses 20 index returns through signal close, annualized at 252 sessions",
                             "gates do not liquidate existing positions; no candidate refill; no automatic promotion",
                             "take-profit scenario changes realized exits and therefore future capacity"] if regime_study else [])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", help="attribute existing portfolio JSON without network")
    p.add_argument("--market", choices=INDEXES)
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--benchmark-csv-dir")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--entry-study", action="store_true", help="Run fixed entry hypotheses only")
    modes.add_argument("--exit-study", action="store_true", help="Run fixed exit hypotheses only")
    modes.add_argument("--regime-study", action="store_true", help="Run fixed market-regime hypotheses only")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    path = Path(a.output)
    if path.exists():
        p.error("choose a new output filename; existing reports are preserved")
    if a.input and (a.entry_study or a.exit_study or a.regime_study):
        p.error("study mode requires a market interval, not a saved attribution report")
    if a.input:
        report = json.loads(Path(a.input).read_text(encoding="utf-8"))
        out = {"kind": "portfolio_attribution_v21", "market": report["market"],
               **attribution(report)}
    else:
        if not a.market or not a.start or not a.end or not 0 <= (a.end-a.start).days <= 366 or a.end > completed_cutoff(a.market):
            p.error("supply completed market interval <=366 days")
        sessions = calendar(a.market, a.start, a.end)
        history_sessions = calendar(a.market, a.start-timedelta(days=120), a.end)
        out = run(a.market, download_frames(a.market, a.start, a.end), sessions,
                  history_sessions, a.benchmark_csv_dir, entry_study=a.entry_study,
                  exit_study=a.exit_study, regime_study=a.regime_study, capital=100000., fraction=.1,
                  max_positions=5, hold=5, stop_atr=2, fee_bps=15., slippage_bps=5.)
    path = Path(a.output)
    if a.input and path.resolve() == Path(a.input).resolve():
        p.error("never overwrite baseline input")
    if path.exists():
        p.error("choose a new output filename; existing reports are preserved")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(out, indent=2, allow_nan=False)+"\n")
    print(json.dumps(out, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
