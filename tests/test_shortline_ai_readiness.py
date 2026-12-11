import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.shortline_ai_preflight import provider_preflight
from src.shortline_ai_readiness import budget_snapshot, emergency_stop
from src.shortline_provider_budget import reserve_provider_call, record_provider_status
from src.shortline_budget_v21 import reserve_submission
from src import shortline_provider_http as http


def test_readiness_missing_db_does_not_create(tmp_path):
    path=tmp_path/"history.sqlite3"
    assert budget_snapshot(path,100000)=={"available":False}
    assert not path.exists()


def test_budget_snapshot_read_only(tmp_path):
    path=tmp_path/"history.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        assert reserve_submission(db,100000)
        assert reserve_provider_call(db,"tavily",100000)
        record_provider_status(db,"gemini",100000,429)
    before=path.read_bytes()
    status=budget_snapshot(path,100001)
    assert status["submission"]["reserved"]==1
    assert not status["submission"]["available_now"]
    assert status["providers"]["tavily"]["reserved"]==1
    assert not status["providers"]["gemini"]["available_now"]
    assert status["providers"]["gemini"]["blocked_until"]==103600
    assert path.read_bytes()==before


def test_emergency_stop_file_and_symlink(tmp_path,monkeypatch):
    monkeypatch.delenv("DSA_PILOT_AI_STOP",raising=False)
    path=tmp_path/"shortline_history.sqlite3"
    assert not emergency_stop(path)
    marker=tmp_path/"pilot-ai.stop"
    marker.symlink_to(tmp_path/"nonexistent")
    assert emergency_stop(path)
    cfg=SimpleNamespace(database_path=str(tmp_path/"stock_analysis.db"))
    assert provider_preflight(cfg)=="pilot_emergency_stop"


def test_emergency_stop_before_http(tmp_path,monkeypatch):
    monkeypatch.setenv("DSA_PILOT_AI_STOP","true")
    session=Mock()
    monkeypatch.setattr(http.requests,"Session",session)
    path=tmp_path/"history.sqlite3"
    with pytest.raises(http.ProviderError,match="pilot_emergency_stop"):
        http.search_news(path,"fixture","company")
    session.assert_not_called()
    assert not path.exists()


def test_readiness_endpoint_never_dispatches(tmp_path,monkeypatch):
    from api.v1.endpoints import screening
    monkeypatch.delenv("DSA_PILOT_AI_ENABLED",raising=False)
    monkeypatch.delenv("DSA_PILOT_AI_STOP",raising=False)
    queue=Mock()
    monkeypatch.setattr(screening,"get_task_queue",queue)
    cfg=SimpleNamespace(database_path=str(tmp_path/"stock_analysis.db"),screening_enabled=True)
    response=screening.pilot_ai_readiness(cfg)
    assert response["enabled"] is False
    assert response["reason"]=="pilot_ai_disabled"
    assert response["billing_verified"] is False
    assert response["budgets"]=={"available":False}
    queue.assert_not_called()
    assert not (tmp_path/"shortline_history.sqlite3").exists()


def test_running_claim_blocks_readiness_even_after_long_interruption(tmp_path):
    path=tmp_path/"history.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE pilot_ai_research (run_id TEXT,symbol TEXT,created REAL,status TEXT,payload TEXT)")
        db.execute("INSERT INTO pilot_ai_research VALUES (?,?,?,'running',NULL)",("a"*32,"0700.HK",100000))
    before=path.read_bytes()
    for now in (100001,200000,1000000):
        snapshot=budget_snapshot(path,now)
        assert snapshot["available"] is True
        assert snapshot["active_research_claims"]==1
        assert snapshot["recovery_requires_review"] is True
        assert snapshot["submission"]["available_now"] is False
        assert path.read_bytes()==before
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE pilot_ai_research SET status='failed'")
    snapshot=budget_snapshot(path,1000000)
    assert snapshot["active_research_claims"]==0
    assert snapshot["recovery_requires_review"] is False
    assert snapshot["submission"]["available_now"] is True


def test_recovery_projection_validates_identity_and_keeps_db_read_only(tmp_path):
    path=tmp_path/"history.sqlite3"
    good="a"*32
    other="b"*32
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE pilot_ai_research (run_id TEXT,symbol TEXT,created REAL,status TEXT,payload TEXT)")
        db.executemany("INSERT INTO pilot_ai_research VALUES (?,?,?,?,?)",[
            (good,"0700.HK",100000,"failed",None),
            (other,"AAPL",100010,"running",None),
            ("malformed","NVDA",100020,"running",None)])
        db.execute("CREATE TABLE pilot_ai_recovery_audit (run_id TEXT,symbol TEXT,claim_created REAL,recovered_at REAL,reason TEXT)")
        db.executemany("INSERT INTO pilot_ai_recovery_audit VALUES (?,?,?,?,?)",[
            (good,"0700.HK",100000,100100,"operator_confirmed_interruption"),
            (good,"0700.HK",99999,100101,"operator_confirmed_interruption"),
            (other,"AAPL",100010,100102,"operator_confirmed_interruption"),
            (good,"0700.HK",100000,100103,"unapproved_reason")])
    before=path.read_bytes()
    status=budget_snapshot(path,100200)
    assert status["active_research_claims"]==2
    assert status["submission"]["available_now"] is False
    assert status["running_claims"]==[{"run_id":other,"symbol":"AAPL","created_at":100010}]
    assert status["recent_recoveries"]==[{"run_id":good,"symbol":"0700.HK","created_at":100000,
        "recovered_at":100100,"reason":"operator_confirmed_interruption"}]
    assert path.read_bytes()==before
