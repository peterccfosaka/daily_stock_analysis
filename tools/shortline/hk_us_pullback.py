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
    "hk": "0005 0016 0027 0066 0175 0288 0388 0669 0700 0762 0883 0939 0941 1024 1211 1299 1810 2015 2318 2382 3690 3988 6690 9618 9888 9988 9999 0316 1919 0001 0002 0003 2388 0012 0017 0069 0083 0101 0135 0144 0151 0168 0241 0267 0322 0386 0688 0857 0960 0968 0981 1038 1093 1109 1177 1398 1928 2020 2269 2628".split(),
    "us": "AAPL MSFT NVDA AMZN GOOGL META TSLA AMD AVGO JPM COST WMT NFLX QCOM MU ORCL CRM V MA UNH XOM CVX COP SLB EOG BAC WFC GS MS C BRK-B PEP KO PG MCD SBUX NKE HD LOW TGT DIS CMCSA TMUS VZ T IBM NOW ADBE INTU AMAT LRCX KLAC TXN INTC ARM MRK JNJ ABBV LLY PFE".split(),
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


def _wilder(values, n=14):
    """Seed with the first n observations, then apply Wilder smoothing."""
    values = list(values)
    if len(values) < n:
        return None
    avg = sum(values[:n]) / n
    for value in values[n:]:
        avg = (avg * (n - 1) + value) / n
    return float(avg)


def risk_indicators(frame, h):
    """Indicators on completed adjusted bars; price levels in latest raw units.
    No target is invented when recent resistance is below the reference close.
    """
    c = h["Adj Close"]
    delta = c.diff().dropna()
    gain = _wilder(delta.clip(lower=0))
    loss = _wilder(-delta.clip(upper=0))
    rsi = None if gain is None or loss is None else (
        50.0 if gain == loss == 0 else 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss))
    macd = c.ewm(span=12, adjust=False, min_periods=12).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean()
    signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()

    def number(x, digits=4):
        return round(float(x), digits) if x is not None and math.isfinite(x) else None

    scale = float(h["Close"].iloc[-1] / c.iloc[-1])
    out = {"rsi14": number(rsi, 2), "macd_adjusted": number(macd.iloc[-1]),
           "macd_signal_adjusted": number(signal.iloc[-1]),
           "macd_histogram_adjusted": number((macd - signal).iloc[-1]),
           "atr14_raw": None, "atr_pct": None, "risk_reference_close": number(h["Close"].iloc[-1]),
           "illustrative_stop": None, "prior20_resistance": None, "reward_risk_ratio": None,
           "risk_status": "missing_or_invalid_ohlc"}
    if not {"High", "Low"}.issubset(frame.columns):
        return out
    q = frame.sort_index()
    q = q.loc[~q.index.duplicated(keep="last")].reindex(h.index)
    high, low = (pd.to_numeric(q[k], errors="coerce") for k in ("High", "Low"))
    raw = h["Close"]
    valid = high.map(math.isfinite) & low.map(math.isfinite) & (low > 0) & (high >= raw) & (low <= raw)
    if "Open" in q.columns:
        op = pd.to_numeric(q["Open"], errors="coerce")
        valid &= op.map(math.isfinite) & (op >= low) & (op <= high)
    if not valid.all():
        return out
    factor = c / raw
    ah, al = high * factor, low * factor
    prev = c.shift(1)
    tr = pd.concat([ah - al, (ah - prev).abs(), (al - prev).abs()], axis=1).max(axis=1).iloc[1:]
    atr = _wilder(tr)
    if atr is None or not math.isfinite(atr) or atr <= 0:
        out["risk_status"] = "atr_unavailable"
        return out
    atr *= scale
    entry = float(raw.iloc[-1])
    stop = entry - 2 * atr
    resistance = float(ah.iloc[-21:-1].max() * scale)
    out.update(atr14_raw=number(atr), atr_pct=number(100 * atr / entry, 2),
               prior20_resistance=number(resistance))
    if stop <= 0 or round(stop, 4) >= round(entry, 4):
        out["risk_status"] = "stop_unavailable"
        return out
    out["illustrative_stop"] = number(stop)
    if resistance <= entry:
        out["risk_status"] = "no_overhead_resistance"
        return out
    out["reward_risk_ratio"] = number((resistance - entry) / (entry - stop), 2)
    out["risk_status"] = "illustrative_only"
    return out


