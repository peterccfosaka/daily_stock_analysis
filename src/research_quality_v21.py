"""Conservative HK/US research evidence gates; no network or paid API."""
import math
import re
from datetime import date
from urllib.parse import urlsplit


def positive(value):
    try:
        x = float(value)
        return x if math.isfinite(x) and x > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def validate_ohlc(open_price, high, low, close):
    """Do not manufacture missing high/low. Keep independently valid last price."""
    o, h, l, c = map(positive, (open_price, high, low, close))
    if None in (o, h, l, c):
        return {"open": o, "high": None, "low": None, "close": c}, "missing_ohlc"
    if not l <= min(o, c) <= max(o, c) <= h:
        return {"open": o, "high": None, "low": None, "close": c}, "inconsistent_ohlc"
    return {"open": o, "high": h, "low": l, "close": c}, "valid"


def admit_news(item, code, name, as_of, max_age, parse_date):
    """Require explicit issuer evidence and a dated, non-future source."""
    title = str(item.title or "")
    body = str(item.snippet or "")
    combined = (title + " " + body).casefold()
    normalized = str(code).upper()
    aliases = [str(name or "").strip().casefold()]
    if normalized.startswith("HK"):
        digits = normalized[2:].lstrip("0")
        if digits == "316":
            aliases += ["东方海外", "東方海外", "orient overseas", "ooil", "oocl"]
        code_match = bool(digits and re.search(
            r"(?<![0-9])0*" + re.escape(digits) + r"\s*\.hk\b|\bhk0*" + re.escape(digits) + r"(?![0-9])", combined, re.I))
    else:
        code_match = bool(re.search(r"(?<![a-z0-9])" + re.escape(normalized.casefold()) + r"(?![a-z0-9])", title.casefold()))
        # Short/common tickers alone are ambiguous (e.g. V, MA, META).
        if len(normalized) < 4 or normalized in {"META", "COST", "OPEN"}:
            code_match = False
    name_match = any(len(a) >= 3 and a in combined for a in aliases)
    if not (code_match or name_match):
        return "issuer_mismatch"
    if normalized in {"HK00316", "HK0316", "HK316"} and any(x in title.casefold() for x in ("china eastern airlines", "东方航空", "東方航空")):
        return "issuer_mismatch"
    try:
        parsed = parse_date(item.published_date)
        age = (as_of - parsed).days if parsed else None
    except (TypeError, ValueError, OverflowError):
        age = None
    if age is None:
        return "unknown_date"
    if not 0 <= age <= max_age:
        return "outside_window"
    try:
        u = urlsplit(str(item.url or ""))
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return "invalid_url"
    except ValueError:
        return "invalid_url"
    return "accepted"


def news_key(item):
    u = urlsplit(item.url)
    return (u.hostname.lower(), u.path.rstrip("/"))
