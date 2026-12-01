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


def study(market, frames, start, end, hold=5, fee_bps=15, limit=5, mode="auto", scanner=scan):
    if market not in POOLS or mode not in MODES or start > end or not 1 <= hold <= 20 or not 1 <= limit <= 20 or not 0 <= fee_bps <= 1000:
        raise ValueError("Invalid study parameters")
    frames = {symbol(k, market): normalize(v) for k, v in frames.items()}
    if not 1 <= len(frames) <= 60:
        raise ValueError("Provide 1–60 symbols")
    sessions = sorted({d for f in frames.values() for d in f.index if isinstance(d, date) and d <= end})
    fee = fee_bps / 10000
    observations, daily, missing = [], [], []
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
    def summarize(rows):
        returns = [r["net_return"] for r in rows]
        return {"observations": len(returns), "win_rate": sum(r > 0 for r in returns)/len(returns) if returns else None,
                "mean_net_return": mean(returns) if returns else None,
                "median_net_return": median(returns) if returns else None,
                "worst_net_return": min(returns) if returns else None}
    return {"kind": "overlapping_signal_study_not_portfolio", "market": market, "mode": mode,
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
    p.add_argument("--output", default="reports/shortline_signal_study.json")
    args = p.parse_args()
    cutoff = completed_cutoff(args.market)
    end = args.end or cutoff
    start = args.start or end - timedelta(days=180)
    if end > cutoff or start > end or (end-start).days > 366:
        p.error("Use a completed historical interval no longer than 366 days")
    if not 1 <= args.hold <= 20 or not 1 <= args.limit <= 20 or not 0 <= args.fee_bps <= 1000:
        p.error("Invalid hold, limit or fee")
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
    result = study(args.market, frames, start, end, args.hold, args.fee_bps, args.limit, args.mode)
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "by_strategy": result["by_strategy"],
                      "signal_days_evaluated": len(result["daily"]),
                      "insufficient_coverage_days": sum(d["status"]=="insufficient_coverage" for d in result["daily"]),
                      "missing_outcomes": len(result["missing_outcomes"]), "limitations": result["limitations"]}, indent=2))


if __name__ == "__main__":
    main()