def _features(frame, ticker, market, cutoff):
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
    return {**risk_indicators(frame, h), "symbol": ticker, "market": market, "bar_date": str(pd.Timestamp(h.index[-1]).date()),
            "raw_close": round(float(h["Close"].iloc[-1]), 4), "adjusted_ma5": round(ma5, 4),
            "adjusted_ma10": round(ma10, 4), "adjusted_ma20": round(ma20, 4),
            "volume_ratio_prior20": round(ratio, 4), "pullback_pct": round(100 * pullback, 3),
            "median_daily_amount_prior20": round(liquidity), "daily_volatility_pct": round(vol * 100, 3),
            "_ma5": ma5, "_ma10": ma10, "_ma20": ma20, "_prev20": previous_ma20,
            "_gap": gap, "_ratio": ratio, "_pullback": pullback, "_liq": liquidity, "_vol": vol,
            "_close": close, "_prev_close": float(c.iloc[-2]),
            "_prior_high20": float(c.iloc[-21:-1].max()),
            "_prev_ma5": float(c.iloc[-6:-1].mean()),
            "_prev_ma10": float(c.iloc[-11:-1].mean())}, "valid"


def _risk_ok(f):
    return f["_liq"] >= MIN_AMOUNT[f["market"]] and math.isfinite(f["_vol"]) and f["_vol"] <= 0.05


def _clip(x):
    return min(1.0, max(0.0, x))


def _public(f, strategy, score, **extra):
    return {**{k: v for k, v in f.items() if not k.startswith("_")},
            "strategy": strategy, "score": round(score, 3), **extra}


PRIMARY = "shrink_pullback_pilot"
BREAKOUT = "volume_breakout_pilot"
RECOVERY = "trend_recovery_pilot"


def _strict(f):
    ma5, ma10, ma20, prev = (f[k] for k in ("_ma5", "_ma10", "_ma20", "_prev20"))
    gap, ratio, pullback, vol = (f[k] for k in ("_gap", "_ratio", "_pullback", "_vol"))
    if not ma5 > ma10 > ma20 > prev:
        return None, "trend_filter"
    if not 0 <= gap <= 0.05 or not 0.01 <= pullback <= 0.08:
        return None, "pullback_filter"
    if ratio > 0.8:
        return None, "volume_filter"
    if not _risk_ok(f):
        return None, "liquidity_or_volatility_filter"
    score = 35 * _clip((ma20 / prev - 1) / 0.025) + 25 * (1 - ratio / 0.8) + 25 * (1 - gap / 0.05) + 15 * (1 - vol / 0.05)
    return _public(f, PRIMARY, score, signal="qualified"), "passed"


def evaluate(frame, ticker, market, cutoff):
    f, reason = _features(frame, ticker, market, cutoff)
    return _strict(f) if f is not None else (None, reason)


def _alternative(f, strategy):
    if not _risk_ok(f):
        return None
    gap, ratio, vol = f["_gap"], f["_ratio"], f["_vol"]
    slope = f["_ma20"] / f["_prev20"] - 1
    move = f["_close"] / f["_prev_close"] - 1
    if strategy == BREAKOUT:
        breakout = f["_close"] / f["_prior_high20"] - 1
        if not (f["_ma5"] > f["_ma10"] > f["_ma20"] and slope > 0
                and 0 < breakout <= 0.04 and 0 < gap <= 0.12
                and 1.5 <= ratio <= 4 and 0 < move <= 0.06):
            return None
        score = 35 * _clip(slope / 0.025) + 25 * _clip((ratio - 1.5) / 2.5) + 25 * (1 - breakout / 0.04) + 15 * (1 - vol / 0.05)
    elif strategy == RECOVERY:
        # Early repair, not a falling-knife reversal: require short MA crossover,
        # a rising close above MA5, and proximity to MA20 with limited downside.
        if not (f["_prev_ma5"] <= f["_prev_ma10"] and f["_ma5"] > f["_ma10"]
                and f["_close"] > f["_ma5"] and -0.03 <= gap <= 0.05
                and slope >= -0.02 and 0 < move <= 0.06 and 0.8 <= ratio <= 2.5):
            return None
        score = 35 * _clip((slope + 0.02) / 0.045) + 25 * _clip(move / 0.06) + 25 * (1 - abs(gap) / 0.05) + 15 * (1 - vol / 0.05)
    else:
        raise ValueError("Unknown alternative strategy")
    return _public(f, strategy, score, signal="qualified")


