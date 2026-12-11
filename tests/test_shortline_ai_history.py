import json
import sqlite3
from contextlib import closing

import pytest

from src.shortline_ai_history import list_saved_research
from src.shortline_ai_report import METRICS

RUN = "a"*32
SYMBOL = "0700.HK"


def fixture_report():
    return {"schema":1,"run_id":RUN,"symbol":SYMBOL,"market":"hk",
        "bar_date":"2026-12-04","strategy":"shrink_pullback_pilot",
        "status":"model_validated","research_only":True,
        "trade_instruction":False,"signal_promotion":False,
        "metrics":{k:400 if k=="raw_close" else 62 if k=="score" else None for k in METRICS},
        "observations":["research_limitations"],
        "news_status":"metadata_available",
        "provider_status":{"tavily":"metadata_available","gemini":"validated"},
        "evidence":[{"id":"N1","title":"Tencent results","url":"https://reuters.com/fixture",
            "domain":"reuters.com","source_class":"publisher_domain",
            "reported_published_at":"2026-12-04T12:00:00+00:00",
            "verification":"provider_reported_metadata_only"}],
        "unexpected_private_field":"not exposed"}


@pytest.fixture
def db_path(tmp_path):
    path=tmp_path/"shortline_history.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE pilot_ai_research(run_id TEXT,symbol TEXT,created REAL,status TEXT,payload TEXT)")
    return path


def insert(path, report=None, status="complete", run_id=RUN, created=100):
    raw=json.dumps(report) if report is not None else None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO pilot_ai_research VALUES (?,?,?,?,?)",(run_id,SYMBOL,created,status,raw))


def test_missing_database_not_created(tmp_path):
    path=tmp_path/"missing.sqlite3"
    assert list_saved_research(path)==[]
    assert not path.exists()


def test_missing_table_not_created(tmp_path):
    path=tmp_path/"old.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE runs(id TEXT)")
    before=path.read_bytes()
    assert list_saved_research(path)==[]
    assert path.read_bytes()==before


def test_project_report_read_only(db_path):
    insert(db_path,fixture_report())
    before=db_path.read_bytes()
    result=list_saved_research(db_path)[0]
    assert result["read_only"] is True
    assert result["status"]=="complete"
    assert result["report"]["metrics"]["raw_close"]==400
    assert result["report"]["evidence"][0]["url"]=="https://reuters.com/fixture"
    assert "unexpected_private_field" not in result["report"]
    assert db_path.read_bytes()==before


@pytest.mark.parametrize("field,value",[("trade_instruction",True),("signal_promotion",True),("symbol","AAPL"),("schema",2),("observations",["buy_now"])])
def test_corrupt_report_rejected(db_path,field,value):
    report=fixture_report()
    report[field]=value
    insert(db_path,report)
    result=list_saved_research(db_path)[0]
    assert result["status"]=="invalid_report"
    assert result["report"] is None


def test_unsafe_citation_rejected(db_path):
    report=fixture_report()
    report["evidence"][0]["url"]="https://reuters.com.evil.example/test"
    insert(db_path,report)
    assert list_saved_research(db_path)[0]["status"]=="invalid_report"


def test_running_and_failed_payload_hidden(db_path):
    insert(db_path,fixture_report(),status="running")
    insert(db_path,fixture_report(),status="failed",run_id="b"*32)
    assert all(x["report"] is None for x in list_saved_research(db_path))


def test_limit_and_order(db_path):
    for i in range(35):
        insert(db_path,status="failed",run_id=f"{i:032x}",created=i)
    rows=list_saved_research(db_path)
    assert len(rows)==30
    assert [r["created_at"] for r in rows]==list(range(34,4,-1))


def test_extended_history_projection(db_path):
    report=fixture_report()
    report["metrics"]["rsi14"]=72
    report["interpretation"]={"injected":"not exposed"}
    report["news_cues"]=[{"evidence_id":"N1","topics":["earnings"],
        "cue":"potential_positive_language","verification":"unverified_lexical_cue",
        "issuer_impact":"not_established","private":"hidden"}]
    report["news_focus"]=["N1"]
    insert(db_path,report)
    before=db_path.read_bytes()
    projected=list_saved_research(db_path)[0]["report"]
    assert projected["interpretation"]["momentum"]["state"]=="high_rsi"
    assert "injected" not in projected["interpretation"]
    assert projected["news_focus"]==["N1"]
    assert projected["news_fact_check"]=="not_independently_verified"
    assert "private" not in projected["news_cues"][0]
    assert db_path.read_bytes()==before

@pytest.mark.parametrize("field,value",[("evidence_id","N2"),("topics",["invented"]),
    ("cue","buy_now"),("issuer_impact","verified"),("verification","verified")])
def test_invalid_extended_cue_refused(db_path,field,value):
    report=fixture_report()
    cue={"evidence_id":"N1","topics":["earnings"],"cue":"potential_positive_language",
         "verification":"unverified_lexical_cue","issuer_impact":"not_established"}
    cue[field]=value
    report["news_cues"]=[cue]
    insert(db_path,report)
    assert list_saved_research(db_path)[0]["status"]=="invalid_report"

def test_unknown_focus_refused(db_path):
    report=fixture_report()
    report["news_focus"]=["N2"]
    insert(db_path,report)
    assert list_saved_research(db_path)[0]["status"]=="invalid_report"

def test_legacy_report_has_no_invented_news_cues(db_path):
    insert(db_path,fixture_report())
    projected=list_saved_research(db_path)[0]["report"]
    assert projected["news_cues"]==[]
    assert projected["news_focus"]==[]
    assert projected["news_fact_check"]=="not_independently_verified"
