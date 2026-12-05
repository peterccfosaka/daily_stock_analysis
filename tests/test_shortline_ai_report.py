import json
from copy import deepcopy

import pytest

from src.shortline_ai_report import prepare_context, build_prompt, assemble_report

DAY = "2026-12-04"
SYMBOL = "0700.HK"


def report():
    return {"market":"hk", "status":"complete", "data_quality_status":"Verified",
            "strategy_eligible":True, "data_session_date":DAY, "universe_size":60,
            "valid_data_count":60, "bar_date_counts":{DAY:60}, "watchlist":[],
            "candidates":[{"symbol":SYMBOL,"bar_date":DAY,"signal":"qualified",
                "strategy":"shrink_pullback_pilot","raw_close":400,"score":62,
                "adjusted_ma5":401,"adjusted_ma10":399,"adjusted_ma20":398,
                "volume_ratio_prior20":0.7,"atr14_raw":4}]}


def news():
    return {"status":"metadata_available","evidence":[{
        "title":"Tencent results fixture","url":"https://reuters.com/fixture",
        "domain":"reuters.com","source_class":"publisher_domain",
        "reported_published_at":"2026-12-04T12:00:00+00:00",
        "verification":"provider_reported_metadata_only"}]}


def context():
    return prepare_context(report(),SYMBOL,DAY,news())


def model(text,finish="STOP"):
    return {"candidates":[{"finishReason":finish,"content":{"parts":[{"text":text}]}}]}


def test_valid_model_and_original_values():
    c=context()
    before=deepcopy(c)
    result=assemble_report(c,model('{"observations":["ma_bullish_order"]}'))
    assert result["status"]=="model_validated"
    assert result["metrics"]["raw_close"]==400
    assert result["metrics"]["score"]==62
    assert result["evidence"]==c["evidence"]
    assert result["signal_promotion"] is False
    assert result["trade_instruction"] is False
    assert c==before


@pytest.mark.parametrize("text",[
    '{"observations":["buy_now"]}',
    '{"observations":["ma_bullish_order"],"price":999}',
    '{"observations":["research_limitations"],"observations":["ma_bullish_order"]}',
    '{"observations":["ma_bullish_order","ma_bullish_order"]}',
    '{"observations":[]}',
    '{"observations":[{"url":"https://fake.example"}]}',
    'not json',
])
def test_reject_model_output(text):
    r=assemble_report(context(),model(text))
    assert r["status"]=="deterministic_fallback"
    assert r["metrics"]["raw_close"]==400


@pytest.mark.parametrize("payload",[None,{},model('{"observations":["research_limitations"]}',"MAX_TOKENS"),{"promptFeedback":{"blockReason":"SAFETY"}}])
def test_failed_model_fallback(payload):
    assert assemble_report(context(),payload)["status"]=="deterministic_fallback"


@pytest.mark.parametrize("field,value",[("data_quality_status","Stale"),("strategy_eligible",False),("valid_data_count",59),("data_session_date","2026-12-03")])
def test_unverified_screening(field,value):
    r=report()
    r[field]=value
    with pytest.raises(ValueError):
        prepare_context(r,SYMBOL,DAY,news())


def test_watchlist_not_promoted():
    r=report()
    r["watchlist"]=r["candidates"]
    r["candidates"]=[]
    with pytest.raises(ValueError):
        prepare_context(r,SYMBOL,DAY,news())


def test_prompt_excludes_untrusted_news_text_and_urls():
    p=build_prompt(context())
    assert "Tencent results fixture" not in p
    assert "https://reuters.com" not in p
    assert "allowed_observations" in p


def test_unsupported_observation_rejected():
    r=report()
    r["candidates"][0]["adjusted_ma5"]=390
    c=prepare_context(r,SYMBOL,DAY,news())
    assert "ma_bullish_order" not in c["allowed_observations"]
    assert assemble_report(c,model('{"observations":["ma_bullish_order"]}'))["status"]=="deterministic_fallback"
