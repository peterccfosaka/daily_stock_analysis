"""Strict, non-mutating OHLCV checks for US screening data."""
from __future__ import annotations

import numpy as np
import pandas as pd

_COLUMNS = {
    "Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume",
    "开盘": "open", "最高": "high", "最低": "low", "收盘": "close", "成交量": "volume",
    "日期": "date", "Date": "date", "trade_date": "date",
}


def require_complete_ohlcv(frame: pd.DataFrame) -> None:
    """Reject malformed bars before normalization; never fill or drop a bar."""
    if frame.empty:
        raise ValueError("invalid_ohlcv: empty history")
    data = frame.rename(columns=_COLUMNS)
    cols = ["open", "high", "low", "close", "volume"]
    if data.columns.has_duplicates or not set(cols).issubset(data.columns):
        raise ValueError("invalid_ohlcv: missing or duplicate columns")
    values = data[cols].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(values.to_numpy(dtype=float, na_value=np.nan)).all():
        raise ValueError("invalid_ohlcv: missing or nonfinite values")
    o, h, l, c, v = (values[col] for col in cols)
    if ((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0) | (v < 0) |
            (h < o) | (h < c) | (l > o) | (l > c) | (h < l)).any():
        raise ValueError("invalid_ohlcv: inconsistent price or volume")
    dates = data["date"] if "date" in data else data.index
    labels = pd.to_datetime(pd.Index(dates).astype(str).str[:10], errors="coerce", format="mixed")
    if labels.isna().any() or labels.has_duplicates or not labels.is_monotonic_increasing:
        raise ValueError("invalid_ohlcv: invalid, duplicate or unordered session dates")


# Candidate source only: never feed these bars into the frozen strategy.
def fetch_datacedar_candidate(symbol: str, exchange: str, start, end) -> pd.DataFrame:
    """Fetch adjusted historical candidate bars, without exposing credentials.

    The exchange must be explicitly supplied; ticker alone is not sufficient.
    Requests are serialized and spaced within this process. No automatic
    retries, redirects, raw fallback, or paid-plan upgrades are performed.
    """
    import os
    import re
    import requests
    from datetime import date

    if exchange not in {"nasdaq", "nyse"} or not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,14}", symbol):
        raise ValueError("datacedar: unsupported instrument identity")
    start, end = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    if not 0 <= (end - start).days <= 365:
        raise ValueError("datacedar: invalid date range")
    key = os.getenv("DATACEDAR_KEY", "").strip()
    if not key:
        raise RuntimeError("datacedar: missing credential")
    import time
    global _datacedar_last_call
    with _datacedar_lock:
        time.sleep(max(0.0, 1.1 - (time.monotonic() - _datacedar_last_call)))
        try:
            response = requests.get(
                f"https://api.datacedar.com/v3/stocks/{exchange}:{symbol}/bars",
                headers={"Authorization": "Bearer " + key},
                params={"timeframe": "1d", "start": start.isoformat(),
                        "end": end.isoformat(), "adjustment": "all",
                        "order": "desc", "limit": 400},
                timeout=15, allow_redirects=False,
            )
        except requests.RequestException:
            raise RuntimeError("datacedar: transport failure") from None
        finally:
            _datacedar_last_call = time.monotonic()
    if response.status_code != 200:
        raise RuntimeError(f"datacedar: HTTP {response.status_code}")
    try:
        payload = response.json()
        meta = payload["meta"]
        if (meta["sid"] != f"{exchange}:{symbol}" or meta["currency"] != "USD"
                or meta["timezone"] != "America/New_York"
                or meta["daily_mode"] != "session"):
            raise ValueError("identity mismatch")
        frame = pd.DataFrame(payload["data"])
        # The vendor may serialize epoch milliseconds as decimal strings.
        # Reject malformed values rather than silently rounding or dropping bars.
        timestamps = frame["ts_ms"].map(str)
        if not timestamps.str.fullmatch(r"[0-9]{13}").all():
            raise ValueError("invalid epoch milliseconds")
        milliseconds = timestamps.astype("int64")
        frame["date"] = pd.to_datetime(milliseconds, unit="ms", utc=True).dt.tz_convert(
            "America/New_York").dt.strftime("%Y-%m-%d")
        frame = frame[["date", "open", "high", "low", "close", "volume"]].sort_values("date").reset_index(drop=True)
        require_complete_ohlcv(frame)
        if frame["date"].min() < start.isoformat() or frame["date"].max() > end.isoformat():
            raise ValueError("date range mismatch")
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("datacedar: invalid candidate response") from None
    frame.attrs.update({"daily_source": "datacedar", "requested_adjustment": "all",
                        "data_quality_status": "Provisional", "strategy_eligible": False})
    return frame


