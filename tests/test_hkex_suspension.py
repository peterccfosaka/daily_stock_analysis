"""Offline regressions for bounded HKEX suspension evidence."""
from datetime import date
from unittest.mock import Mock
import json
import pytest

from src.services.screening.hkex_suspension import (
    EvidenceLookup, HKEXDiscovery, PersistentEvidence, official_url, parse_notice, build_lookup,
)

HALT = "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1113/2026111300062.htm"
RESUME = "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1116/2026111600157.htm"
DAY = "2026-11-13"
TICKER = "0017.HK"
H = "<h1>EXCHANGE NOTICE - TRADING HALT</h1><p>Trading in shares (stock code: 00017) will be halted at 9:00 a.m. on 13/11/2026</p>"
R = "<h1>EXCHANGE NOTICE - RESUMPTION OF TRADING</h1><p>Trading in shares (stock code: 00017) will be resumed at 9:00 a.m. on 16/11/2026</p>"


class Response:
    encoding = "utf-8"
    headers = {"Content-Type": "text/html"}
    def __init__(self, body="", status=200):
        self.body = body
        self.status_code = status
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def iter_content(self, size):
        yield self.body.encode()


@pytest.mark.parametrize("url", [HALT.replace("https:", "http:"),
    HALT.replace("www1.hkexnews.hk", "evil.example"), HALT+"?x=1",
    HALT.replace("www1.hkexnews.hk", "user@www1.hkexnews.hk")])
def test_reject_noncanonical_url(url):
    assert not official_url(url)


def test_exact_notice_identity_and_time():
    assert parse_notice(H, TICKER, "halt") == date(2026,11,13)
    assert parse_notice(R, TICKER, "resume") == date(2026,11,16)
    assert parse_notice(H, "0316.HK", "halt") is None
    assert parse_notice(H.replace("9:00", "10:00"), TICKER, "halt") is None
    assert parse_notice(H, TICKER, "resume") is None


def test_verified_pair_and_memory_cache():
    get = Mock(side_effect=[Response(H), Response(R)])
    discover = Mock(return_value=(HALT, RESUME))
    lookup = EvidenceLookup(discover, get=get, sleep=Mock())
    first = lookup.lookup(TICKER, DAY)
    assert first["verified"] is True
    assert first["resume_date"] == "2026-11-16"
    first["verified"] = False
    assert lookup.lookup(TICKER, DAY)["verified"] is True
    assert get.call_count == 2
    assert discover.call_count == 1
    assert get.call_args.kwargs["allow_redirects"] is False


def test_429_stops_notice_requests():
    get = Mock(return_value=Response(status=429))
    lookup = EvidenceLookup(lambda *_:(HALT, RESUME), get=get, sleep=Mock())
    assert lookup.lookup(TICKER, DAY) is None
    assert lookup.lookup("0316.HK", DAY) is None
    assert get.call_count == 1


def test_budget_bounds():
    get = Mock(return_value=Response(H))
    lookup = EvidenceLookup(lambda *_:(HALT, RESUME), get=get,
                            sleep=Mock(), max_requests=1)
    assert lookup.lookup(TICKER, DAY) is None
    assert lookup.lookup("0316.HK", DAY) is None
    assert get.call_count == 1


def test_persistent_candidates_across_instances(tmp_path):
    discover = Mock(return_value=(HALT, RESUME))
    path = tmp_path / "cache.sqlite3"
    assert PersistentEvidence(path, discover, clock=lambda:1000)(TICKER, DAY) == (HALT, RESUME)
    assert PersistentEvidence(path, discover, clock=lambda:1001)(TICKER, DAY) == (HALT, RESUME)
    assert discover.call_count == 1
    assert PersistentEvidence(path, discover, clock=lambda:90000)(TICKER, DAY) == (HALT, RESUME)
    assert discover.call_count == 2


def test_negative_cache_expiry(tmp_path):
    discover = Mock(return_value=(None,None))
    path = tmp_path / "cache.sqlite3"
    for now in (1000, 1001, 1901):
        assert PersistentEvidence(path, discover, clock=lambda:now)(TICKER, DAY) == (None,None)
    assert discover.call_count == 2


def test_discovery_only_returns_exact_candidate():
    def result(title, url):
        return Response(json.dumps({"result":[{"STOCK_CODE":"00017","TITLE":title,"FILE_LINK":url}]}))
    get = Mock(side_effect=[result("TRADING HALT",HALT),result("RESUMPTION OF TRADING",RESUME)])
    assert HKEXDiscovery(get=get,sleep=Mock())(TICKER,DAY) == (HALT,RESUME)
    assert get.call_count == 2


def test_discovery_rejects_wrong_code():
    get = Mock(return_value=Response(json.dumps({"result":[
        {"STOCK_CODE":"00316","TITLE":"TRADING HALT","FILE_LINK":HALT}]})))
    assert HKEXDiscovery(get=get,sleep=Mock())(TICKER,DAY) == (None,None)


def test_discovery_opt_in(monkeypatch,tmp_path):
    monkeypatch.delenv("DSA_HKEX_DISCOVERY_ENABLED",raising=False)
    assert build_lookup(tmp_path/"stock_analysis.db") is None
    monkeypatch.setenv("DSA_HKEX_DISCOVERY_ENABLED","true")
    assert callable(build_lookup(tmp_path/"stock_analysis.db"))


