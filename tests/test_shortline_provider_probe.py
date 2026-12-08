import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def probe(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location("pilot_provider_smoke",Path(__file__).resolve().parents[1]/"scripts"/"pilot-provider-smoke.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path=tmp_path/"shortline_history.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE runs(id TEXT)")
    monkeypatch.delenv("DSA_PILOT_AI_STOP",raising=False)
    news=Mock(return_value={"results":[]})
    report=Mock(return_value={"candidates":[{"finishReason":"STOP","content":{
        "parts":[{"text":'{"observations":["research_limitations"]}'}]}}]})
    monkeypatch.setattr(module,"search_news",news)
    monkeypatch.setattr(module,"generate_report",report)
    return module,path,news,report


def test_probe_requires_confirmation(probe):
    module,path,news,report=probe
    before=path.read_bytes()
    with pytest.raises(ValueError,match="free_tier_confirmation_required"):
        module.probe(path,"fixture-g","fixture-t","gemini-fixture")
    assert path.read_bytes()==before
    news.assert_not_called()
    report.assert_not_called()


def test_probe_once_and_no_activation(probe):
    module,path,news,report=probe
    result=module.probe(path,"fixture-g","fixture-t","gemini-fixture",confirmed=True)
    assert result["tavily"]==result["gemini"]=="response_valid"
    assert result["billing_verified"] is False
    assert result["runtime_approved"] is False
    assert result["deep_analysis_verified"] is False
    with pytest.raises(ValueError,match="probe_already_attempted"):
        module.probe(path,"fixture-g","fixture-t","gemini-fixture",confirmed=True)
    news.assert_called_once()
    report.assert_called_once()


def test_probe_emergency_stop(probe):
    module,path,news,report=probe
    (path.parent/"pilot-ai.stop").touch()
    with pytest.raises(ValueError,match="pilot_emergency_stop"):
        module.probe(path,"fixture-g","fixture-t","gemini-fixture",confirmed=True)
    news.assert_not_called()
    report.assert_not_called()
