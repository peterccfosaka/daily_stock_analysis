"""Durable internal pilot research jobs; no public dispatch or automatic retry."""
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from src.shortline_ai_report import prepare_context
from src.shortline_data_guard import expected_session
from src.shortline_ai_worker import run_research

from src.shortline_issuer_aliases import ISSUERS
from src.shortline_ai_credentials import valid_key, valid_model
from src.shortline_budget_v21 import reserve_submission_in_transaction
from src.shortline_provider_budget import provider_available_in_transaction


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pilot_ai_research (
        run_id TEXT NOT NULL, symbol TEXT NOT NULL, created REAL NOT NULL,
        status TEXT NOT NULL, payload TEXT,
        PRIMARY KEY(run_id,symbol))""")


def _finish(path, run_id, symbol, status, payload):
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        cursor = db.execute("UPDATE pilot_ai_research SET status=?,payload=? "
                            "WHERE run_id=? AND symbol=? AND status='running'",
                            (status,payload,run_id,symbol))
        if cursor.rowcount != 1:
            raise RuntimeError("research_claim_lost")


def run_saved_research(path: Path, run_id: str, symbol: str, *,
                       gemini_key: str, tavily_key: str, model: str, clock=None):
    """Read the saved run, claim once, use the bounded worker, persist the result.

    Caller must separately enforce provider preflight. Submission budget and
    research claim commit atomically; HTTP attempts reserve separately.
    A crash leaves a running claim; failed or interrupted jobs are not retried.
    """
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("invalid_run_id")
    if not isinstance(symbol,str) or symbol not in ISSUERS:
        raise ValueError("issuer_alias_unavailable")
    if not valid_model(model):
        raise ValueError("invalid_model")
    for key in (gemini_key,tavily_key):
        if not valid_key(key):
            raise ValueError("invalid_credential")
    if not path.is_file() or path.is_symlink():
        raise ValueError("missing_or_unsafe_pilot_db")
    clock = clock or (lambda: datetime.now(timezone.utc))
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("run_not_found")
        report = json.loads(row[0])
        if report.get("run_id") != run_id or report.get("market") not in ("hk","us"):
            raise ValueError("invalid_saved_run")
        now = clock()
        prepare_context(report,symbol,expected_session(report["market"],now),
                        {"status":"no_acceptable_news","evidence":[]})
        _schema(db)
        cursor = db.execute("INSERT OR IGNORE INTO pilot_ai_research VALUES (?,?,?,'running',NULL)",
                            (run_id,symbol,now.timestamp()))
        if cursor.rowcount != 1:
            raise ValueError("research_already_claimed")
        # Serialize distinct research claims across processes sharing this DB.
        # The new claim is excluded; interrupted claims deliberately block
        # further work until an independently verified recovery procedure.
        if db.execute("SELECT 1 FROM pilot_ai_research WHERE status='running' "
                      "AND NOT (run_id=? AND symbol=?) LIMIT 1",
                      (run_id,symbol)).fetchone():
            raise ValueError("pilot_busy")
        # A refused reservation rolls back the new claim, allowing a later
        # explicit submission. No HTTP reservation is consumed by this check.
        if not all(provider_available_in_transaction(db,p,now.timestamp())
                   for p in ("tavily","gemini")):
            raise ValueError("research_provider_budget_blocked")
        if not reserve_submission_in_transaction(db,now.timestamp()):
            raise ValueError("research_submission_budget_blocked")
    try:
        result = run_research(path,report,symbol,ISSUERS[symbol],
                              gemini_key,tavily_key,model,clock=clock)
        result["run_id"] = run_id
        raw = json.dumps(result,ensure_ascii=False,allow_nan=False)
        # Refuse to persist a response echoing the configured credentials.
        if gemini_key in raw or tavily_key in raw:
            raise ValueError("credential_echo_refused")
        _finish(path,run_id,symbol,"complete",raw)
        return result
    except Exception:
        _finish(path,run_id,symbol,"failed",None)
        raise
