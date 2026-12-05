"""Persistent submission budget for the HK/US research entry, not provider billing."""
import math
import sqlite3

MAX_SUBMISSIONS = 3
WINDOW_SECONDS = 86400
COOLDOWN_SECONDS = 60


def reserve_submission_in_transaction(db: sqlite3.Connection, now: float) -> bool:
    """Caller owns BEGIN IMMEDIATE and commit/rollback; never commits here."""
    if not db.in_transaction:
        raise RuntimeError("submission_transaction_required")
    if type(now) not in (int,float) or not math.isfinite(now) or now < 0:
        raise ValueError("invalid_submission_timestamp")
    db.execute("CREATE TABLE IF NOT EXISTS usage (created REAL)")
    db.execute("DELETE FROM usage WHERE created <= ?", (now - WINDOW_SECONDS,))
    count, last = db.execute("SELECT COUNT(*), MAX(created) FROM usage").fetchone()
    if count >= MAX_SUBMISSIONS or (last is not None and now - last < COOLDOWN_SECONDS):
        return False
    db.execute("INSERT INTO usage VALUES (?)", (now,))
    return True


def reserve_submission(db: sqlite3.Connection, now: float) -> bool:
    """Atomically reserve before dispatch; failed dispatches count conservatively."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        return reserve_submission_in_transaction(db, now)
