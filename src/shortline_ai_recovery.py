"""Offline, operator-attested recovery of one interrupted pilot research claim.

Never call from a server route. The operator must independently stop ALL
workers sharing the database, verify termination and retain a backup.
A stop marker alone does not prove that in-flight HTTP has ended.
"""
import argparse
import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path


def recover_interrupted(path: Path, run_id: str, symbol: str, created: float,
                        *, workers_stopped: bool = False, apply: bool = False):
    if path.name != "shortline_history.sqlite3" or path.is_symlink() or not path.is_file():
        raise ValueError("existing_history_db_required")
    if (not isinstance(run_id,str) or not re.fullmatch(r"[0-9a-f]{32}",run_id)
            or not isinstance(symbol,str) or not re.fullmatch(r"(?:[0-9]{4}\.HK|[A-Z]{1,5}(?:-[A-Z])?)",symbol)
            or type(created) not in (int,float) or not math.isfinite(created) or created < 0):
        raise ValueError("invalid_claim_identity")
    marker=path.parent/"pilot-ai.stop"
    if (workers_stopped is not True or os.getenv("DSA_PILOT_AI_STOP","").strip().lower()!="true"
            or marker.is_symlink() or not marker.is_file()):
        raise ValueError("offline_stop_confirmation_required")
    uri=path.absolute().as_uri()+("?mode=rw" if apply else "?mode=ro")
    with closing(sqlite3.connect(uri,uri=True,timeout=10)) as db, db:
        if not apply:
            db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        row=db.execute("SELECT created,status,payload FROM pilot_ai_research WHERE run_id=? AND symbol=?",
                       (run_id,symbol)).fetchone()
        if not row or row[0]!=created or row[1]!="running" or row[2] is not None:
            raise ValueError("claim_changed_or_not_recoverable")
        if apply:
            db.execute("""CREATE TABLE IF NOT EXISTS pilot_ai_recovery_audit (
                run_id TEXT NOT NULL, symbol TEXT NOT NULL, claim_created REAL NOT NULL,
                recovered_at REAL NOT NULL, reason TEXT NOT NULL,
                PRIMARY KEY(run_id,symbol))""")
            db.execute("INSERT INTO pilot_ai_recovery_audit VALUES (?,?,?,?,?)",
                       (run_id,symbol,created,time.time(),"operator_confirmed_interruption"))
            cursor=db.execute("UPDATE pilot_ai_research SET status='failed' "
                              "WHERE run_id=? AND symbol=? AND created=? AND status='running' AND payload IS NULL",
                              (run_id,symbol,created))
            if cursor.rowcount!=1:
                raise RuntimeError("claim_changed_or_not_recoverable")
    return {"run_id":run_id,"symbol":symbol,"applied":bool(apply),
            "retry_allowed":False,"emergency_stop_retained":True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database",type=Path,required=True)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--symbol",required=True)
    parser.add_argument("--created",type=float,required=True)
    parser.add_argument("--confirm-all-workers-stopped",action="store_true")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    try:
        result=recover_interrupted(args.database,args.run_id,args.symbol,args.created,
                                   workers_stopped=args.confirm_all_workers_stopped,apply=args.apply)
    except (ValueError,RuntimeError,sqlite3.Error,OSError):
        print("OFFLINE_RECOVERY_REFUSED")
        return 1
    print(json.dumps(result))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
