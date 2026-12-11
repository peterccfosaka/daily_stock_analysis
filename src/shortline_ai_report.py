"""Research-only Gemini input and output contract.

Model chooses predefined qualitative observations, never prices, scores,
trade instructions, free-text claims or news URLs. News titles remain
unverified metadata. No network calls or mutation of screening records.
"""
import json
import math
import re
from copy import deepcopy

from src.shortline_data_guard import verified
from src.shortline_research_interpretation import interpret_metrics
from src.shortline_news_cues import classify_news_cues

METRICS = ("raw_close", "score", "adjusted_ma5", "adjusted_ma10", "adjusted_ma20",
           "volume_ratio_prior20", "daily_volatility_pct", "rsi14",
           "macd_histogram_adjusted", "atr14_raw", "reward_risk_ratio")
STRATEGIES = {"shrink_pullback_pilot", "volume_breakout_pilot", "trend_recovery_pilot"}
LIMITATIONS = ("research_only", "no_trade_instruction", "score_not_probability",
               "news_metadata_not_independently_verified", "fundamentals_not_verified")
MAX_MODEL_TEXT = 8192


def prepare_context(report, symbol, expected, news):
    if not verified(report, expected):
        raise ValueError("unverified screening")
    market = report.get("market")
    if market not in ("hk", "us") or not isinstance(symbol, str):
        raise ValueError("invalid instrument")
    pattern = r"[0-9]{4}\.HK" if market == "hk" else r"[A-Z]{1,5}(?:-[A-Z])?"
    if not re.fullmatch(pattern, symbol):
        raise ValueError("invalid instrument")
    rows = [r for r in report["candidates"] if r.get("symbol") == symbol]
    if len(rows) != 1 or rows[0].get("signal") != "qualified":
        raise ValueError("not uniquely qualified")
    row = rows[0]
    if row.get("strategy") not in STRATEGIES:
        raise ValueError("unknown strategy")
    metrics = {}
    for k in METRICS:
        v = row.get(k)
        if v is not None and (type(v) not in (int, float) or not math.isfinite(v)):
            raise ValueError("invalid metric")
        metrics[k] = v
    if metrics["raw_close"] is None or metrics["raw_close"] <= 0 or metrics["score"] is None:
        raise ValueError("missing core metrics")
    if not isinstance(news, dict) or news.get("status") not in (
            "metadata_available", "no_acceptable_news", "invalid_response", "provider_unavailable"):
        raise ValueError("invalid news state")
    items = news.get("evidence")
    if not isinstance(items, list) or len(items) > 5 or bool(items) != (news["status"] == "metadata_available"):
        raise ValueError("invalid evidence")
    evidence = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("verification") != "provider_reported_metadata_only":
            raise ValueError("invalid evidence verification")
        evidence.append({"id": f"N{i}", **{k: item[k] for k in (
            "title", "url", "domain", "source_class", "reported_published_at", "verification")}})
    # Only offer observations whose predicates are actually supported.
    allowed = ["research_limitations"]
    a,b,c = (metrics[k] for k in ("adjusted_ma5","adjusted_ma10","adjusted_ma20"))
    if all(v is not None for v in (a,b,c)) and a>b>c:
        allowed.append("ma_bullish_order")
    if metrics["volume_ratio_prior20"] is not None and metrics["volume_ratio_prior20"] < 1:
        allowed.append("volume_below_prior20")
    if metrics["atr14_raw"] is not None and metrics["atr14_raw"] > 0:
        allowed.append("atr_risk_available")
    return {"symbol": symbol, "market": market, "bar_date": str(expected),
            "strategy": row["strategy"], "metrics": metrics,
            "allowed_observations": allowed, "news_status": news["status"],
            "evidence": evidence, "news_cues": classify_news_cues(items)}


