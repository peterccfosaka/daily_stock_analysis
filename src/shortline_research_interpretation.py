"""Deterministic research interpretation of verified screening metrics.

All observations are server-derived. News metadata is not sufficient to
establish event direction, fundamental value or a causal price explanation.
No provider calls, trade instructions or modifications to screening signals.
"""
import math


def interpret_metrics(metrics):
    def number(key):
        value = metrics.get(key)
        return value if type(value) in (int, float) and math.isfinite(value) else None

    def section(state, keys):
        return {"state": state, "metrics": {key: number(key) for key in keys}}

    ma = ("adjusted_ma5", "adjusted_ma10", "adjusted_ma20")
    a, b, c = map(number, ma)
    trend = "unavailable"
    if all(v is not None and v > 0 for v in (a,b,c)):
        trend = "ascending_ma" if a>b>c else "descending_ma" if a<b<c else "mixed_ma"
    vol = number("volume_ratio_prior20")
    volume = ("unavailable" if vol is None or vol < 0 else
              "below_average" if vol < 1 else "above_average" if vol > 1 else "at_average")
    rsi = number("rsi14")
    momentum = ("unavailable" if rsi is None or not 0<=rsi<=100 else
                "high_rsi" if rsi>=70 else "low_rsi" if rsi<=30 else "middle_rsi")
    hist = number("macd_histogram_adjusted")
    macd = ("unavailable" if hist is None else
            "positive_histogram" if hist>0 else "negative_histogram" if hist<0 else "zero_histogram")
    rr = number("reward_risk_ratio")
    risk = ("unavailable" if rr is None or rr<0 else
            "reward_below_risk" if rr<1 else "reward_equals_risk" if rr==1 else "reward_above_risk")
    atr, close = number("atr14_raw"), number("raw_close")
    atr_pct = None
    if atr is not None and close is not None and atr>0 and close>0:
        value = atr / close * 100
        if math.isfinite(value):
            atr_pct = round(value, 4)
    return {
        "trend": section(trend, ma),
        "volume": section(volume, ("volume_ratio_prior20",)),
        "momentum": section(momentum, ("rsi14",)),
        "macd": section(macd, ("macd_histogram_adjusted",)),
        "scenario_risk": section(risk, ("reward_risk_ratio",)),
        "volatility": {"state": "available" if atr_pct is not None else "unavailable",
                       "metrics": {"atr14_raw": atr, "raw_close": close, "atr_pct": atr_pct}},
        "news_impact": {"state": "not_verified", "metrics": {}},
        "fundamental_value": {"state": "not_verified", "metrics": {}},
    }