def _near(f):
    # Observations must still meet data and risk gates. Never treated as qualified.
    if not _risk_ok(f):
        return None
    gaps = [
        ("MA5_not_above_MA10", max(0., (f["_ma10"] - f["_ma5"]) / f["_ma10"]) + (1e-8 if f["_ma5"] <= f["_ma10"] else 0)),
        ("MA10_not_above_MA20", max(0., (f["_ma20"] - f["_ma10"]) / f["_ma20"]) + (1e-8 if f["_ma10"] <= f["_ma20"] else 0)),
        ("MA20_not_rising", max(0., (f["_prev20"] - f["_ma20"]) / f["_prev20"]) + (1e-8 if f["_ma20"] <= f["_prev20"] else 0)),
        ("price_outside_MA20_band", max(0., -f["_gap"], f["_gap"] - .05)),
        ("pullback_outside_band", max(0., .01 - f["_pullback"], f["_pullback"] - .08)),
        ("volume_not_contracting", max(0., f["_ratio"] - .8) / 10),
    ]
    failures = [(name, d) for name, d in gaps if d > 0]
    # At most two small misses; large deviations and persistent downtrends excluded.
    distance = sum(d for _, d in failures)
    if not failures or len(failures) > 2 or any(d > .025 for _, d in failures) or distance > .04:
        return None
    return _public(f, PRIMARY, 100 * (1 - distance / .04), signal="watch_only",
                   unmet_conditions=[name for name, _ in failures], distance=round(distance, 8))

def pool_regime(breadth, valid_count, universe_size):
    """Heuristic based on the curated pool, not a broad market index."""
    if universe_size < 20:
        return "small_sample"
    if valid_count / universe_size < .8 or breadth is None:
        return "insufficient_coverage"
    if breadth < .35:
        return "defensive"
    if breadth >= .60:
        return "constructive"
    return "mixed"


def fallback_order(regime, alternatives):
    """Keep hard filters; choose strategy order rather than forcing candidates."""
    if regime == "insufficient_coverage":
        return []
    if regime == "defensive":
        return [RECOVERY]
    if regime == "constructive":
        return [BREAKOUT, RECOVERY]
    if regime == "mixed":
        return [RECOVERY, BREAKOUT]
    # Small custom pools cannot reliably represent market conditions.
    return sorted((BREAKOUT, RECOVERY), key=lambda k: (-len(alternatives[k]), k != RECOVERY))