def build_prompt(context):
    # Titles and URLs are deliberately excluded from the model input. With
    # metadata alone the model cannot support substantive news interpretation.
    data = {k: context[k] for k in ("symbol","market","bar_date","strategy",
                                   "metrics","allowed_observations","news_status")}
    cues = [c for c in context.get("news_cues", []) if c["topics"]]
    if cues:
        data["news_cues"] = cues
        data["technical_interpretation"] = interpret_metrics(context["metrics"])
        return ("Select supported technical observation codes and prioritize relevant news evidence IDs. "
                "Return exactly one JSON object with observations (unique allowed codes) and "
                "news_focus (unique evidence IDs from news_cues, possibly empty). "
                "Cues describe unverified language, not facts or issuer impact. "
                "Do not infer causation, prices, predictions, recommendations or new claims. "
                "Data: " + json.dumps(data, allow_nan=False, ensure_ascii=False))
    return ("Select relevant observation codes from allowed_observations only. "
            "Return exactly one JSON object with key observations (list of unique codes). "
            "No prose, prices, predictions, recommendations, or other keys. "
            "News metadata is not independently verified and is not available for interpretation. "
            "Data: " + json.dumps(data, allow_nan=False, ensure_ascii=False))


def _unique_pairs(pairs):
    result = {}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result


def validate_model_response(payload, context):
    """Reject unsupported output, including blocked/truncated model responses."""
    try:
        if payload.get("promptFeedback", {}).get("blockReason"):
            raise ValueError("blocked prompt")
        candidates = payload["candidates"]
        if len(candidates) != 1 or candidates[0]["finishReason"] != "STOP":
            raise ValueError("incomplete response")
        parts = candidates[0]["content"]["parts"]
        if len(parts) != 1 or set(parts[0]) != {"text"}:
            raise ValueError("unexpected response parts")
        raw = parts[0]["text"]
        if not isinstance(raw, str) or len(raw) > MAX_MODEL_TEXT:
            raise ValueError("invalid model text")
        result = json.loads(raw, object_pairs_hook=_unique_pairs)
        cues = [c for c in context.get("news_cues", []) if c["topics"]]
        keys = {"observations", "news_focus"} if cues else {"observations"}
        if not isinstance(result, dict) or set(result) != keys:
            raise ValueError("unexpected output schema")
        values = result["observations"]
        if (not isinstance(values,list) or not values
                or not all(isinstance(v,str) and v in context["allowed_observations"] for v in values)
                or len(set(values)) != len(values)):
            raise ValueError("unsupported observations")
        if cues:
            focus = result["news_focus"]
            allowed_ids = {c["evidence_id"] for c in cues}
            if (not isinstance(focus, list) or len(focus) > len(allowed_ids)
                    or not all(isinstance(v, str) and v in allowed_ids for v in focus)
                    or len(set(focus)) != len(focus)):
                raise ValueError("unsupported evidence reference")
            return values, focus
        return values
    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
        raise ValueError("model_output_rejected") from None


def assemble_report(context, payload=None):
    """Keep original values and citations server-owned, even on AI failure."""
    status = "model_validated"
    focus = []
    try:
        selected = validate_model_response(payload, context)
        if isinstance(selected, tuple):
            observations, focus = selected
        else:
            observations = selected
    except ValueError:
        status = "deterministic_fallback"
        observations = list(context["allowed_observations"])
    return {"schema": 1, "status": status, "research_only": True,
            "trade_instruction": False, "signal_promotion": False,
            "symbol": context["symbol"], "market": context["market"],
            "bar_date": context["bar_date"], "strategy": context["strategy"],
            "metrics": deepcopy(context["metrics"]), "observations": observations,
            "interpretation": interpret_metrics(context["metrics"]),
            "news_cues": deepcopy(context.get("news_cues", [])), "news_focus": focus,
            "news_fact_check": "not_independently_verified",
            "news_status": context["news_status"], "evidence": deepcopy(context["evidence"]),
            "limitations": list(LIMITATIONS)}
