"""Optional read-only reference quotes for the US pilot; never strategy inputs."""
from datetime import timedelta
from threading import Lock
from time import monotonic

from src.shortline_data_guard import expected_session
from src.services.screening.data_quality import (
    fetch_datacedar_candidate, assess_datacedar_candidate, fetch_intraday_reference,
)

_lock = Lock()
_cache = {}
_last_request = None


def reference_quotes(symbol, exchange):
    """One explicit lookup, no automatic pool scans, no retries or AI calls."""
    from tools.shortline.hk_us_pullback import POOLS
    if symbol not in POOLS["us"] or exchange not in {"nasdaq", "nyse"}:
        raise ValueError("unsupported instrument")
    day = expected_session("us")
    result = {"symbol": symbol, "exchange": exchange,
              "expected_session_date": str(day) if day else None,
              "strategy_eligible": False, "references": []}
    if day is None:
        return result
    key = (symbol, exchange, str(day))
    global _last_request
    # Nonblocking process-wide guard: never queue a burst of vendor calls.
    if not _lock.acquire(blocking=False):
        raise RuntimeError("reference_busy")
    try:
        now = monotonic()
        cached = _cache.get(key)
        if cached and now - cached[0] < 900:
            return cached[1]
        if _last_request is not None and now - _last_request < 60:
            raise RuntimeError("reference_cooldown")
        _last_request = now
        refs = result["references"]
        try:
            frame = fetch_datacedar_candidate(symbol, exchange, day-timedelta(days=10), day+timedelta(days=1))
            quality = assess_datacedar_candidate(frame, day)
            refs.append({"source": "datacedar", "status": quality["status"],
                         "data_session_date": quality["data_session_date"],
                         "reference_price": float(frame.iloc[-1]["close"]),
                         "reference_price_basis": "requested_adjusted_all_unverified",
                         "strategy_eligible": False})
        except Exception:
            refs.append({"source": "datacedar", "status": "Invalid", "strategy_eligible": False})
        try:
            quote = fetch_intraday_reference(symbol)
            if quote["data_session_date"] != str(day):
                raise ValueError("session mismatch")
            refs.append({"source": "yfinance_5m", "status": "Provisional",
                         "data_session_date": quote["data_session_date"],
                         "reference_price": quote["reference_price"],
                         "reference_price_basis": "unadjusted_last_5m_close",
                         "strategy_eligible": False})
        except Exception:
            refs.append({"source": "yfinance_5m", "status": "Invalid", "strategy_eligible": False})
        if len(_cache) >= 120:
            _cache.clear()
        _cache[key] = (monotonic(), result)
        return result
    finally:
        _lock.release()
