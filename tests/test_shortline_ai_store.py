import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
from src import shortline_ai_store as s
from src import shortline_ai_worker as w

RUN = "a"*32
DAY = "2026-12-04"
NOW = datetime(2026,12,5,12,tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path,monkeypatch):
    path=tmp_path/"shortline_history.sqlite3"
    report={"run_id":RUN,"market":"hk","status":"complete","data_quality_status":"Verified",
            "strategy_eligible":True,"data_session_date":DAY,"universe_size":60,
            "valid_data_count":60,"bar_date_counts":{DAY:60},"watchlist":[],
            "candidates":[{"symbol":"0700.HK","bar_date":DAY,"signal":"qualified",
                "strategy":"shrink_pullback_pilot","raw_close":400,"score":62,
                "adjusted_ma5":401,"adjusted_ma10":399,"adjusted_ma20":398}]}
    raw=json.dumps(report)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY,payload TEXT)")
        db.execute("INSERT INTO runs VALUES (?,?)",(RUN,raw))
    monkeypatch.setattr(s,"expected_session",lambda *_:DAY)
    monkeypatch.setattr(w,"expected_session",lambda *_:DAY)
    search=Mock(return_value={"results":[{"title":"Tencent results","url":"https://reuters.com/fixture",
                  "published_date":"2026-12-04T12:00:00Z"}]})
    generate=Mock(return_value={"candidates":[{"finishReason":"STOP","content":{
        "parts":[{"text":'{"observations":["ma_bullish_order"]}'}]}}]})
    monkeypatch.setattr(w,"search_news",search)
    monkeypatch.setattr(w,"generate_report",generate)
    def run(symbol="0700.HK"):
        return s.run_saved_research(path,RUN,symbol,gemini_key="fixture-g-secret",
            tavily_key="fixture-t-secret",model="gemini-fixture",clock=lambda:NOW)
    def saved():
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT payload FROM runs WHERE id=?",(RUN,)).fetchone()[0]==raw
            return db.execute("SELECT status,payload FROM pilot_ai_research").fetchall()
    return path,run,saved,search,generate


def test_save_actual_worker_result(store):
    path,run,saved,search,generate=store
    result=run()
    rows=saved()
    assert rows[0][0]=="complete"
    assert json.loads(rows[0][1])==result
    assert result["status"]=="model_validated"
    assert result["signal_promotion"] is False
    assert "fixture-g-secret" not in rows[0][1]
    assert "fixture-t-secret" not in rows[0][1]
    search.assert_called_once()
    generate.assert_called_once()


def test_duplicate_refused_after_reopen(store):
    path,run,saved,search,generate=store
    run()
    with pytest.raises(ValueError,match="research_already_claimed"):
        run()
    assert len(saved())==1
    search.assert_called_once()
    generate.assert_called_once()


def test_concurrent_duplicate(store):
    path,run,saved,search,generate=store
    def attempt(_):
        try:
            run()
            return True
        except ValueError as e:
            assert str(e)=="research_already_claimed"
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(attempt,range(4)))==1
    search.assert_called_once()
    generate.assert_called_once()


def test_stale_refused_before_provider(store,monkeypatch):
    path,run,saved,search,generate=store
    monkeypatch.setattr(s,"expected_session",lambda *_:"2026-12-07")
    with pytest.raises(ValueError):
        run()
    search.assert_not_called()
    generate.assert_not_called()


def test_unknown_alias_refused(store):
    path,run,saved,search,generate=store
    with pytest.raises(ValueError,match="issuer_alias_unavailable"):
        run("UNKNOWN.HK")
    search.assert_not_called()
    generate.assert_not_called()


def test_failure_claim_not_retried(store):
    path,run,saved,search,generate=store
    search.side_effect=RuntimeError("fixture error")
    with pytest.raises(RuntimeError):
        run()
    assert saved()==[("failed",None)]
    with pytest.raises(ValueError,match="research_already_claimed"):
        run()
    search.assert_called_once()
    generate.assert_not_called()


def test_credential_echo_not_persisted(store,monkeypatch):
    path,run,saved,search,generate=store
    monkeypatch.setattr(s,"run_research",lambda *a,**k:{"value":"fixture-g-secret"})
    with pytest.raises(ValueError,match="credential_echo_refused"):
        run()
    assert saved()==[("failed",None)]


