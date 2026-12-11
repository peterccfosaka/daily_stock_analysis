"""Read-only pilot status and emergency stop. No network or activation."""
import math
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from src.shortline_budget_v21 import MAX_SUBMISSIONS, WINDOW_SECONDS, COOLDOWN_SECONDS
from src.shortline_provider_budget import LIMITS, WINDOW


def emergency_stop(path):
    """A process flag or any marker entry (including broken symlink) stops new I/O."""
    if os.getenv("DSA_PILOT_AI_STOP", "").strip().lower() not in ("", "false", "0"):
        return True
    if path is None:
        return False
    try:
        (Path(path).parent / "pilot-ai.stop").lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _valid_stamp(value):
    return type(value) in (int,float) and math.isfinite(value) and 0<=value<=253402300799


def _valid_identity(run_id,symbol,created):
    return (isinstance(run_id,str) and re.fullmatch(r"[0-9a-f]{32}",run_id)
            and isinstance(symbol,str) and re.fullmatch(r"(?:[0-9]{4}\.HK|[A-Z]{1,5}(?:-[A-Z])?)",symbol)
            and _valid_stamp(created))


def budget_snapshot(path, now=None):
    """No creation or migration; counts are advisory, not vendor billing."""
    now = time.time() if now is None else now
    if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
        raise ValueError("invalid clock")
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        return {"available": False}
    with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

        def entry(maximum, cooldown, count, last, blocked_until=None):
            ready = (count < maximum and (last is None or now-last >= cooldown)
                     and (blocked_until is None or now >= blocked_until))
            return {"limit": maximum, "reserved": count, "available_now": ready,
                    "cooldown_seconds": cooldown,
                    "blocked_until": blocked_until if blocked_until is not None and blocked_until > now else None}

        count,last = db.execute("SELECT COUNT(*),MAX(created) FROM usage WHERE created>?",
                                (now-WINDOW_SECONDS,)).fetchone() if "usage" in tables else (0,None)
        submission = entry(MAX_SUBMISSIONS,COOLDOWN_SECONDS,count,last)
        # A durable running claim may belong to a live or interrupted worker.
        # Age alone cannot establish termination. Never release it here.
        active = db.execute("SELECT COUNT(*) FROM pilot_ai_research WHERE status='running'").fetchone()[0] if "pilot_ai_research" in tables else 0
        if active:
            submission["available_now"] = False
        providers = {}
        for name,(maximum,cooldown) in LIMITS.items():
            count,last = db.execute("SELECT COUNT(*),MAX(created) FROM pilot_provider_calls WHERE provider=? AND created>?",
                                    (name,now-WINDOW)).fetchone() if "pilot_provider_calls" in tables else (0,None)
            block = db.execute("SELECT until FROM pilot_provider_blocks WHERE provider=?",(name,)).fetchone() if "pilot_provider_blocks" in tables else None
            providers[name] = entry(maximum,cooldown,count,last,block[0] if block else None)
        # Bound the projection and expose only validated, non-secret fields.
        claims = []
        if "pilot_ai_research" in tables:
            for rid,symbol,created in db.execute(
                    "SELECT run_id,symbol,created FROM pilot_ai_research WHERE status='running' ORDER BY created DESC LIMIT 10"):
                if _valid_identity(rid,symbol,created):
                    claims.append({"run_id":rid,"symbol":symbol,"created_at":created})
        recovered = []
        if "pilot_ai_recovery_audit" in tables and "pilot_ai_research" in tables:
            for rid,symbol,created,stamp,reason in db.execute(
                    "SELECT a.run_id,a.symbol,a.claim_created,a.recovered_at,a.reason "
                    "FROM pilot_ai_recovery_audit a JOIN pilot_ai_research r "
                    "ON a.run_id=r.run_id AND a.symbol=r.symbol AND a.claim_created=r.created "
                    "WHERE r.status='failed' AND r.payload IS NULL "
                    "ORDER BY a.recovered_at DESC LIMIT 10"):
                if (_valid_identity(rid,symbol,created) and _valid_stamp(stamp)
                        and stamp>=created and reason=="operator_confirmed_interruption"):
                    recovered.append({"run_id":rid,"symbol":symbol,"created_at":created,
                                      "recovered_at":stamp,"reason":reason})
        return {"available":True,"submission":submission,"providers":providers,
                "active_research_claims":active,"recovery_requires_review":bool(active),
                "running_claims":claims,"recent_recoveries":recovered}
