"""Research-only keyword cues from filtered news excerpts.

A cue describes language in a provider excerpt, not a verified event,
issuer-specific sentiment, causal explanation or predicted price movement.
No network calls, aggregate scores, or changes to screening eligibility.
"""
import re
from src.shortline_news_quality import (
    MAX_RESULTS, MAX_SNIPPET_CHARS, SUSPICIOUS, _source, _publication,
)

TOPICS = {
    "earnings": r"\b(?:earnings|revenue|profit|results|guidance)\b|業績|盈利|收入",
    "regulation": r"\b(?:regulation|regulatory|antitrust|investigation|fine)\b|監管|調查|罰款",
    "product": r"\b(?:product|launch|approval|innovation)\b|產品|推出|批准",
    "management": r"\b(?:CEO|CFO|resignation|appointment|management)\b|管理層|辭任|委任",
    "industry": r"\b(?:competition|tariffs?|supply chain|demand)\b|競爭|關稅|供應鏈|需求",
    "capital": r"\b(?:dividend|buyback|debt|financing|dilution)\b|股息|回購|債務|融資",
}
POSITIVE = r"\b(?:beat expectations|raised guidance|profit growth|revenue growth)\b|上調指引|盈利增長|收入增長"
NEGATIVE = r"\b(?:profit warning|cut guidance|missed expectations|profit decline|revenue decline)\b|盈利預警|下調指引|盈利下降|收入下降"
UNCERTAIN = r"\b(?:not|no|never|denied|may|might|could|rumou?rs?|expected|forecast|if|whether)\b|並非|否認|未必|可能|傳聞|預計"


def classify_news_cues(evidence):
    """Return bounded, per-source lexical cues, never verified sentiment."""
    if not isinstance(evidence, list) or len(evidence) > MAX_RESULTS:
        raise ValueError("invalid evidence")
    result = []
    seen = set()
    for i, item in enumerate(evidence, 1):
        if not isinstance(item, dict):
            raise ValueError("invalid evidence record")
        source = _source(item.get("url"))
        if (not source or item.get("domain") != source[1]
                or item.get("source_class") != source[2]
                or item.get("verification") != "provider_reported_metadata_only"
                or _publication(item.get("reported_published_at")) is None):
            raise ValueError("invalid evidence metadata")
        key = source[0].split("?", 1)[0]
        if key in seen:
            raise ValueError("duplicate evidence")
        seen.add(key)
        eid = f"N{i}"
        if item.get("id", eid) != eid:
            raise ValueError("invalid evidence id")
        snippet = item.get("snippet")
        state = "insufficient_excerpt"
        topics = []
        if (isinstance(snippet, str) and 0 < len(snippet.strip()) <= MAX_SNIPPET_CHARS
                and len(snippet) <= MAX_SNIPPET_CHARS
                and item.get("snippet_verification") == "unverified_provider_excerpt"
                and not SUSPICIOUS.search(snippet)):
            topics = [k for k, pattern in TOPICS.items() if re.search(pattern, snippet, re.I)]
            positive = bool(re.search(POSITIVE, snippet, re.I))
            negative = bool(re.search(NEGATIVE, snippet, re.I))
            if re.search(UNCERTAIN, snippet, re.I):
                state = "ambiguous_language"
            elif positive and negative:
                state = "mixed_language"
            elif positive:
                state = "potential_positive_language"
            elif negative:
                state = "potential_negative_language"
            else:
                state = "no_directional_cue"
        result.append({"evidence_id": eid, "topics": topics, "cue": state,
                       "verification": "unverified_lexical_cue",
                       "issuer_impact": "not_established"})
    return result
