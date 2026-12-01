"""Historical shortline signal study; no LLM, broker, or trading calls.

Current curated universe, retrospective adjusted prices, observed sessions (not
an official exchange calendar). Survivorship bias and missing outcomes apply.
Overlapping signals are independent observations, not a portfolio equity curve.
"""
import argparse
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

import pandas as pd
from hk_us_pullback import POOLS, TZ, PRIMARY, BREAKOUT, RECOVERY, scan, symbol, completed_cutoff

MODES = {"auto": None, "pullback": PRIMARY, "breakout": BREAKOUT, "recovery": RECOVERY}


def normalize(frame):
    if frame.empty:
        return frame
    frame = frame.copy()
    frame.index = pd.to_datetime(frame.index).date
    return frame.loc[~frame.index.duplicated(keep="last")].sort_index()


def adjusted_price(frame, day, field):
    try:
        raw, adj, price, volume = (float(frame.loc[day, k]) for k in ("Close", "Adj Close", field, "Volume"))
        if not all(math.isfinite(v) and v > 0 for v in (raw, adj, price, volume)):
            return None
        adjusted = price * adj / raw
        return adjusted if math.isfinite(adjusted) and adjusted > 0 else None
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def stop_scenario(frame, signal_day, holding_days, atr_raw, multiplier=2.0):
    """Fixed stop from next open minus signal-day ATR, in adjusted units.
    Gap through stop fills at open; otherwise a low touching stop fills at stop.
    Missing/invalid OHLC invalidates the scenario, not the baseline.
    """
    try:
        atr_raw = float(atr_raw)
        signal_raw = float(frame.loc[signal_day, "Close"])
        signal_adj = adjusted_price(frame, signal_day, "Close")
        entry = adjusted_price(frame, holding_days[0], "Open")
        if signal_adj is None or entry is None or not all(math.isfinite(x) and x > 0 for x in (atr_raw, signal_raw, multiplier)):
            return None
        stop = entry - multiplier * atr_raw * signal_adj / signal_raw
        if not math.isfinite(stop) or stop <= 0:
            return None
        for day in holding_days:
            op, hi, lo, close = (adjusted_price(frame, day, field) for field in ("Open", "High", "Low", "Close"))
            if any(v is None for v in (op, hi, lo, close)) or not lo <= min(op, close) <= max(op, close) <= hi:
                return None
            if op <= stop:
                return {"exit_price": op, "exit_date": str(day), "exit_reason": "gap_stop", "stop_adjusted": stop}
            if lo <= stop:
                return {"exit_price": stop, "exit_date": str(day), "exit_reason": "intraday_stop", "stop_adjusted": stop}
        return {"exit_price": close, "exit_date": str(holding_days[-1]), "exit_reason": "time_exit", "stop_adjusted": stop}
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        return None


