import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from src.shortline_provider_budget import reserve_provider_call, record_provider_status
from src.shortline_ai_preflight import provider_preflight


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "provider.sqlite3"
    def reserve(provider, now):
        with closing(sqlite3.connect(path, timeout=10)) as db:
            return reserve_provider_call(db, provider, now)
    def record(provider, now, status):
        with closing(sqlite3.connect(path, timeout=10)) as db:
            record_provider_status(db, provider, now, status)
    return reserve, record


def test_provider_limits_independent(ledger):
    reserve, _ = ledger
    for t in (100000, 100060, 100120):
        assert reserve("gemini", t)
    assert not reserve("gemini", 100180)
    for t in range(100000, 100060, 10):
        assert reserve("tavily", t)
    assert not reserve("tavily", 100060)
    assert reserve("gemini", 186400)
    assert reserve("tavily", 186400)


@pytest.mark.parametrize("provider,interval", [("gemini",60),("tavily",10)])
def test_cooldown_and_clock_rollback(ledger,provider,interval):
    reserve, _ = ledger
    assert reserve(provider,100000)
    assert not reserve(provider,99999)
    assert not reserve(provider,100000+interval-1)
    assert reserve(provider,100000+interval)


@pytest.mark.parametrize("status,duration",[(401,86400),(403,86400),(429,3600)])
def test_persistent_block(ledger,status,duration):
    reserve, record = ledger
    assert reserve("gemini",100000)
    record("gemini",100001,status)
    assert not reserve("gemini",100001+duration-1)
    assert reserve("gemini",100001+duration)
    assert reserve("tavily",100002)


def test_longer_block_not_shortened(ledger):
    reserve, record = ledger
    record("gemini",100000,401)
    record("gemini",100001,429)
    assert not reserve("gemini",103602)
    assert reserve("gemini",186400)


def test_concurrent_reservations(ledger):
    reserve, _ = ledger
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(lambda _: reserve("gemini",100000),range(8))) == 1


@pytest.mark.parametrize("provider,now",[("openai",100000),("gemini",float("nan")),("gemini",float("inf")),("gemini",-1),("gemini",True)])
def test_invalid_reservation(ledger,provider,now):
    reserve, _ = ledger
    with pytest.raises(ValueError):
        reserve(provider,now)


def test_preflight_disabled(monkeypatch):
    monkeypatch.delenv("DSA_PILOT_AI_ENABLED",raising=False)
    assert provider_preflight(SimpleNamespace()) == "pilot_ai_disabled"


def test_preflight_missing_keys(monkeypatch):
    monkeypatch.setenv("DSA_PILOT_AI_ENABLED","true")
    assert provider_preflight(SimpleNamespace()) == "pilot_gemini_missing"
    assert provider_preflight(SimpleNamespace(gemini_api_keys=["fixture"])) == "pilot_tavily_missing"


def test_preflight_remains_blocked(monkeypatch):
    monkeypatch.setenv("DSA_PILOT_AI_ENABLED","true")
    model = "gemini/gemini-fixture"
    cfg = SimpleNamespace(gemini_api_keys=["fixture"],tavily_api_keys=["fixture"],
        llm_transport_mode="litellm",litellm_model=model,llm_models_source="legacy_env",
        llm_model_list=[{"model_name":model,"litellm_params":{"model":model}}])
    assert provider_preflight(cfg) == "pilot_runtime_guard_pending"
    cfg.openai_api_keys=["fixture"]
    assert provider_preflight(cfg) == "pilot_provider_config"


@pytest.mark.parametrize("keys",["fixture",["fixture","other"],[" bad"],["x\nx"],["密鑰"],[""]])
def test_preflight_rejects_ambiguous_or_unsafe_credentials(monkeypatch,keys):
    monkeypatch.setenv("DSA_PILOT_AI_ENABLED","true")
    assert provider_preflight(SimpleNamespace(gemini_api_keys=keys))=="pilot_credential_config"


def test_credentials_repr_redacted():
    from src.shortline_ai_credentials import read_pilot_credentials
    credentials=read_pilot_credentials(SimpleNamespace(
        gemini_api_keys=["fixture-g-secret"],tavily_api_keys=["fixture-t-secret"],
        litellm_model="gemini/gemini-fixture"))
    assert credentials.model=="gemini-fixture"
    assert "fixture" not in repr(credentials)
    assert "fixture" not in str(credentials)
