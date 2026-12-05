from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from src import shortline_ai_worker as w
from src.shortline_provider_http import ProviderError

DAY = "2026-12-04"
NOW = datetime(2026,12,5,12,tzinfo=timezone.utc)
SYMBOL = "0700.HK"


@pytest.fixture
def fixture(monkeypatch,tmp_path):
    report = {"market":"hk","status":"complete","data_quality_status":"Verified",
              "strategy_eligible":True,"data_session_date":DAY,"universe_size":60,
              "valid_data_count":60,"bar_date_counts":{DAY:60},"watchlist":[],
              "candidates":[{"symbol":SYMBOL,"bar_date":DAY,"signal":"qualified",
                             "strategy":"shrink_pullback_pilot","raw_close":400,"score":62,
                             "adjusted_ma5":401,"adjusted_ma10":399,"adjusted_ma20":398}]}
    search = Mock(return_value={"results":[{"title":"Tencent results",
        "url":"https://reuters.com/fixture","published_date":"2026-12-04T12:00:00Z"}]})
    generate = Mock(return_value={"candidates":[{"finishReason":"STOP",
        "content":{"parts":[{"text":'{"observations":["ma_bullish_order"]}'}]}}]})
    calendar = Mock(return_value=DAY)
    monkeypatch.setattr(w,"search_news",search)
    monkeypatch.setattr(w,"generate_report",generate)
    monkeypatch.setattr(w,"expected_session",calendar)
    def run():
        return w.run_research(tmp_path/"budget.sqlite3",report,SYMBOL,("Tencent",),
                              "fixture-g","fixture-t","gemini-fixture",clock=lambda:NOW)
    return report,search,generate,calendar,run


def test_worker_success(fixture):
    report,search,generate,calendar,run=fixture
    original=deepcopy(report)
    result=run()
    assert result["status"]=="model_validated"
    assert result["provider_status"]=={"tavily":"metadata_available","gemini":"validated"}
    assert result["metrics"]["score"]==62
    assert result["signal_promotion"] is False
    assert report==original
    search.assert_called_once()
    generate.assert_called_once()
    assert calendar.call_count==3
    assert "https://reuters.com" not in generate.call_args.args[3]


@pytest.mark.parametrize("field,value",[("data_quality_status","Invalid"),("strategy_eligible",False),("valid_data_count",59)])
def test_invalid_before_network(fixture,field,value):
    report,search,generate,calendar,run=fixture
    report[field]=value
    with pytest.raises(ValueError):
        run()
    search.assert_not_called()
    generate.assert_not_called()


def test_session_changes_before_model(fixture):
    report,search,generate,calendar,run=fixture
    calendar.side_effect=[DAY,"2026-12-07"]
    with pytest.raises(ValueError):
        run()
    search.assert_called_once()
    generate.assert_not_called()


def test_session_changes_after_model(fixture):
    report,search,generate,calendar,run=fixture
    calendar.side_effect=[DAY,DAY,"2026-12-07"]
    with pytest.raises(ValueError):
        run()
    generate.assert_called_once()


@pytest.mark.parametrize("payload",[{},{"results":[]},{"results":[{"title":"Apple results"}]}])
def test_insufficient_news(fixture,payload):
    report,search,generate,calendar,run=fixture
    search.return_value=payload
    result=run()
    assert result["status"]=="deterministic_fallback"
    assert result["provider_status"]["gemini"]=="skipped_insufficient_news"
    generate.assert_not_called()


def test_search_failure(fixture):
    report,search,generate,calendar,run=fixture
    search.side_effect=ProviderError("provider_http_429")
    result=run()
    assert result["news_status"]=="provider_unavailable"
    assert result["status"]=="deterministic_fallback"
    generate.assert_not_called()


def test_model_failure(fixture):
    report,search,generate,calendar,run=fixture
    generate.side_effect=ProviderError("provider_http_401")
    result=run()
    assert result["status"]=="deterministic_fallback"
    assert result["provider_status"]["gemini"]=="unavailable"
    assert len(result["evidence"])==1


def test_model_output_rejected(fixture):
    report,search,generate,calendar,run=fixture
    generate.return_value={"candidates":[]}
    result=run()
    assert result["provider_status"]["gemini"]=="output_rejected"
    assert result["status"]=="deterministic_fallback"