def assess_datacedar_candidate(frame: pd.DataFrame, expected_date) -> dict:
    """Check calendar coverage. Even a fresh candidate remains provisional."""
    from src.core.trading_calendar import get_trading_dates

    require_complete_ohlcv(frame)
    dates = pd.DatetimeIndex(pd.to_datetime(frame["date"], format="%Y-%m-%d"))
    expected = pd.Timestamp(expected_date).normalize()
    if dates[-1] > expected:
        raise ValueError("datacedar: future session")
    sessions = get_trading_dates("us", dates[0].date(), dates[-1].date())
    if sessions is None or not dates.equals(sessions):
        raise ValueError("datacedar: missing or unverifiable sessions")
    return {"status": "Provisional" if dates[-1] == expected else "Stale",
            "data_session_date": dates[-1].date().isoformat(),
            "expected_session_date": expected.date().isoformat(),
            "strategy_eligible": False,
            "reason": "adjustment_equivalence_unverified"}


import threading

_datacedar_lock = threading.Lock()
_datacedar_last_call = 0.0


def intraday_reference(frame: pd.DataFrame, session_open, session_close, *, now) -> dict:
    """Return a reference price only for a complete, closed regular session.

    Never reconstruct a strategy OHLCV bar or mark the price as official.
    """
    opened, closed, observed = map(pd.Timestamp, (session_open, session_close, now))
    if any(t.tzinfo is None for t in (opened, closed, observed)):
        raise ValueError("intraday: timezone required")
    opened, closed, observed = (t.tz_convert("America/New_York") for t in (opened, closed, observed))
    if closed <= opened or observed < closed or opened.date() != closed.date():
        raise ValueError("intraday: session not completed or invalid")
    if (closed - opened) % pd.Timedelta(minutes=5):
        raise ValueError("intraday: unsupported session duration")
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError("intraday: timezone-aware timestamps required")
    index = frame.index.tz_convert("America/New_York")
    expected = pd.date_range(opened, closed, freq="5min", inclusive="left")
    if not index.equals(expected):
        raise ValueError("intraday: incomplete or unexpected bars")
    cols = ["Open", "High", "Low", "Close", "Volume"]
    if frame.columns.has_duplicates or not set(cols).issubset(frame.columns):
        raise ValueError("intraday: missing or duplicate columns")
    v = frame[cols].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(v.to_numpy(dtype=float, na_value=np.nan)).all():
        raise ValueError("intraday: missing or nonfinite values")
    o, h, l, c, volume = (v[col] for col in cols)
    if ((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0) | (volume < 0) |
            (h < o) | (h < c) | (l > o) | (l > c) | (h < l)).any():
        raise ValueError("intraday: inconsistent values")
    return {
        "status": "Provisional", "source": "yfinance_5m",
        "data_session_date": opened.date().isoformat(),
        "reference_price": float(c.iloc[-1]),
        "reference_price_basis": "unadjusted_last_5m_close",
        "last_bar_start": index[-1].isoformat(),
        "session_close": closed.isoformat(),
        "observed_at": observed.isoformat(),
        "bars": len(index), "strategy_eligible": False,
    }