def study(market, frames, start, end, hold=5, fee_bps=15, limit=5, mode="auto", scanner=scan, stop_atr=None):
    if market not in POOLS or mode not in MODES or start > end or not 1 <= hold <= 20 or not 1 <= limit <= 20 or not 0 <= fee_bps <= 1000:
        raise ValueError("Invalid study parameters")
    if stop_atr is not None and (not math.isfinite(stop_atr) or not 0.5 <= stop_atr <= 5):
        raise ValueError("Stop ATR must be between 0.5 and 5")
    frames = {symbol(k, market): normalize(v) for k, v in frames.items()}
    if not 1 <= len(frames) <= 60:
        raise ValueError("Provide 1–60 symbols")
    sessions = sorted({d for f in frames.values() for d in f.index if isinstance(d, date) and d <= end})
    fee = fee_bps / 10000
    observations, daily, missing = [], [], []
    paired, missing_stop = [], []
    for i, day in enumerate(sessions):
        if day < start or i + hold >= len(sessions):
            continue
        entry_day, exit_day = sessions[i + 1], sessions[i + hold]
        # Strictly exclude later rows before invoking the live strategy.
        # Require a bar on the signal date rather than accepting stale quotes.
        past = {k: f.loc[f.index <= day] if day in f.index else pd.DataFrame() for k, f in frames.items()}
        def downloader(batch, **kwargs):
            return pd.concat({k: past[k].tail(90) for k in batch}, axis=1)
        now = datetime.combine(day, time(17), tzinfo=ZoneInfo(TZ[market]))
        result = scanner(market, list(frames), limit, now, downloader, adaptive=(mode == "auto"), strategy=MODES[mode])
        enough = result["valid_data_count"] / len(frames) >= .8
        daily.append({"date": str(day), "coverage": result["valid_data_count"] / len(frames),
                      "qualified": len(result["candidates"]) if enough else 0,
                      "status": result["status"] if enough else "insufficient_coverage"})
        if not enough:
            continue
        for row in result["candidates"]:
            ticker = row["symbol"]
            record = {"symbol": ticker, "strategy": row["strategy"], "signal_date": str(day),
                      "entry_date": str(entry_day), "exit_date": str(exit_day)}
            if row["bar_date"] != str(day):
                missing.append({**record, "reason": "stale_signal"})
                continue
            entry = adjusted_price(frames[ticker], entry_day, "Open")
            exit_price = adjusted_price(frames[ticker], exit_day, "Close")
            if entry is None or exit_price is None:
                missing.append({**record, "reason": "missing_entry_or_exit"})
                continue
            net = exit_price * (1 - fee) / (entry * (1 + fee)) - 1
            if not math.isfinite(net):
                missing.append({**record, "reason": "invalid_return"})
                continue
            observations.append({**record, "net_return": net})
            if stop_atr is not None:
                outcome = stop_scenario(frames[ticker], day, sessions[i+1:i+hold+1],
                                        row.get("atr14_raw"), stop_atr)
                if outcome is None:
                    missing_stop.append({**record, "reason": "missing_or_invalid_stop_inputs"})
                else:
                    stop_net = outcome["exit_price"] * (1-fee) / (entry*(1+fee)) - 1
                    if not math.isfinite(stop_net):
                        missing_stop.append({**record, "reason": "invalid_stop_return"})
                    else:
                        paired.append({**record, "baseline_net_return": net, "net_return": stop_net,
                                       "stop_exit_date": outcome["exit_date"], "exit_reason": outcome["exit_reason"],
                                       "stop_adjusted": outcome["stop_adjusted"]})
    def summarize(rows):
        returns = [r["net_return"] for r in rows]
        return {"observations": len(returns), "win_rate": sum(r > 0 for r in returns)/len(returns) if returns else None,
                "mean_net_return": mean(returns) if returns else None,
                "median_net_return": median(returns) if returns else None,
                "worst_net_return": min(returns) if returns else None}
    comparison = None
    if stop_atr is not None:
        def compare(rows):
            return {"baseline": summarize([{"net_return": r["baseline_net_return"]} for r in rows]),
                    "with_stop": summarize(rows),
                    "stop_exits": sum(r["exit_reason"] != "time_exit" for r in rows),
                    "mean_paired_difference": mean(r["net_return"]-r["baseline_net_return"] for r in rows) if rows else None}
        split = start + (end-start)//2
        comparison = {"atr_multiplier": stop_atr, "paired": compare(paired),
                      "by_strategy": {k: compare([r for r in paired if r["strategy"] == k]) for k in (PRIMARY, BREAKOUT, RECOVERY)},
                      "calendar_split": str(split),
                      "earlier": compare([r for r in paired if r["exit_date"] < str(split)]),
                      "later": compare([r for r in paired if r["signal_date"] >= str(split)]),
                      "cross_split_excluded_from_segments": sum(r["signal_date"] < str(split) <= r["exit_date"] for r in paired),
                      "missing_stop_outcomes": missing_stop, "observations": paired,
                      "limitations": ["same baseline signals only; entry-based fixed ATR stop",
                                      "gap fills at open, intraday fills at stop; no slippage or intraday liquidity model",
                                      "calendar halves are descriptive, not an independent out-of-sample test",
                                      "paired sample may exclude missing OHLC; not portfolio returns"]}
    return {"kind": "overlapping_signal_study_not_portfolio", "market": market, "mode": mode, "stop_comparison": comparison,
            "start": str(start), "end": str(end), "hold_sessions": hold, "fee_bps_per_side": fee_bps,
            "universe_size": len(frames), "summary": summarize(observations),
            "by_strategy": {s: summarize([r for r in observations if r["strategy"] == s]) for s in (PRIMARY, BREAKOUT, RECOVERY)},
            "missing_outcomes": missing, "daily": daily, "observations": observations,
            "limitations": ["current universe survivorship bias", "retrospectively adjusted prices",
                "observed sessions, not exchange calendar", "missing outcomes excluded from metrics",
                "overlapping signals; no portfolio return or maximum drawdown", "fees are illustrative, no market impact"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", choices=POOLS, default="hk")
    p.add_argument("--mode", choices=MODES, default="auto")
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--hold", type=int, default=5)
    p.add_argument("--fee-bps", type=float, default=15)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--stop-atr", type=float, help="Compare baseline with fixed entry-based ATR stop; e.g. 2")
    p.add_argument("--output", default="reports/shortline_signal_study.json")
    args = p.parse_args()
    cutoff = completed_cutoff(args.market)
    end = args.end or cutoff
    start = args.start or end - timedelta(days=180)
    if end > cutoff or start > end or (end-start).days > 366:
        p.error("Use a completed historical interval no longer than 366 days")
    if not 1 <= args.hold <= 20 or not 1 <= args.limit <= 20 or not 0 <= args.fee_bps <= 1000:
        p.error("Invalid hold, limit or fee")
    if args.stop_atr is not None and not 0.5 <= args.stop_atr <= 5:
        p.error("Stop ATR must be between 0.5 and 5")
    import yfinance as yf
    codes = [symbol(t, args.market) for t in POOLS[args.market]]
    frames = {}
    for i in range(0, len(codes), 10):
        batch = codes[i:i+10]
        try:
            data = yf.download(batch, start=str(start-timedelta(days=120)), end=str(end+timedelta(days=1)),
                               interval="1d", auto_adjust=False, group_by="ticker", threads=False, progress=False, timeout=15)
        except Exception:
            data = pd.DataFrame()
        for ticker in batch:
            frames[ticker] = data[ticker] if isinstance(data.columns,pd.MultiIndex) and ticker in data.columns.get_level_values(0) else pd.DataFrame()
    result = study(args.market, frames, start, end, args.hold, args.fee_bps, args.limit, args.mode, stop_atr=args.stop_atr)
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "by_strategy": result["by_strategy"],
                      "signal_days_evaluated": len(result["daily"]),
                      "insufficient_coverage_days": sum(d["status"]=="insufficient_coverage" for d in result["daily"]),
                      "missing_outcomes": len(result["missing_outcomes"]), "limitations": result["limitations"],
                      "stop_comparison": {k: (len(v) if k == "missing_stop_outcomes" else v) for k,v in result["stop_comparison"].items() if k != "observations"} if result["stop_comparison"] is not None else None}, indent=2))


if __name__ == "__main__":
    main()
