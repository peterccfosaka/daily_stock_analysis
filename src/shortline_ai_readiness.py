"""Read-only pilot status and emergency stop. No network or activation."""
import math
import os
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
        return {"available":True,"submission":submission,"providers":providers,
                "active_research_claims":active,"recovery_requires_review":bool(active)}