def fetch_intraday_reference(symbol: str, *, now=None) -> dict:
    """Read-only optional reference adapter; no automatic strategy integration."""
    import re
    import yfinance as yf
    from src.core.trading_calendar import (
        MarketPhase, build_market_phase_context, _session_open_close_for_today,
    )
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,14}", symbol):
        raise ValueError("intraday: unsupported symbol")
    if now is not None and pd.Timestamp(now).tzinfo is None:
        raise ValueError("intraday: timezone required")
    context = build_market_phase_context(market="us", current_time=now)
    if context.phase == MarketPhase.UNKNOWN or "calendar_error" in context.warnings:
        raise ValueError("intraday: unavailable calendar")
    day = context.effective_daily_bar_date
    session = pd.Timestamp(day).tz_localize("America/New_York").to_pydatetime()
    opened, closed = _session_open_close_for_today("us", session)
    if opened is None or closed is None:
        raise ValueError("intraday: unavailable session")
    if context.market_local_time < closed:
        raise ValueError("intraday: session not completed")
    data = yf.Ticker(symbol).history(
        start=day.isoformat(),
        end=(pd.Timestamp(day) + pd.Timedelta(days=1)).date().isoformat(),
        interval="5m", auto_adjust=False, prepost=False, timeout=15,
    )
    return intraday_reference(data, opened, closed, now=context.market_local_time)


def compare_hk_repair_reference(symbol, candidate):
    """Bounded raw OHLCV corroboration; never establishes strategy eligibility."""
    import os
    import re
    import time
    import requests
    from datetime import timedelta

    if not re.fullmatch(r"[0-9]{4}\.HK", symbol):
        return {"status": "identity_unverified"}
    flags = candidate.get("Repaired?")
    if flags is None or not flags.eq(True).any():
        return {"status": "repair_scope_unverified"}
    rows = candidate.loc[flags.eq(True)]
    if len(rows) != 1:
        return {"status": "repair_scope_unverified"}
    day = rows.index[0].date()
    key = os.getenv("DATACEDAR_KEY", "").strip()
    if not key:
        return {"status": "reference_unavailable"}
    global _datacedar_last_call
    sid = "hkex:" + symbol[:4]
    with _datacedar_lock:
        time.sleep(max(0., 3. - (time.monotonic() - _datacedar_last_call)))
        try:
            response = requests.get(
                f"https://api.datacedar.com/v3/stocks/{sid}/bars",
                headers={"Authorization": "Bearer " + key},
                params={"timeframe": "1d", "adjustment": "raw", "order": "asc",
                        "start": str(day-timedelta(days=4)),
                        "end": str(day+timedelta(days=4)), "limit": 20},
                timeout=15, allow_redirects=False)
        except requests.RequestException:
            return {"status": "reference_unavailable"}
        finally:
            _datacedar_last_call = time.monotonic()
    if response.status_code != 200:
        return {"status": "rate_limited" if response.status_code == 429 else "reference_unavailable"}
    try:
        payload = response.json()
        meta = payload["meta"]
        if (meta["sid"] != sid or meta["currency"] != "HKD" or
                meta["timezone"] != "Asia/Hong_Kong" or meta["daily_mode"] != "session"):
            return {"status": "identity_unverified"}
        matches = [b for b in payload["data"] if b.get("exchange_date") == str(day)]
        if len(matches) != 1:
            return {"status": "reference_session_missing"}
        bar = matches[0]
        if bar.get("adjustment") != "raw":
            return {"status": "reference_basis_unverified"}
        require_complete_ohlcv(pd.DataFrame([{**bar, "date": str(day)}]))
        providers = bar.get("providers")
        if not isinstance(providers, list) or not all(isinstance(x, str) for x in providers):
            return {"status": "reference_source_unverified"}
        prices = all(abs(float(bar[col.lower()])-float(rows.iloc[0][col])) <= 0.0001
                     for col in ("Open", "High", "Low", "Close"))
        volume = float(bar["volume"]) == float(rows.iloc[0]["Volume"])
        independent = len(set(providers)) >= 2 and not any("yahoo" in p.lower() for p in providers)
        return {"status": ("raw_match_basis_unverified" if independent else "raw_match_source_overlap")
                if prices and volume else "reference_mismatch",
                "session": str(day), "providers": providers[:10],
                "price_basis": "raw", "strategy_eligible": False}
    except (KeyError, TypeError, ValueError, OverflowError, IndexError):
        return {"status": "reference_invalid"}
