"""Exploratory expanding-window evaluation of saved benchmark-matched signals.

No network, AI, trading, or changes to the live screener. Previously inspected
historical data is not a genuinely untouched holdout.
"""
import argparse
import json
import math
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

PRIMARY_INDEX = {"hk": "^HSI", "us": "^GSPC"}
REGIMES = {"bullish", "mixed", "defensive", "unknown"}
TRAIN_DAYS = 60
FOLD_DAYS = 30
MIN_SIGNALS = 20
MIN_SIGNAL_DAYS = 10


def metrics(rows):
    return {"observations": len(rows),
            "signal_days": len({r["signal_date"] for r in rows}),
            "mean_net": mean(r["stock_net"] for r in rows) if rows else None,
            "mean_excess": mean(r["excess"] for r in rows) if rows else None,
            "win_rate": mean(r["stock_net"] > 0 for r in rows) if rows else None,
            "worst_net": min(r["stock_net"] for r in rows) if rows else None}


def evaluate(report):
    market = report["market"]
    index = PRIMARY_INDEX[market]
    start, end = (date.fromisoformat(report[k]) for k in ("start", "end"))
    if not 0 <= (end-start).days <= 366:
        raise ValueError("Invalid report dates")
    source = report["benchmarks"].get(index, {})
    if "observations" not in source:
        raise ValueError("Primary benchmark unavailable; do not silently substitute")
    rows = []
    seen = set()
    for item in source["observations"]:
        r = dict(item)
        signal, entry, exit_day = (date.fromisoformat(r[k]) for k in ("signal_date", "entry_date", "exit_date"))
        if not start <= signal < entry <= exit_day <= end or r["regime"] not in REGIMES:
            raise ValueError("Invalid dates or regime")
        if not all(math.isfinite(float(r[k])) for k in ("stock_net", "excess")):
            raise ValueError("Nonfinite return")
        r["stock_net"], r["excess"] = float(r["stock_net"]), float(r["excess"])
        key = (r["symbol"], signal, r["strategy"])
        if key in seen:
            raise ValueError("Duplicate signal")
        seen.add(key)
        rows.append(r)
    folds, evaluated, selected = [], [], []
    boundary = start + timedelta(days=TRAIN_DAYS)
    while boundary <= end:
        next_boundary = min(boundary+timedelta(days=FOLD_DAYS), end+timedelta(days=1))
        # Training outcomes must have finished before the first test signal.
        train = [r for r in rows if date.fromisoformat(r["exit_date"]) < boundary]
        test = [r for r in rows if boundary <= date.fromisoformat(r["signal_date"]) < next_boundary]
        groups = {}
        for r in train:
            if r["regime"] != "unknown":
                groups.setdefault((r["strategy"], r["regime"]), []).append(r)
        eligible = set()
        evidence = []
        for key, history in sorted(groups.items()):
            m = metrics(history)
            allowed = (m["observations"] >= MIN_SIGNALS and m["signal_days"] >= MIN_SIGNAL_DAYS
                       and m["mean_net"] > 0 and m["mean_excess"] > 0)
            if allowed:
                eligible.add(key)
            evidence.append({"strategy": key[0], "regime": key[1], "allowed": allowed, **m})
        chosen = [r for r in test if (r["strategy"], r["regime"]) in eligible]
        evaluated.extend(test)
        selected.extend(chosen)
        folds.append({"test_start": str(boundary), "test_end": str(next_boundary-timedelta(days=1)),
                      "training": metrics(train), "training_groups": evidence,
                      "baseline": metrics(test), "selected": metrics(chosen)})
        boundary = next_boundary
    return {"market":market, "benchmark":index, "kind":"exploratory_walk_forward_not_portfolio",
            "settings":{"initial_training_calendar_days":TRAIN_DAYS,"fold_calendar_days":FOLD_DAYS,
                        "min_signals":MIN_SIGNALS,"min_signal_days":MIN_SIGNAL_DAYS,
                        "requires_positive_training_net_and_excess":True},
            "baseline":metrics(evaluated), "selected":metrics(selected),
            "retention":len(selected)/len(evaluated) if evaluated else None,
            "missing_benchmark_observations":len(source.get("missing",[])),
            "folds":folds, "selected_observations":selected,
            "limitations":["previously inspected historical interval; not untouched out-of-sample evidence",
                           "overlapping signals and correlated returns; no independent trade assumptions",
                           "conditional on saved auto/manual screener signals and available benchmark prices",
                           "selected and baseline means have different counts; no cash or portfolio return",
                           "no stop comparison; benchmark gross price return versus stock net return",
                           "thresholds exploratory, no live deployment or profitability claim"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    result = evaluate(json.loads(Path(args.input).read_text(encoding="utf-8")))
    path = Path(args.output)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k not in ("folds","selected_observations")},indent=2))
    for f in result["folds"]:
        print(json.dumps({"test_start":f["test_start"],"test_end":f["test_end"],
                          "baseline":f["baseline"],"selected":f["selected"],
                          "allowed_groups":[[g["strategy"],g["regime"]] for g in f["training_groups"] if g["allowed"]]}))


if __name__ == "__main__":
    main()
