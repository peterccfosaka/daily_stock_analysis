import sqlite3
from contextlib import closing

import pytest

from src.shortline_ai_recovery import recover_interrupted

RUN="a"*32
OTHER="b"*32


@pytest.fixture
def recovery_db(tmp_path,monkeypatch):
    path=tmp_path/"shortline_history.sqlite3"
    monkeypatch.setenv("DSA_PILOT_AI_STOP","true")
    (tmp_path/"pilot-ai.stop").touch()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE pilot_ai_research (run_id TEXT,symbol TEXT,created REAL,status TEXT,payload TEXT,PRIMARY KEY(run_id,symbol))")
        db.executemany("INSERT INTO pilot_ai_research VALUES (?,?,?,?,?)",[
            (RUN,"0700.HK",100000,"running",None),
            (OTHER,"0700.HK",99900,"complete","saved report")])
        db.execute("CREATE TABLE usage(created REAL)")
        db.execute("INSERT INTO usage VALUES (100000)")
        db.execute("CREATE TABLE pilot_provider_calls(provider TEXT,created REAL)")
        db.execute("INSERT INTO pilot_provider_calls VALUES ('gemini',100000)")
    return path


def test_dry_run_is_read_only(recovery_db):
    before=recovery_db.read_bytes()
    result=recover_interrupted(recovery_db,RUN,"0700.HK",100000,workers_stopped=True)
    assert result["applied"] is False
    assert recovery_db.read_bytes()==before


def test_apply_preserves_reports_and_budget(recovery_db):
    result=recover_interrupted(recovery_db,RUN,"0700.HK",100000,workers_stopped=True,apply=True)
    assert result["applied"] is True
    assert result["retry_allowed"] is False
    assert (recovery_db.parent/"pilot-ai.stop").is_file()
    with closing(sqlite3.connect(recovery_db)) as db:
        assert db.execute("SELECT status,payload FROM pilot_ai_research WHERE run_id=?",(RUN,)).fetchone()==("failed",None)
        assert db.execute("SELECT status,payload FROM pilot_ai_research WHERE run_id=?",(OTHER,)).fetchone()==("complete","saved report")
        assert db.execute("SELECT created FROM usage").fetchall()==[(100000,)]
        assert db.execute("SELECT provider,created FROM pilot_provider_calls").fetchall()==[("gemini",100000)]
        assert db.execute("SELECT run_id,symbol,claim_created,reason FROM pilot_ai_recovery_audit").fetchall()==[(RUN,"0700.HK",100000,"operator_confirmed_interruption")]
    with pytest.raises(ValueError,match="claim_changed_or_not_recoverable"):
        recover_interrupted(recovery_db,RUN,"0700.HK",100000,workers_stopped=True,apply=True)


@pytest.mark.parametrize("fault",["unconfirmed","env","marker","identity","completed"])
def test_refusal_preserves_db(recovery_db,monkeypatch,fault):
    before=recovery_db.read_bytes()
    run_id,created,confirmed=RUN,100000,True
    if fault=="unconfirmed": confirmed=False
    elif fault=="env": monkeypatch.delenv("DSA_PILOT_AI_STOP")
    elif fault=="marker": (recovery_db.parent/"pilot-ai.stop").unlink()
    elif fault=="identity": created=100001
    elif fault=="completed": run_id,created=OTHER,99900
    with pytest.raises(ValueError):
        recover_interrupted(recovery_db,run_id,"0700.HK",created,workers_stopped=confirmed,apply=True)
    assert recovery_db.read_bytes()==before


def test_audit_conflict_rolls_back_recovery(recovery_db):
    with closing(sqlite3.connect(recovery_db)) as db, db:
        db.execute("CREATE TABLE pilot_ai_recovery_audit (run_id TEXT,symbol TEXT,claim_created REAL,recovered_at REAL,reason TEXT,PRIMARY KEY(run_id,symbol))")
        db.execute("INSERT INTO pilot_ai_recovery_audit VALUES (?,?,?,?,?)",(RUN,"0700.HK",100000,100001,"existing"))
    with pytest.raises(sqlite3.IntegrityError):
        recover_interrupted(recovery_db,RUN,"0700.HK",100000,workers_stopped=True,apply=True)
    with closing(sqlite3.connect(recovery_db)) as db:
        assert db.execute("SELECT status FROM pilot_ai_research WHERE run_id=?",(RUN,)).fetchone()==("running",)
        assert db.execute("SELECT COUNT(*) FROM pilot_ai_recovery_audit").fetchone()==(1,)