def test_dynamic_evidence_never_promotes(monkeypatch):
    import pandas as pd
    from src import shortline_data_guard as guard
    frame = pd.DataFrame({"Open":10., "High":12., "Low":9.,
                          "Close":11., "Adj Close":11., "Volume":100},
                         index=pd.bdate_range("2026-10-01",periods=40))
    day = str(frame.index[5].date())
    frame.loc[frame.index[5],"Volume"] = 0
    before = frame.copy(deep=True)
    monkeypatch.setattr(guard,"get_trading_dates",lambda *a:frame.index)
    proof = {"verified":True,"source":"HKEX","halt_date":day,
             "resume_date":str(frame.index[6].date()),"halt_url":HALT,"resume_url":RESUME}
    audit = []
    result = guard.guarded_download("hk",frame.index[-1].date(),
        lambda *a,**kw:frame, audit=audit,evidence_lookup=lambda *_:proof)(["0316.HK"])
    assert result.empty
    assert audit[0]["status"] == "Confirmed Suspension"
    assert audit[0]["strategy_eligible"] is False
    pd.testing.assert_frame_equal(frame,before)


def test_shared_budget_across_discovery_and_downloads():
    from src.services.screening.hkex_suspension import RequestBudget
    now = [100.0]
    starts = []
    def sleep(seconds):
        now[0] += seconds
    def get(url, **kwargs):
        starts.append(now[0])
        if url == HKEXDiscovery.endpoint:
            title = kwargs["params"]["title"]
            link = HALT if title == "TRADING HALT" else RESUME
            return Response(json.dumps({"result":[{"STOCK_CODE":"00017","TITLE":title,"FILE_LINK":link}]}))
        return Response(H if url == HALT else R)
    budget = RequestBudget(max_requests=4, sleep=sleep, clock=lambda:now[0])
    discovery = HKEXDiscovery(get=get, budget=budget)
    lookup = EvidenceLookup(discovery, get=get, budget=budget)
    assert lookup.lookup(TICKER, DAY)["verified"] is True
    assert starts == [100.0,103.0,106.0,109.0]
    assert budget.remaining == 0
    assert lookup.lookup("0316.HK", DAY) is None
    assert len(starts) == 4


@pytest.mark.parametrize("source", ["discovery", "notice"])
def test_shared_429_blocks_both_request_paths(source):
    from src.services.screening.hkex_suspension import RequestBudget
    get = Mock(return_value=Response(status=429))
    budget = RequestBudget(sleep=Mock())
    discovery = HKEXDiscovery(get=get, budget=budget)
    lookup = EvidenceLookup(discovery, get=get, budget=budget)
    if source == "discovery":
        assert discovery(TICKER, DAY) == (None,None)
    else:
        assert lookup._fetch(HALT) is None
    assert budget.blocked
    assert lookup._fetch(HALT) is None
    assert discovery(TICKER, DAY) == (None,None)
    assert get.call_count == 1


def test_build_lookup_uses_one_shared_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("DSA_HKEX_DISCOVERY_ENABLED", "true")
    lookup = build_lookup(tmp_path / "stock_analysis.db").__self__
    assert lookup.budget is lookup.discover.discover.budget
    assert lookup.budget.remaining == 6


# Minimal fixtures reproducing the observed HKEX response format, 2026-12-05.
CHINESE_HALT = ("<h1>交易所通告 - 短暫停牌</h1>"
                "<p>新世界發展有限公司的股份（證券代號：00017）"
                "和債券（證券代號：04526）將於今天（13/11/2026）"
                "上午九時正起短暫停止買賣。</p>")


def test_live_chinese_format_with_mislabeled_charset():
    response = Response(CHINESE_HALT)
    response.encoding = "ISO-8859-1"
    get = Mock(side_effect=[response, Response(R)])
    proof = EvidenceLookup(lambda *_:(HALT, RESUME), get=get, sleep=Mock()).lookup(TICKER, DAY)
    assert proof["verified"] is True
    assert proof["resume_date"] == "2026-11-16"


@pytest.mark.parametrize("body", [
    CHINESE_HALT.replace("交易所通告", "公司公告"),
    CHINESE_HALT.replace("00017", "00170"),
    CHINESE_HALT.replace("上午九時正", "上午十時正"),
    CHINESE_HALT + "14/11/2026",
])
def test_live_chinese_format_rejects_unverified_notice(body):
    assert parse_notice(body, TICKER, "halt") is None


def test_live_search_multicode_html_and_pdf_candidates():
    def result(title, link):
        return Response(json.dumps({"result":[
            {"STOCK_CODE":"00017<br/>04526","TITLE":title,"FILE_LINK":link.replace(".htm",".pdf")},
            {"STOCK_CODE":"00017<br/>04526","TITLE":title,"FILE_LINK":link},
            {"STOCK_CODE":"00170<br/>04526","TITLE":title,"FILE_LINK":link.replace("0062","0063").replace("0157","0158")},
        ]}))
    get = Mock(side_effect=[result("EXCHANGE NOTICE - TRADING HALT",HALT),
                            result("EXCHANGE NOTICE - RESUMPTION OF TRADING",RESUME)])
    assert HKEXDiscovery(get=get,sleep=Mock())(TICKER,DAY) == (HALT,RESUME)
