import sqlite3
from contextlib import closing
from unittest.mock import MagicMock
import pytest
from src import shortline_provider_http as h

@pytest.fixture
def transport(monkeypatch,tmp_path):
    session=MagicMock()
    response=session.__enter__.return_value.post.return_value.__enter__.return_value
    response.status_code=200
    response.iter_content.return_value=[b'{"results":[]}']
    monkeypatch.setattr(h.requests,"Session",lambda:session)
    monkeypatch.setattr(h.time,"time",lambda:100000)
    return tmp_path/"budget.sqlite3",session.__enter__.return_value,response

def test_tavily_one_request(transport):
    path,session,response=transport
    assert h.search_news(path,"fixture","Tencent earnings")=={"results":[]}
    args,kwargs=session.post.call_args
    assert args==("https://api.tavily.com/search",)
    assert kwargs["allow_redirects"] is False
    assert kwargs["stream"] is True
    assert session.trust_env is False
    assert session.mount.call_args.args[1].max_retries.total==0
    with pytest.raises(h.ProviderError,match="provider_budget_blocked"):
        h.search_news(path,"fixture","Tencent earnings")
    assert session.post.call_count==1

@pytest.mark.parametrize("status",[301,401,403,429,500])
def test_no_retry_or_redirect(transport,status):
    path,session,response=transport
    response.status_code=status
    with pytest.raises(h.ProviderError,match="provider_http_"+str(status)):
        h.search_news(path,"fixture","news")
    assert session.post.call_count==1
    response.iter_content.assert_not_called()

def test_gemini_fixed_endpoint(transport):
    path,session,response=transport
    h.generate_report(path,"fixture","gemini-fixture","research")
    args,kwargs=session.post.call_args
    assert args==("https://generativelanguage.googleapis.com/v1beta/models/gemini-fixture:generateContent",)
    assert kwargs["headers"]["x-goog-api-key"]=="fixture"

def test_invalid_model_no_io(transport):
    path,session,response=transport
    with pytest.raises(h.ProviderError,match="invalid_model"):
        h.generate_report(path,"fixture","../other","research")
    session.post.assert_not_called()
    assert not path.exists()

def test_bounded_response(transport,monkeypatch):
    path,session,response=transport
    monkeypatch.setattr(h,"MAX_RESPONSE",8)
    with pytest.raises(h.ProviderError,match="response_too_large"):
        h.search_news(path,"fixture","news")

def test_invalid_json(transport):
    path,session,response=transport
    response.iter_content.return_value=[b'not json']
    with pytest.raises(h.ProviderError,match="provider_transport_or_json_error"):
        h.search_news(path,"fixture","news")

def test_transport_failure_consumes_attempt(transport):
    path,session,response=transport
    session.post.side_effect=h.requests.Timeout("fixture secret")
    with pytest.raises(h.ProviderError,match="provider_transport_or_json_error") as err:
        h.search_news(path,"fixture","news")
    assert "fixture" not in str(err.value)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM pilot_provider_calls").fetchone()[0]==1


@pytest.mark.parametrize("key",["", "a b", "a\nb", "a\rb", "a\tb", "密鑰", "a\x00b", "a"*513])
def test_invalid_key_before_reservation(transport,key):
    path,session,response=transport
    with pytest.raises(h.ProviderError,match="^invalid_credential$"):
        h.search_news(path,key,"news")
    session.post.assert_not_called()
    assert not path.exists()


@pytest.mark.parametrize("provider,url",[
    ("gemini","https://api.tavily.com/search"),
    ("tavily","https://api.tavily.com.evil.example/search"),
    ("tavily","https://api.tavily.com/search?redirect=1"),
    ("gemini","https://generativelanguage.googleapis.com/v1beta/models/gemini-fixture/../secret:generateContent"),
])
def test_mismatched_endpoint_before_reservation(transport,provider,url):
    path,session,response=transport
    with pytest.raises(h.ProviderError,match="^invalid_provider_endpoint$"):
        h._post(path,provider,url,"fixture",{})
    session.post.assert_not_called()
    assert not path.exists()


def test_tls_verification_explicit(transport):
    path,session,response=transport
    h.search_news(path,"fixture","news")
    assert session.post.call_args.kwargs["verify"] is True
