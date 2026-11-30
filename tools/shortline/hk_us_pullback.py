"""Experimental HK/US end-of-day pullback scanner; no trading or LLM calls."""
import argparse
import csv
import json
import math
from collections import Counter
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

# Illustrative, manually curated liquid-stock pools, NOT index membership lists.
POOLS = {
    "hk": "0005 0016 0027 0066 0175 0288 0388 0669 0700 0762 0883 0939 0941 1024 1211 1299 1810 2015 2318 2382 3690 3988 6690 9618 9888 9988 9999 0316 1919".split(),
    "us": "AAPL MSFT NVDA AMZN GOOGL META TSLA AMD AVGO JPM COST WMT NFLX QCOM MU ORCL CRM V MA UNH".split(),
}
TZ = {"hk": "Asia/Hong_Kong", "us": "America/New_York"}
MIN_AMOUNT = {"hk": 20_000_000, "us": 10_000_000}


def symbol(code, market):
    code = code.strip().upper()
    if market == "hk":
        code = code.removeprefix("HK").removesuffix(".HK")
        if not code.isdigit() or not 1 <= int(code) <= 9999:
            raise ValueError("Expected HK stock code 1–9999")
        return f"{int(code):04d}.HK"
    if not code or not code.replace("-", "").isalnum() or code.isdigit():
        raise ValueError("Invalid US ticker")
    return code


def completed_cutoff(market, now=None):
    now = now or datetime.now(ZoneInfo(TZ[market]))
    now = now.astimezone(ZoneInfo(TZ[market]))
    # Conservative buffer after regular session close. No intraday bars.
    return now.date() if now.time() >= time(16, 15) else now.date() - timedelta(days=1)


def evaluate(frame, ticker, market, cutoff):
    required = ["Close", "Adj Close", "Volume"]
    if not set(required).issubset(frame.columns):
        return None, "missing_columns"
    h = frame[required].apply(pd.to_numeric, errors="coerce").sort_index()
    h = h.loc[~h.index.duplicated(keep="last")]
    h = h.loc[pd.to_datetime(h.index).date <= cutoff]
    h = h.dropna(how="all").tail(40)
    if len(h) < 26 or not (h > 0).all().all() or not h.apply(lambda col: col.map(math.isfinite)).all().all():
        return None, "insufficient_or_invalid_bars"
    if (cutoff - pd.Timestamp(h.index[-1]).date()).days > 4:
        return None, "stale_data"
    c, v = h["Adj Close"], h["Volume"]
    ma5, ma10, ma20 = (float(c.tail(n).mean()) for n in (5, 10, 20))
    previous_ma20 = float(c.iloc[-25:-5].mean())
    close = float(c.iloc[-1])
    gap = close / ma20 - 1
    ratio = float(v.iloc[-1] / v.iloc[-21:-1].mean())
    pullback = 1 - close / float(c.iloc[-6:-1].max())
    liquidity = float((h["Close"] * v).iloc[-21:-1].median())
    vol = float(c.pct_change().tail(20).std())
    if not ma5 > ma10 > ma20 > previous_ma20:
        return None, "trend_filter"
    if not 0 <= gap <= 0.05 or not 0.01 <= pullback <= 0.08:
        return None, "pullback_filter"
    if ratio > 0.8:
        return None, "volume_filter"
    if liquidity < MIN_AMOUNT[market] or not math.isfinite(vol) or vol > 0.05:
        return None, "liquidity_or_volatility_filter"
    # Heuristic scores, not probabilities. All components bounded 0–1.
    trend = min(1, max(0, (ma20 / previous_ma20 - 1) / 0.025))
    score = 35 * trend + 25 * (1 - ratio / 0.8) + 25 * (1 - gap / 0.05) + 15 * (1 - vol / 0.05)
    return {"symbol": ticker, "market": market, "bar_date": str(pd.Timestamp(h.index[-1]).date()),
            "raw_close": round(float(h["Close"].iloc[-1]), 4), "adjusted_ma5": round(ma5, 4),
            "adjusted_ma10": round(ma10, 4), "adjusted_ma20": round(ma20, 4),
            "volume_ratio_prior20": round(ratio, 4), "pullback_pct": round(100 * pullback, 3),
            "median_daily_amount_prior20": round(liquidity), "daily_volatility_pct": round(vol * 100, 3),
            "score": round(score, 3)}, "passed"


def scan(market, tickers, limit=5, now=None, downloader=None):
    if not 1 <= limit <= 20:
        raise ValueError("limit must be 1–20")
    codes = list(dict.fromkeys(symbol(t, market) for t in tickers))
    if not codes or len(codes) > 60:
        raise ValueError("Use 1–60 tickers per pilot run")
    if downloader is None:
        import yfinance as yf
        downloader = yf.download
    cutoff = completed_cutoff(market, now)
    results, reasons = [], Counter()
    for i in range(0, len(codes), 10):
        batch = codes[i:i+10]
        try:
            data = downloader(batch, period="3mo", interval="1d", auto_adjust=False,
                              group_by="ticker", threads=False, progress=False, timeout=15)
        except Exception:
            reasons["download_error"] += len(batch)
            continue
        for ticker in batch:
            try:
                if isinstance(data.columns, pd.MultiIndex):
                    if ticker not in data.columns.get_level_values(0):
                        reasons["missing_ticker"] += 1
                        continue
                    frame = data[ticker]
                elif len(batch) == 1:
                    frame = data
                else:
                    reasons["missing_ticker"] += 1
                    continue
                row, reason = evaluate(frame, ticker, market, cutoff)
                reasons[reason] += 1
                if row is not None:
                    results.append(row)
            except (ValueError, TypeError, KeyError, OverflowError):
                reasons["invalid_data"] += 1
    results.sort(key=lambda r: (-r["score"], r["symbol"]))
    invalid = sum(reasons[k] for k in ("download_error", "missing_ticker", "missing_columns", "insufficient_or_invalid_bars", "stale_data", "invalid_data"))
    status = "data_unavailable" if invalid == len(codes) else "partial_data" if invalid else "complete"
    return {"status": status, "market": market, "strategy": "shrink_pullback_pilot", "cutoff": str(cutoff),
            "universe_size": len(codes), "passed": len(results), "limit": limit,
            "diagnostics": dict(reasons), "candidates": results[:limit]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=POOLS, default="hk")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--tickers", help="Comma-separated codes; maximum 60")
    parser.add_argument("--output", default="reports/shortline_screening.json")
    args = parser.parse_args()
    report = scan(args.market, args.tickers.split(",") if args.tickers else POOLS[args.market], args.limit)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if report["candidates"]:
        with output.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(report["candidates"][0]))
            writer.writeheader()
            writer.writerows(report["candidates"])
    else:
        # Avoid leaving a stale CSV that looks like a new successful run.
        output.with_suffix(".csv").unlink(missing_ok=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
