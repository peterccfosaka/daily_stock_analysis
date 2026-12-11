from src.shortline_research_interpretation import interpret_metrics

def test_supported_interpretations():
    result=interpret_metrics({"adjusted_ma5":103,"adjusted_ma10":102,"adjusted_ma20":100,
        "volume_ratio_prior20":0.7,"rsi14":72,"macd_histogram_adjusted":-0.2,
        "reward_risk_ratio":0.8,"atr14_raw":2,"raw_close":100})
    assert result["trend"]["state"]=="ascending_ma"
    assert result["volume"]["state"]=="below_average"
    assert result["momentum"]["state"]=="high_rsi"
    assert result["macd"]["state"]=="negative_histogram"
    assert result["scenario_risk"]["state"]=="reward_below_risk"
    assert result["volatility"]["metrics"]["atr_pct"]==2
    assert result["news_impact"]["state"]=="not_verified"
    assert result["fundamental_value"]["state"]=="not_verified"

def test_missing_or_invalid_metrics_fail_closed():
    result=interpret_metrics({"rsi14":101,"volume_ratio_prior20":-1,
        "raw_close":0,"atr14_raw":2,"reward_risk_ratio":float("inf")})
    for key in ("trend","volume","momentum","macd","scenario_risk","volatility"):
        assert result[key]["state"]=="unavailable"

def test_neutral_and_descending_states():
    result=interpret_metrics({"adjusted_ma5":98,"adjusted_ma10":99,"adjusted_ma20":100,
        "volume_ratio_prior20":1,"rsi14":30,"macd_histogram_adjusted":0,"reward_risk_ratio":1})
    assert result["trend"]["state"]=="descending_ma"
    assert result["volume"]["state"]=="at_average"
    assert result["momentum"]["state"]=="low_rsi"
    assert result["macd"]["state"]=="zero_histogram"
    assert result["scenario_risk"]["state"]=="reward_equals_risk"