def test_saved_worker_report_through_real_history_route(store,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from api.v1.endpoints import screening as endpoint

    path,run,saved,search,generate=store
    original=run()
    before=path.read_bytes()
    # Mount the actual router, isolate only configuration and provider calls.
    app=FastAPI()
    app.include_router(endpoint.router,prefix="/api/v1/screening")
    config=SimpleNamespace(database_path=str(path.parent/"stock_analysis.db"),
                           screening_enabled=True)
    app.dependency_overrides[endpoint.get_config_dep]=lambda:config
    with TestClient(app) as client:
        response=client.get("/api/v1/screening/pilot/ai-history")
        assert response.status_code==200,response.text
        records=response.json()
        assert len(records)==1
        item=records[0]
        assert item["read_only"] is True
        assert item["run_id"]==RUN
        assert item["report"]["metrics"]==original["metrics"]
        assert item["report"]["evidence"]==original["evidence"]
        assert item["report"]["signal_promotion"] is False
        assert item["report"]["trade_instruction"] is False
        assert "fixture-g-secret" not in response.text
        assert "fixture-t-secret" not in response.text
        assert client.get("/api/v1/screening/pilot/ai-history").json()==records
    assert path.read_bytes()==before
    search.assert_called_once()
    generate.assert_called_once()


@pytest.mark.parametrize("search_status,expected_calls",[(200,2),(429,1)])
def test_saved_worker_uses_real_http_guard_and_ledger(store,monkeypatch,search_status,expected_calls):
    from unittest.mock import MagicMock
    from src import shortline_provider_http as h

    path,run,saved,search,generate=store
    monkeypatch.setattr(w,"search_news",h.search_news)
    monkeypatch.setattr(w,"generate_report",h.generate_report)
    monkeypatch.setattr(h.time,"time",lambda:NOW.timestamp())
    session=MagicMock()
    active=session.__enter__.return_value
    def post(url,**kwargs):
        assert kwargs["allow_redirects"] is False
        response=MagicMock()
        if url=="https://api.tavily.com/search":
            response.status_code=search_status
            data={"results":[{"title":"Tencent results","url":"https://reuters.com/fixture",
                              "published_date":"2026-12-04T12:00:00Z"}]}
        else:
            assert url=="https://generativelanguage.googleapis.com/v1beta/models/gemini-fixture:generateContent"
            response.status_code=200
            data={"candidates":[{"finishReason":"STOP","content":{"parts":[
                {"text":'{"observations":["ma_bullish_order"]}'}]}}]}
        response.iter_content.return_value=[json.dumps(data).encode()]
        context=MagicMock()
        context.__enter__.return_value=response
        return context
    active.post.side_effect=post
    monkeypatch.setattr(h.requests,"Session",lambda:session)
    result=run()
    assert active.post.call_count==expected_calls
    assert result["status"]==("model_validated" if search_status==200 else "deterministic_fallback")
    with closing(sqlite3.connect(path)) as db:
        rows=db.execute("SELECT provider,COUNT(*) FROM pilot_provider_calls GROUP BY provider").fetchall()
        assert dict(rows)==({"tavily":1,"gemini":1} if search_status==200 else {"tavily":1})
        if search_status==429:
            assert db.execute("SELECT until FROM pilot_provider_blocks WHERE provider='tavily'").fetchone()[0]==NOW.timestamp()+3600
    assert saved()[0][0]=="complete"
    with pytest.raises(ValueError,match="research_already_claimed"):
        run()
    assert active.post.call_count==expected_calls


def test_duplicate_does_not_consume_submission_or_provider_slot(store):
    path,run,saved,search,generate=store
    run()
    with pytest.raises(ValueError,match="research_already_claimed"):
        run()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==1
        # Provider functions are mocked in this fixture; precheck itself is free.
        assert db.execute("SELECT COUNT(*) FROM pilot_provider_calls").fetchone()[0]==0


@pytest.mark.parametrize("provider",["gemini","tavily"])
def test_blocked_provider_rolls_back_claim_and_submission(store,provider):
    from src.shortline_provider_budget import record_provider_status
    path,run,saved,search,generate=store
    with closing(sqlite3.connect(path)) as db:
        record_provider_status(db,provider,NOW.timestamp(),429)
    with pytest.raises(ValueError,match="research_provider_budget_blocked"):
        run()
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='pilot_ai_research'").fetchone()
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='usage'").fetchone()
        assert db.execute("SELECT COUNT(*) FROM pilot_provider_calls").fetchone()[0]==0
    search.assert_not_called()
    generate.assert_not_called()


def test_distinct_run_submission_cooldown_and_rolling_limit(store):
    from datetime import timedelta
    path,run,saved,search,generate=store
    with closing(sqlite3.connect(path)) as db, db:
        original=json.loads(db.execute("SELECT payload FROM runs WHERE id=?",(RUN,)).fetchone()[0])
        for i in range(1,5):
            rid=f"{i:032x}"
            db.execute("INSERT INTO runs VALUES (?,?)",(rid,json.dumps(dict(original,run_id=rid))))
    def submit(i,seconds):
        return s.run_saved_research(path,f"{i:032x}","0700.HK",
            gemini_key="fixture-g-secret",tavily_key="fixture-t-secret",
            model="gemini-fixture",clock=lambda:NOW+timedelta(seconds=seconds))
    run()
    with pytest.raises(ValueError,match="research_submission_budget_blocked"):
        submit(1,59)
    submit(1,60)
    submit(2,120)
    with pytest.raises(ValueError,match="research_submission_budget_blocked"):
        submit(3,180)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==3
        assert db.execute("SELECT COUNT(*) FROM pilot_ai_research").fetchone()[0]==3
    assert search.call_count==3
    assert generate.call_count==3
    submit(3,86400)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==3
        assert db.execute("SELECT COUNT(*) FROM pilot_ai_research").fetchone()[0]==4


@pytest.mark.parametrize("enabled",[False,True])
def test_public_dispatch_uses_only_guarded_worker(store,monkeypatch,enabled):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.v1.endpoints import screening as endpoint
    from src import shortline_ai_preflight as preflight
    from src import shortline_data_guard as guard

    path,run,saved,search,generate=store
    config=SimpleNamespace(database_path=str(path.parent/"stock_analysis.db"),
        screening_enabled=True,gemini_api_keys=["fixture-g-secret"],
        tavily_api_keys=["fixture-t-secret"],litellm_model="gemini/gemini-fixture")
    queue=Mock()
    queue.submit_background_task.return_value=SimpleNamespace(task_id="fixture-task")
    monkeypatch.setattr(endpoint,"get_task_queue",lambda:queue)
    monkeypatch.setattr(endpoint,"_pilot_analysis",None)
    monkeypatch.setattr(guard,"expected_session",lambda *_:DAY)
    # Explicitly simulate future acceptance only inside this test.
    gate=Mock(return_value=None if enabled else "pilot_ai_disabled")
    monkeypatch.setattr(preflight,"provider_preflight",gate)
    real_run=s.run_saved_research
    worker=Mock(side_effect=lambda *a,**kw:real_run(*a,**kw,clock=lambda:NOW))
    monkeypatch.setattr(s,"run_saved_research",worker)
    app=FastAPI()
    app.include_router(endpoint.router,prefix="/api/v1/screening")
    app.dependency_overrides[endpoint.get_config_dep]=lambda:config
    current=SimpleNamespace(**vars(config))
    monkeypatch.setattr(endpoint,"get_config_dep",lambda:current)
    with TestClient(app) as client:
        response=client.post("/api/v1/screening/pilot/analyze",
                             json={"run_id":RUN,"symbol":"0700.HK"})
        assert response.status_code==(202 if enabled else 503),response.text
    queue.submit_tasks_batch.assert_not_called()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==0
    worker.assert_not_called()
    if not enabled:
        queue.submit_background_task.assert_not_called()
        search.assert_not_called()
        generate.assert_not_called()
        return
    queue.submit_background_task.assert_called_once()
    task=queue.submit_background_task.call_args.args[0]
    assert queue.submit_background_task.call_args.kwargs["report_type"]=="shortline_ai_research"
    gate.return_value="pilot_ai_disabled"
    with pytest.raises(RuntimeError,match="pilot_research_failed"):
        task()
    worker.assert_not_called()
    gate.return_value=None
    current.gemini_api_keys=["rotated-fixture-key"]
    with pytest.raises(RuntimeError,match="pilot_research_failed"):
        task()
    worker.assert_not_called()
    current.gemini_api_keys=config.gemini_api_keys
    current.database_path=str(path.parent/"other"/"stock_analysis.db")
    with pytest.raises(RuntimeError,match="pilot_research_failed"):
        task()
    worker.assert_not_called()
    current.database_path=config.database_path
    assert task()=={"run_id":RUN,"symbol":"0700.HK","status":"model_validated"}
    worker.assert_called_once()
    search.assert_called_once()
    generate.assert_called_once()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==1
    assert saved()[0][0]=="complete"


@pytest.mark.parametrize("state,outcome,error,expected",[
    ("pending",None,None,("pending",None,None)),
    ("processing",None,None,("processing",None,None)),
    ("completed","model_validated",None,("completed","model_validated",None)),
    ("completed","deterministic_fallback",None,("completed","deterministic_fallback",None)),
    ("completed","unexpected",None,("failed",None,"pilot_research_failed")),
    ("failed",None,"research_provider_budget_blocked",("failed",None,"research_provider_budget_blocked")),
    ("failed",None,"fixture secret",("failed",None,"pilot_research_failed")),
    ("cancel_requested",None,None,("cancel_requested",None,None)),
    ("cancelled",None,None,("cancelled",None,None)),
])
def test_ai_task_status_projection(monkeypatch,state,outcome,error,expected):
    from types import SimpleNamespace
    from api.v1.endpoints import screening as endpoint
    task=SimpleNamespace(report_type="shortline_ai_research",
        status=SimpleNamespace(value=state),result={"status":outcome,"private":"fixture secret"},
        error=error)
    queue=Mock()
    queue.get_task.return_value=task
    monkeypatch.setattr(endpoint,"get_task_queue",lambda:queue)
    result=endpoint.pilot_ai_task_status("fixture-task",SimpleNamespace(screening_enabled=True))
    assert (result["status"],result["outcome"],result["error"])==expected
    assert result["read_only"] is True
    assert "fixture secret" not in str(result)
    queue.submit_tasks_batch.assert_not_called()
    queue.submit_background_task.assert_not_called()


@pytest.mark.parametrize("task",[None,"shortline_pilot","detailed"])
def test_ai_task_status_refuses_other_tasks(monkeypatch,task):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from api.v1.endpoints import screening as endpoint
    queue=Mock()
    queue.get_task.return_value=None if task is None else SimpleNamespace(report_type=task)
    monkeypatch.setattr(endpoint,"get_task_queue",lambda:queue)
    with pytest.raises(HTTPException) as exc:
        endpoint.pilot_ai_task_status("fixture-task",SimpleNamespace(screening_enabled=True))
    assert exc.value.status_code==404


def test_distinct_active_claim_blocks_other_run_without_reservation(store,monkeypatch):
    from datetime import timedelta
    from threading import Event
    path,run,saved,search,generate=store
    other="b"*32
    entered=Event()
    release=Event()
    with closing(sqlite3.connect(path)) as db, db:
        original=json.loads(db.execute("SELECT payload FROM runs WHERE id=?",(RUN,)).fetchone()[0])
        db.execute("INSERT INTO runs VALUES (?,?)",(other,json.dumps(dict(original,run_id=other))))
    real=s.run_research
    def delayed(*args,**kwargs):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("fixture_timeout")
        return real(*args,**kwargs)
    monkeypatch.setattr(s,"run_research",delayed)
    def submit_other():
        return s.run_saved_research(path,other,"0700.HK",
            gemini_key="fixture-g-secret",tavily_key="fixture-t-secret",
            model="gemini-fixture",clock=lambda:NOW+timedelta(seconds=120))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(run)
        try:
            assert entered.wait(10)
            second=pool.submit(submit_other)
            with pytest.raises(ValueError,match="pilot_busy"):
                second.result(timeout=10)
            with closing(sqlite3.connect(path)) as db:
                assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]==1
                assert db.execute("SELECT run_id,status FROM pilot_ai_research").fetchall()==[(RUN,"running")]
            search.assert_not_called()
            generate.assert_not_called()
        finally:
            release.set()
        assert first.result(timeout=10)["status"]=="model_validated"
    assert submit_other()["status"]=="model_validated"
    search.assert_called()
    assert search.call_count==2
    assert generate.call_count==2