def scan(market, tickers, limit=5, now=None, downloader=None, adaptive=True, strategy=None):
    if strategy not in (None, PRIMARY, BREAKOUT, RECOVERY):
        raise ValueError('Unknown strategy')
    if strategy is not None:
        adaptive = False
    if not 1 <= limit <= 20:
        raise ValueError("limit must be 1–20")
    codes = list(dict.fromkeys(symbol(t, market) for t in tickers))
    if not codes or len(codes) > 60:
        raise ValueError("Use 1–60 tickers per pilot run")
    if downloader is None:
        import yfinance as yf
        downloader = yf.download
    cutoff = completed_cutoff(market, now)
    results, reasons, features = [], Counter(), []
    data_failures = {}
    for i in range(0, len(codes), 10):
        batch = codes[i:i+10]
        try:
            data = downloader(batch, period="3mo", interval="1d", auto_adjust=False,
                              group_by="ticker", threads=False, progress=False, timeout=15)
        except Exception:
            reasons["download_error"] += len(batch)
            data_failures.update({ticker: "download_error" for ticker in batch})
            continue
        for ticker in batch:
            try:
                if isinstance(data.columns, pd.MultiIndex):
                    if ticker not in data.columns.get_level_values(0):
                        reasons["missing_ticker"] += 1
                        data_failures[ticker] = "missing_ticker"
                        continue
                    frame = data[ticker]
                elif len(batch) == 1:
                    frame = data
                else:
                    reasons["missing_ticker"] += 1
                    data_failures[ticker] = "missing_ticker"
                    continue
                f, reason = _features(frame, ticker, market, cutoff)
                row = None
                if f is not None:
                    features.append(f)
                    row, reason = _strict(f)
                else:
                    data_failures[ticker] = reason
                reasons[reason] += 1
                if row is not None:
                    results.append(row)
            except (ValueError, TypeError, KeyError, OverflowError):
                reasons["invalid_data"] += 1
                data_failures[ticker] = "invalid_data"
    results.sort(key=lambda r: (-r["score"], r["symbol"]))
    invalid = sum(reasons[k] for k in ("download_error", "missing_ticker", "missing_columns", "insufficient_or_invalid_bars", "stale_data", "invalid_data"))
    status = "data_unavailable" if invalid == len(codes) else "partial_data" if invalid else "complete"
    primary_count = len(results)
    manual_rows = results if strategy in (None, PRIMARY) else [r for f in features if (r := _alternative(f, strategy)) is not None]
    manual_rows.sort(key=lambda r: (-r['score'], r['symbol']))
    chosen = manual_rows[:limit]
    used = {r["symbol"] for r in chosen}
    breadth = (sum(f["_gap"] > 0 for f in features) / len(features)) if features else None
    regime = pool_regime(breadth, len(features), len(codes))
    alternatives = {}
    selected_fallbacks = []
    if adaptive and len(chosen) < limit and status != "data_unavailable":
        for fallback in (BREAKOUT, RECOVERY):
            rows = [_alternative(f, fallback) for f in features if f["symbol"] not in used]
            alternatives[fallback] = sorted((r for r in rows if r is not None), key=lambda r: (-r["score"], r["symbol"]))
        for fallback in fallback_order(regime, alternatives):
            # A stock may meet both strategies; keep only its first signal.
            used = {r["symbol"] for r in chosen}
            add = [r for r in alternatives[fallback] if r["symbol"] not in used][:limit - len(chosen)]
            if add:
                chosen.extend(add)
                selected_fallbacks.append(fallback)
            if len(chosen) >= limit:
                break
    used = {r["symbol"] for r in chosen}
    watch = []
    if adaptive and len(chosen) < limit:
        watch = [_near(f) for f in features if f["symbol"] not in used]
        watch = sorted((r for r in watch if r is not None), key=lambda r: (r["distance"], r["symbol"]))[:limit-len(chosen)]
    return {"status": status, "market": market, "strategy": strategy or PRIMARY, "cutoff": str(cutoff),
            "universe_size": len(codes), "passed": primary_count, "limit": limit,
            "diagnostics": dict(reasons), "data_failures": data_failures, "candidates": chosen, "adaptive": adaptive,
            "qualified_count": len(chosen), "manual_pass_count": len(manual_rows),
            "selected_fallback": selected_fallbacks[0] if selected_fallbacks else None,
            "selected_fallbacks": selected_fallbacks, "pool_regime": regime,
            "pool_coverage": round(len(features) / len(codes), 4),
            "alternative_pass_counts": {k: len(v) for k, v in alternatives.items()},
            "pool_breadth_above_ma20": round(breadth, 4) if breadth is not None else None,
            "watchlist": watch, "valid_data_count": len(features),
            "bar_date_counts": dict(Counter(f["bar_date"] for f in features))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=POOLS, default="hk")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--tickers", help="Comma-separated codes; maximum 60")
    parser.add_argument("--output", default="reports/shortline_screening.json")
    parser.add_argument("--strict-only", action="store_true", help="Disable adaptive fallback and near-miss watchlist")
    args = parser.parse_args()
    report = scan(args.market, args.tickers.split(",") if args.tickers else POOLS[args.market], args.limit, adaptive=not args.strict_only)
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
