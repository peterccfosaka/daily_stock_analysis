"""Live pilot data gate; separate from frozen strategy and historical research."""
from copy import deepcopy
from datetime import datetime, timezone

import pandas as pd

from src.core.trading_calendar import (
    MarketPhase, build_market_phase_context, get_trading_dates,
)
from src.services.screening.data_quality import require_complete_ohlcv


def expected_session(market, now=None):
    context = build_market_phase_context(market=market, current_time=now)
    if context.phase == MarketPhase.UNKNOWN or any(
        w in context.warnings for w in ("calendar_error", "calendar_unavailable")
    ):
        return None
    return context.effective_daily_bar_date


# Reviewed HKEX notices; exact full-session dates only. No network calls.
_SUSPENSION_EVIDENCE = {
    ("0017.HK", "2026-11-13"): {
        "halt_date": "2026-11-13", "resume_date": "2026-11-16",
        "halt_url": "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1113/2026111300062_c.htm",
        "resume_url": "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1116/2026111600157.htm",
        "source": "HKEX", "verified": True,
    }
}


def zero_volume_record(ticker, frame, evidence_lookup=None):
    """Classify zero-volume sessions without changing any input bars."""
    days = [str(d.date()) for d in frame.index[pd.to_numeric(frame["Volume"], errors="coerce").eq(0)]]
    if not days:
        return None
    evidence = [deepcopy(_SUSPENSION_EVIDENCE[(ticker, day)])
                for day in days if (ticker, day) in _SUSPENSION_EVIDENCE]
    if evidence_lookup is not None and ticker.endswith(".HK"):
        from src.services.screening.hkex_suspension import official_url
        for day in days:
            if (ticker, day) in _SUSPENSION_EVIDENCE:
                continue
            try:
                found = evidence_lookup(ticker, day)
                if (isinstance(found, dict) and found.get("verified") is True
                        and found.get("source") == "HKEX"
                        and found.get("halt_date") == day
                        and pd.Timestamp(found["resume_date"]).date() > pd.Timestamp(day).date()
                        and official_url(found.get("halt_url"))
                        and official_url(found.get("resume_url"))
                        and found["halt_url"] != found["resume_url"]):
                    evidence.append(deepcopy(found))
            except Exception:
                # External evidence is optional; failures cannot promote a bar.
                continue
    confirmed = len(evidence) == len(days)
    return {"symbol": ticker,
            "status": "Confirmed Suspension" if confirmed else "Unverified Zero Volume",
            "reason": "confirmed_suspension" if confirmed else "unverified_zero_volume",
            "dates": days, "evidence": evidence, "strategy_eligible": False,
            "data_integrity": confirmed}


