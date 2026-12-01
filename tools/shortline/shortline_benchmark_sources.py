"""Whole-series benchmark resolution; never splice prices or disguise proxies."""
from datetime import timedelta
import math
from pathlib import Path

import pandas as pd

INDEXES = {"hk": {"^HSI": "2800.HK", "^HSTECH": "3067.HK"},
           "us": {"^GSPC": "SPY", "^IXIC": "ONEQ"}}


def clean(frame):
    frame = frame.copy()
    frame.index = pd.to_datetime(frame.index).date
    if frame.index.has_duplicates or pd.isna(frame.index).any():
        raise ValueError("duplicate sessions")
    return frame.sort_index()


def valid(frame, sessions):
    if not sessions or not {"Open", "Close"}.issubset(frame.columns):
        return False
    try:
        values = frame.loc[list(sessions), ["Open", "Close"]].to_numpy(dtype=float)
        return all(math.isfinite(x) and x > 0 for x in values.ravel())
    except (KeyError, TypeError, ValueError):
        return False


def yahoo(ticker, start, end):
    import yfinance as yf
    f = yf.download(ticker, start=str(start), end=str(end+timedelta(days=1)),
                    auto_adjust=False, interval="1d", threads=False,
                    progress=False, timeout=15)
    if isinstance(f.columns, pd.MultiIndex):
        f = f.xs(ticker, axis=1, level="Ticker")
    return f


def eastmoney(ticker, start, end):
    import akshare as ak
    fn = getattr(ak, "stock_hk_index_daily_em", None) or ak.index_hk_daily_em
    f = fn(symbol=ticker.lstrip("^"))
    return f.rename(columns={"date": "Date", "open": "Open", "close": "Close"}).set_index("Date")


def sina(ticker, start, end):
    import akshare as ak
    f = ak.stock_hk_index_daily_sina(symbol=ticker.lstrip("^"))
    return f.rename(columns={"date": "Date", "open": "Open", "close": "Close"}).set_index("Date")


def resolve(market, index, sessions, csv_dir=None, fetch=yahoo, hk_fetch=eastmoney,
            sina_fetch=sina):
    proxy = INDEXES[market][index]
    if not sessions:
        raise ValueError("empty calendar")
    sessions = sorted(set(sessions))
    start, end = sessions[0], sessions[-1]
    attempts = []
    sources = [("yfinance", index, False, lambda: fetch(index, start, end))]
    if index == "^HSTECH":
        sources.append(("yfinance", "HSTECH.HK", False,
                        lambda: fetch("HSTECH.HK", start, end)))
    if market == "hk":
        sources.append(("akshare_eastmoney", index, False, lambda: hk_fetch(index, start, end)))
        sources.append(("akshare_sina", index, False, lambda: sina_fetch(index, start, end)))
    if csv_dir is not None:
        # Explicitly user-supplied index data; provenance not independently verified.
        sources.append(("user_csv", index, False, lambda: pd.read_csv(
            Path(csv_dir) / (index.lstrip("^")+".csv"), index_col="Date")))
    sources.append(("yfinance", proxy, True, lambda: fetch(proxy, start, end)))
    if index == "^HSTECH":
        sources.append(("yfinance", "3033.HK", True, lambda: fetch("3033.HK", start, end)))
    for provider, ticker, is_proxy, load in sources:
        try:
            frame = clean(load())
            if not valid(frame, sessions):
                raise ValueError("incomplete or invalid calendar coverage")
            return frame.loc[sessions], {"status": "proxy" if is_proxy else "exact",
                "requested": index, "symbol": ticker, "provider": provider,
                "price_basis": "unadjusted_price", "attempts": attempts}
        except Exception as exc:
            attempts.append({"provider": provider, "symbol": ticker, "reason": type(exc).__name__})
    return None, {"status": "unavailable", "requested": index, "attempts": attempts}
