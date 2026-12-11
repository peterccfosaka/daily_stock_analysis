"""Isolated, bounded research worker. Not registered as a public API task.

The caller must supply a server-curated issuer alias list and saved screening
record. Production dispatch remains blocked by provider_preflight. This worker
does not call the shared analyzer, send notifications or change screening data.
"""
from datetime import datetime, timezone
from copy import deepcopy
from pathlib import Path

from src.shortline_ai_report import prepare_context, build_prompt, assemble_report
from src.shortline_news_quality import filter_news
from src.shortline_provider_http import search_news, generate_report, ProviderError
from src.shortline_data_guard import expected_session


def run_research(db_path: Path, report: dict, symbol: str, issuer_aliases: tuple[str, ...],
                 gemini_key: str, tavily_key: str, model: str, *, clock=None):
    """At most one search and one model attempt; validate again before each.

    A missing calendar, nonqualifying candidate or stale result aborts before
    network use. A provider failure yields explicitly labelled degradation.
    """
    clock = clock or (lambda: datetime.now(timezone.utc))
    snapshot = deepcopy(report)
    market = snapshot.get("market")
    if market not in ("hk", "us"):
        raise ValueError("invalid market")
    if (not isinstance(issuer_aliases, tuple) or not 1 <= len(issuer_aliases) <= 8
            or not all(isinstance(a, str) and 4 <= len(a.strip()) <= 100
                       for a in issuer_aliases)):
        raise ValueError("invalid issuer aliases")
    empty = {"status": "no_acceptable_news", "evidence": []}

    def checked(news):
        return prepare_context(snapshot, symbol, expected_session(market, clock()), news)

    context = checked(empty)
    provider_status = {"tavily": "not_attempted", "gemini": "not_attempted"}
    try:
        raw = search_news(db_path, tavily_key, issuer_aliases[0] + " " + symbol + " company news")
    except ProviderError:
        news = {"status": "provider_unavailable", "evidence": []}
        provider_status["tavily"] = "unavailable"
    else:
        news = filter_news(raw, issuer_aliases, clock(), include_snippets=True)
        provider_status["tavily"] = news["status"]
    context = checked(news)
    # Model selects technical observations and eligible news focus IDs only.
    # Do not waste its request if the search could not provide evidence.
    payload = None
    if news["status"] == "metadata_available":
        try:
            payload = generate_report(db_path, gemini_key, model, build_prompt(context))
            provider_status["gemini"] = "response_received"
        except ProviderError:
            provider_status["gemini"] = "unavailable"
    else:
        provider_status["gemini"] = "skipped_insufficient_news"
    context = checked(news)
    result = assemble_report(context, payload)
    if provider_status["gemini"] == "response_received":
        provider_status["gemini"] = ("validated" if result["status"] == "model_validated"
                                    else "output_rejected")
    result["provider_status"] = provider_status
    result["news_rejected"] = dict(news.get("rejected", {}))
    return result