def guarded_download(market, expected, downloader, *, individual=None, repair=None, audit=None, crosscheck=None, evidence_lookup=None):
    """Recover missing HK/US histories with bounded raw retries; quarantine HK repairs."""
    records = audit if audit is not None else []
    budget = 6
    reference_budget = 2

    def validate(data, ticker, single):
        if isinstance(data.columns, pd.MultiIndex):
            frame = data[ticker].copy()
        elif single:
            frame = data.copy()
        else:
            raise ValueError("missing ticker")
        dates = pd.DatetimeIndex(pd.to_datetime(
            frame.index.astype(str).str[:10], format="%Y-%m-%d"))
        frame.index = dates
        frame = frame.loc[dates.date <= expected].tail(40)
        require_complete_ohlcv(frame)
        adjusted = pd.to_numeric(frame["Adj Close"], errors="coerce")
        if not adjusted.map(lambda x: pd.notna(x) and 0 < x < float("inf")).all():
            raise ValueError("invalid adjusted close")
        if len(frame) < 26 or frame.index[-1].date() != expected:
            raise ValueError("incomplete session history")
        sessions = get_trading_dates(market, frame.index[0].date(), expected)
        if sessions is None or not frame.index.equals(sessions):
            raise ValueError("missing sessions")
        return frame

    def download(batch, **kwargs):
        nonlocal budget, reference_budget
        if expected is None:
            raise ValueError("pilot calendar unavailable")
        try:
            data = downloader(batch, **kwargs)
        except Exception:
            if market not in ("hk", "us") or individual is None:
                raise
            data = pd.DataFrame()
        frames = {}
        for ticker in batch:
            try:
                frame = validate(data, ticker, len(batch) == 1)
                zero = zero_volume_record(ticker, frame, evidence_lookup if market == "hk" else None)
                if zero is not None:
                    records.append(zero)
                    continue
                frames[ticker] = frame
                continue
            except (ValueError, TypeError, KeyError, OverflowError, IndexError):
                pass
            if market not in ("hk", "us") or individual is None or budget <= 0:
                continue
            budget -= 1
            entry = {"symbol": ticker, "status": "Invalid",
                     "reason": "individual_retry_failed", "strategy_eligible": False}
            records.append(entry)
            try:
                raw = individual(ticker)
                frame = validate(raw, ticker, True)
                if market == "us" and "Repaired?" in frame.columns:
                    # US retry accepts raw histories only, not repaired bars.
                    flags = frame["Repaired?"]
                    if not flags.eq(False).all() or flags.isna().any():
                        raise ValueError("US repaired history refused")
                zero = zero_volume_record(ticker, frame, evidence_lookup if market == "hk" else None)
                if zero is not None:
                    entry.update(zero)
                    continue
                frames[ticker] = frame
                entry.update(status="Verified", reason="individual_retry",
                             strategy_eligible=True)
                continue
            except Exception:
                pass
            if market != "hk" or repair is None or budget <= 0:
                continue
            budget -= 1
            try:
                candidate = validate(repair(ticker), ticker, True)
                flags = candidate.get("Repaired?")
                entry.update(status="Provisional", reason="repair_basis_unverified",
                             repaired_bars=int(flags.eq(True).sum()) if flags is not None else None)
                if reference_budget > 0 and crosscheck is not None:
                    reference_budget -= 1
                    try:
                        entry["reference"] = crosscheck(ticker, candidate)
                        if entry["reference"].get("status") == "rate_limited":
                            reference_budget = 0
                    except Exception:
                        entry["reference"] = {"status": "reference_unavailable"}
                # Deliberately no insertion into frames: price basis remains unverified.
            except Exception:
                entry["reason"] = "repair_failed"
        return pd.concat(frames, axis=1) if frames else pd.DataFrame()
    return download


def verified(report, expected):
    """A legacy or partial result is never eligible for reuse or analysis."""
    if expected is None or not isinstance(report, dict):
        return False
    day = str(expected)
    count = report.get("universe_size")
    return (
        report.get("data_quality_status") == "Verified"
        and report.get("strategy_eligible") is True
        and report.get("status") == "complete"
        and report.get("data_session_date") == day
        and type(count) is int and count > 0
        and report.get("valid_data_count") == count
        and report.get("bar_date_counts") == {day: count}
        and all(isinstance(row, dict) and row.get("bar_date") == day
                for row in report.get("candidates", []) + report.get("watchlist", []))
    )


def finalize_report(report, expected, previous=None):
    result = deepcopy(report)
    result.update(data_quality_status="Verified", strategy_eligible=True,
                  data_session_date=str(expected) if expected is not None else None)
    if verified(result, expected):
        return result
    result.update(data_quality_status="Invalid", strategy_eligible=False,
                  candidates=[], watchlist=[], qualified_count=0,
                  manual_pass_count=0, passed=0)
    if previous is not None and verified(previous, previous.get("data_session_date")):
        result["data_quality_status"] = "Stale"
        result["last_verified_analysis"] = {
            "run_id": previous.get("run_id"),
            "data_session_date": previous["data_session_date"],
            "created_at": previous.get("created_at"),
            "candidates": deepcopy(previous.get("candidates", [])),
            "watchlist": deepcopy(previous.get("watchlist", [])),
            "strategy_eligible": False,
        }
    return result
