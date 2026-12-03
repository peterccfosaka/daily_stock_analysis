from datetime import date
from unittest.mock import Mock
import pandas as pd
import pytest
from src import shortline_references as refs
from src.shortline_data_guard import finalize_report, verified


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(refs, "_cache", {})
    monkeypatch.setattr(refs, "_last_request", None)
    monkeypatch.setattr(refs, "expected_session", lambda market: date(2026,12,2))


def test_reference_sources_never_promote_and_cache(monkeypatch):
    fetch = Mock(return_value=pd.DataFrame({"close":[351.19]}))
    monkeypatch.setattr(refs,"fetch_datacedar_candidate",fetch)
    monkeypatch.setattr(refs,"assess_datacedar_candidate",lambda *a: {"status":"Stale","data_session_date":"2026-12-01"})
    monkeypatch.setattr(refs,"fetch_intraday_reference",lambda *a: {"data_session_date":"2026-12-02","reference_price":351.04,"strategy_eligible":True})
    result = refs.reference_quotes("AAPL","nasdaq")
    assert result["strategy_eligible"] is False
    assert [r["status"] for r in result["references"]] == ["Stale","Provisional"]
    assert all(r["strategy_eligible"] is False for r in result["references"])
    assert refs.reference_quotes("AAPL","nasdaq") == result
    fetch.assert_called_once()
    with pytest.raises(RuntimeError,match="cooldown"):
        refs.reference_quotes("MSFT","nasdaq")


def test_reference_failures_do_not_leak_or_promote(monkeypatch):
    for name in ("fetch_datacedar_candidate","fetch_intraday_reference"):
        monkeypatch.setattr(refs,name,Mock(side_effect=RuntimeError("secret")))
    result = refs.reference_quotes("AAPL","nasdaq")
    assert all(r["status"]=="Invalid" for r in result["references"])
    assert "secret" not in str(result)
    assert not verified(result,date(2026,12,2))


def test_missing_calendar_no_provider_call(monkeypatch):
    monkeypatch.setattr(refs,"expected_session",lambda *a:None)
    fetch=Mock()
    monkeypatch.setattr(refs,"fetch_datacedar_candidate",fetch)
    assert refs.reference_quotes("AAPL","nasdaq")["references"]==[]
    fetch.assert_not_called()


def test_invalid_symbol_no_provider_call(monkeypatch):
    fetch=Mock()
    monkeypatch.setattr(refs,"fetch_datacedar_candidate",fetch)
    with pytest.raises(ValueError):
        refs.reference_quotes("NOT-IN-POOL","nasdaq")
    fetch.assert_not_called()


def test_reference_route_and_analysis_gate(monkeypatch,tmp_path):
    import json
    from types import SimpleNamespace
    from fastapi import HTTPException
    from api.v1.endpoints import screening as ep
    from src import shortline_data_guard as guard
    config=SimpleNamespace(database_path=str(tmp_path/"data.db"))
    monkeypatch.setattr(ep,"_ensure_screening_enabled",lambda config:None)
    queue=Mock()
    monkeypatch.setattr(ep,"get_task_queue",lambda:queue)
    monkeypatch.setattr(guard,"expected_session",lambda *a:date(2026,12,2))
    monkeypatch.setattr(refs,"fetch_datacedar_candidate",Mock(side_effect=RuntimeError()))
    monkeypatch.setattr(refs,"fetch_intraday_reference",lambda *a: {"data_session_date":"2026-12-02","reference_price":351.04})
    result=ep.pilot_references("AAPL","nasdaq",config)
    assert result["strategy_eligible"] is False
    old=finalize_report({"status":"complete","universe_size":1,"valid_data_count":1,
        "bar_date_counts":{"2026-12-01":1},"candidates":[{"symbol":"AAPL","bar_date":"2026-12-01","score":90}],
        "watchlist":[],"market":"us","run_id":"old"},date(2026,12,1))
    stale=finalize_report({"status":"partial_data","market":"us"},date(2026,12,2),old)
    assert stale["last_verified_analysis"]["candidates"][0]["score"]==90
    with ep._pilot_db(config) as db:
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",("old",1,"us","auto",5,json.dumps(old)))
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",("new",2,"us","auto",5,json.dumps(stale)))
    for run_id in ("old","new"):
        with pytest.raises(HTTPException) as exc:
            ep.pilot_analyze(ep.PilotAnalysisRequest(symbol="AAPL",run_id=run_id),config)
        assert exc.value.status_code==409
    queue.submit_tasks_batch.assert_not_called()
