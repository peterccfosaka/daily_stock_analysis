"""Compare saved signal observations with a market index. Research only."""
import argparse
import json
import math
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
import pandas as pd

BENCHMARKS = {"hk": ("^HSI", "^HSTECH"), "us": ("^GSPC", "^IXIC")}


def price(frame, day, field):
    try:
        v = float(frame.loc[day, field])
        return v if math.isfinite(v) and v > 0 else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def regime(frame, day):
    # Require the exact signal session and 50 valid closes. No forward fill.
    if day not in frame.index:
        return "unknown"
    history = frame.loc[frame.index <= day, "Close"].tail(50)
    if len(history) != 50 or any(not math.isfinite(float(v)) or v <= 0 for v in history):
        return "unknown"
    close = float(history.iloc[-1])
    ma20 = float(history.tail(20).mean())
    ma50 = float(history.mean())
    if close > ma20 > ma50:
        return "bullish"
    if close < ma20 < ma50:
        return "defensive"
    return "mixed"


def summarize(rows):
    if not rows:
        return {"observations": 0, "stock_mean_net": None, "index_mean_gross": None,
                "mean_excess": None, "outperformance_rate": None}
    return {"observations": len(rows),
            "stock_mean_net": mean(r["stock_net"] for r in rows),
            "index_mean_gross": mean(r["index_gross"] for r in rows),
            "mean_excess": mean(r["excess"] for r in rows),
            "outperformance_rate": mean(r["excess"] > 0 for r in rows)}


def compare(report, frame):
    if report.get("kind") != "overlapping_signal_study_not_portfolio":
        raise ValueError("Expected a shortline signal study report")
    frame = frame.copy()
    frame.index = pd.to_datetime(frame.index).date
    frame = frame.loc[~frame.index.duplicated(keep="last")].sort_index()
    rows, missing = [], []
    for r in report["observations"]:
        signal, entry, exit_day = (date.fromisoformat(r[k]) for k in ("signal_date", "entry_date", "exit_date"))
        if not signal < entry <= exit_day <= date.fromisoformat(report["end"]):
            raise ValueError("Invalid signal or holding dates")
        op, cl = price(frame, entry, "Open"), price(frame, exit_day, "Close")
        if op is None or cl is None:
            missing.append({"symbol": r["symbol"], "signal_date": str(signal), "reason": "missing_index_entry_or_exit"})
            continue
        stock = float(r["net_return"])
        gross = cl / op - 1
        if not all(math.isfinite(v) for v in (stock, gross, stock-gross)):
            missing.append({"symbol": r["symbol"], "signal_date": str(signal), "reason": "invalid_return"})
            continue
        rows.append({"symbol": r["symbol"], "signal_date": str(signal), "entry_date": str(entry),
                     "exit_date": str(exit_day), "strategy": r["strategy"], "regime": regime(frame, signal),
                     "stock_net": stock, "index_gross": gross, "excess": stock-gross})
    regimes = ("bullish", "mixed", "defensive", "unknown")
    strategies = sorted({r["strategy"] for r in rows})
    return {"summary": summarize(rows), "by_regime": {g: summarize([r for r in rows if r["regime"] == g]) for g in regimes},
            "by_strategy_regime": {s: {g: summarize([r for r in rows if r["strategy"] == s and r["regime"] == g]) for g in regimes} for s in strategies},
            "missing": missing, "observations": rows,
            "limitations": ["index price return is gross, excludes dividends and trading costs; stock return is net",
                            "same holding dates, overlapping signals; not portfolio alpha or independent samples",
                            "regime thresholds are predeclared research hypotheses, not validated live gates",
                            "unknown regime is not a defensive or bullish signal; no forward fill",
                            "no independent out-of-sample validation; current stock universe survivorship bias"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    report = json.loads(Path(args.input).read_text(encoding="utf-8"))
    market = report["market"]
    start, end = (date.fromisoformat(report[k]) for k in ("start", "end"))
    if market not in BENCHMARKS or not 0 <= (end-start).days <= 366:
        p.error("Invalid market or dates")
    import yfinance as yf
    results = {}
    for ticker in BENCHMARKS[market]:
        try:
            frame = yf.download(ticker, start=str(start-timedelta(days=120)), end=str(end+timedelta(days=1)),
                                interval="1d", auto_adjust=False, progress=False, threads=False, timeout=15)
            if isinstance(frame.columns, pd.MultiIndex):
                frame = frame.xs(ticker, axis=1, level="Ticker")
            if frame.empty or not {"Open","Close"}.issubset(frame.columns):
                raise ValueError("No usable index bars")
            results[ticker] = compare(report, frame)
        except Exception as exc:
            results[ticker] = {"status": "unavailable", "reason": type(exc).__name__}
    out = {"market": market, "start": str(start), "end": str(end), "benchmarks": results}
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(json.dumps({k: {a: (len(b) if a == "missing" else b) for a,b in v.items() if a != "observations"} for k,v in results.items()}, indent=2))
    if not any("summary" in v and v["summary"]["observations"] > 0 for v in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
