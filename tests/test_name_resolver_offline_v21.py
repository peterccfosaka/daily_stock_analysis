"""Regression tests for opt-in offline name resolution."""
import json
import time
from unittest.mock import Mock
import pytest
from src.services import name_to_code_resolver as r

@pytest.fixture
def isolated(monkeypatch,tmp_path):
    for key,value in {"_akshare_cache":None,"_akshare_failure_cache":None,"_akshare_inflight":None,"_akshare_disk_checked":False,"_AKSHARE_DISK_CACHE_PATH":tmp_path/"cache.json"}.items():
        monkeypatch.setattr(r,key,value)
    monkeypatch.setenv("DSA_NAME_RESOLVER_REMOTE_ENABLED","false")
    remote=Mock(side_effect=AssertionError("unexpected remote refresh"))
    monkeypatch.setattr(r,"_spawn_refresh_locked",remote)
    return remote

def test_offline_cold(isolated):
    assert r._get_akshare_name_to_code() is None
    isolated.assert_not_called()

def test_offline_stale_memory(isolated,monkeypatch):
    m={"测试名称":"600001"}
    monkeypatch.setattr(r,"_akshare_cache",(time.time()-86400,m))
    assert r._get_akshare_name_to_code() is m
    isolated.assert_not_called()

def test_offline_disk(isolated):
    m={"测试名称":"600001"}
    r._AKSHARE_DISK_CACHE_PATH.write_text(json.dumps({"ts":time.time()-86400,"map":m}))
    assert r._get_akshare_name_to_code()==m
    isolated.assert_not_called()

def test_offline_corrupt_disk(isolated):
    r._AKSHARE_DISK_CACHE_PATH.write_text("{bad")
    assert r._get_akshare_name_to_code() is None
    isolated.assert_not_called()

def test_default_remote_enabled(monkeypatch):
    monkeypatch.delenv("DSA_NAME_RESOLVER_REMOTE_ENABLED",raising=False)
    assert r._remote_name_refresh_enabled()

def test_known_local_codes(isolated):
    for code,market in (("00700","hk"),("NVDA","us")):
        stock=r.lookup_stock_by_code(code)
        assert stock is not None and stock.market==market
    isolated.assert_not_called()

def test_thread_start_failure_backoff(monkeypatch,tmp_path):
    monkeypatch.setenv("DSA_NAME_RESOLVER_REMOTE_ENABLED","true")
    for key,value in {"_akshare_cache":None,"_akshare_failure_cache":None,"_akshare_inflight":None,"_akshare_disk_checked":True}.items():
        monkeypatch.setattr(r,key,value)
    start=Mock(side_effect=RuntimeError("fixture thread failure"))
    monkeypatch.setattr(r.threading,"Thread",Mock(return_value=Mock(start=start)))
    assert r._get_akshare_name_to_code() is None
    assert r._akshare_failure_cache is not None
    assert r._get_akshare_name_to_code() is None
    start.assert_called_once()
