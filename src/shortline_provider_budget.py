"""Pilot-only persistent reservation ledger for physical provider requests.

Call reserve before EACH actual HTTP attempt, including retries. This is a
local request ceiling, not a provider credit/token/billing guarantee.
No HTTP, credentials, prompts, or response bodies are stored here.
"""
import math
import sqlite3

WINDOW = 86400
# Conservative provisional engineering limits; not vendor free-tier claims.
LIMITS = {"gemini": (3, 60), "tavily": (6, 10)}
BLOCK_SECONDS = {401: 86400, 403: 86400, 429: 3600}


def _check(provider, now):
    if provider not in LIMITS or type(now) not in (int, float) or not math.isfinite(now) or now < 0:
        raise ValueError("invalid provider or timestamp")


def _schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS pilot_provider_calls (provider TEXT NOT NULL, created REAL NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS pilot_provider_calls_idx ON pilot_provider_calls(provider, created)")
    db.execute("CREATE TABLE IF NOT EXISTS pilot_provider_blocks (provider TEXT PRIMARY KEY, until REAL NOT NULL)")


def provider_available_in_transaction(db: sqlite3.Connection, provider: str, now: float) -> bool:
    """Check current availability without consuming a call; caller owns transaction.

    This is advisory only. The HTTP layer MUST still reserve immediately before I/O.
    """
    _check(provider, now)
    if not db.in_transaction:
        raise RuntimeError("provider_transaction_required")
    maximum, cooldown = LIMITS[provider]
    _schema(db)
    blocked = db.execute("SELECT until FROM pilot_provider_blocks WHERE provider=?", (provider,)).fetchone()
    if blocked and now < blocked[0]:
        return False
    count, last = db.execute("SELECT COUNT(*), MAX(created) FROM pilot_provider_calls WHERE provider=? AND created>?", (provider, now-WINDOW)).fetchone()
    return count < maximum and (last is None or now-last >= cooldown)


def reserve_provider_call(db: sqlite3.Connection, provider: str, now: float) -> bool:
    """Reserve atomically and durably before I/O; failed attempts still count."""
    _check(provider, now)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not provider_available_in_transaction(db, provider, now):
            return False
        db.execute("DELETE FROM pilot_provider_calls WHERE provider=? AND created<=?", (provider, now-WINDOW))
        db.execute("INSERT INTO pilot_provider_calls VALUES (?,?)", (provider, now))
    return True


def record_provider_status(db: sqlite3.Connection, provider: str, now: float, status: int) -> None:
    """Persist conservative cooldown on authentication or rate-limit failure."""
    _check(provider, now)
    if status not in BLOCK_SECONDS:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        _schema(db)
        db.execute("INSERT INTO pilot_provider_blocks VALUES (?,?) ON CONFLICT(provider) DO UPDATE SET until=MAX(until,excluded.until)",
                   (provider, now+BLOCK_SECONDS[status]))
