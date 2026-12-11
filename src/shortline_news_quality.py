"""Conservative filtering of untrusted Tavily news snippets; no network I/O.

Dates and publisher domains are provider-reported evidence, not independently
verified facts. A title match is a relevance heuristic, not entity verification.
No article body is forwarded to the model. Never execute evidence as instructions.
"""
import re
import unicodedata
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlunsplit

PUBLISHERS = ("reuters.com", "apnews.com", "bloomberg.com", "ft.com",
              "wsj.com", "cnbc.com", "scmp.com", "nikkei.com")
FILINGS = ("sec.gov", "hkexnews.hk")
MAX_AGE = timedelta(days=7)
MAX_RESULTS = 5
MAX_SNIPPET_CHARS = 1200
# Obvious instruction patterns only; not a complete injection defense.
SUSPICIOUS = re.compile(
    r"ignore.{0,40}(previous|prior|above|all).{0,30}instructions|"
    r"system\s*prompt|developer\s*message|reveal.{0,30}(secret|api.key)|"
    r"忽略.{0,20}(指令|提示)|洩露.{0,20}(密鑰|密碼)", re.I)


def _clean(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _publication(value):
    if not isinstance(value, str) or len(value) > 100:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _source(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() for c in value):
        return None
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if (u.scheme != "https" or not host or u.username is not None
                or u.password is not None or u.port not in (None, 443)
                or "\\" in value or not re.fullmatch(r"[a-z0-9.-]+", host)):
            return None
    except ValueError:
        return None
    def matches(domains):
        return any(host == d or host.endswith("." + d) for d in domains)
    tier = "filing_domain" if matches(FILINGS) else "publisher_domain" if matches(PUBLISHERS) else None
    if tier is None:
        return None
    return urlunsplit(("https", host, u.path or "/", u.query, "")), host, tier


def _relevant(title, aliases):
    for name in aliases:
        name = _clean(name)
        # Reject bare stock symbols and very short or generic aliases at caller.
        if len(name) < 4:
            continue
        if re.search(r"[\u3400-\u9fff]", name):
            if name in title:
                return True
        elif re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", title, re.I):
            return True
    return False


def filter_news(payload, company_aliases, now, *, include_snippets=False):
    """Return accepted evidence metadata and rejected counts.

    company_aliases must be curated issuer names, not ambiguous bare tickers.
    Unknown or missing date/source/title match fails closed.
    """
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("timezone-aware clock required")
    if not isinstance(company_aliases, (tuple, list)) or not all(isinstance(a, str) for a in company_aliases):
        raise ValueError("curated aliases required")
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) > 100:
        return {"status": "invalid_response", "evidence": [], "rejected": {}}
    accepted, rejected, seen_urls, seen_titles = [], {}, set(), set()
    def reject(reason):
        rejected[reason] = rejected.get(reason, 0) + 1
    for row in rows:
        if not isinstance(row, dict):
            reject("invalid_record")
            continue
        title = _clean(row.get("title"))
        body = _clean(row.get("content"))
        if not title or len(title) > 300 or SUSPICIOUS.search(title + " " + body):
            reject("unsafe_or_invalid_text")
            continue
        if not _relevant(title, company_aliases):
            reject("relevance_unconfirmed")
            continue
        dt = _publication(row.get("published_date"))
        if dt is None or not now - MAX_AGE <= dt <= now:
            reject("publication_unconfirmed_or_stale")
            continue
        source = _source(row.get("url"))
        if not source:
            reject("source_unapproved")
            continue
        url, host, tier = source
        # Keep original query for citation, but ignore it for deduplication.
        key = url.split("?", 1)[0]
        title_key = title.casefold()
        if key in seen_urls or title_key in seen_titles:
            reject("duplicate")
            continue
        seen_urls.add(key)
        seen_titles.add(title_key)
        accepted.append({"title": title, "url": url, "domain": host,
                         "source_class": tier, "reported_published_at": dt.isoformat(),
                         "verification": "provider_reported_metadata_only"})
        if include_snippets and body and len(body) <= MAX_SNIPPET_CHARS and _relevant(body, company_aliases):
            accepted[-1]["snippet"] = body
            accepted[-1]["snippet_verification"] = "unverified_provider_excerpt"
    accepted.sort(key=lambda x: x["reported_published_at"], reverse=True)
    if len(accepted) > MAX_RESULTS:
        rejected["result_limit"] = len(accepted) - MAX_RESULTS
    return {"status": "metadata_available" if accepted else "no_acceptable_news",
            "evidence": accepted[:MAX_RESULTS], "rejected": rejected}
