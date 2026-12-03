"""Bounded, fail-closed HKEX exchange notice verification.

Only explicitly paired exchange HTML notices can establish suspension.
Discovery is deliberately separate from verification: titles alone are not proof.
"""
import re
import time
from copy import deepcopy
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

import requests

_HOSTS = {"www1.hkexnews.hk", "www.hkexnews.hk"}
_PATH = re.compile(r"/listedco/listconews/(?:sehk|gem)/\d{4}/\d{4}/\d{13}(?:_c)?\.htm")
_MAX_BYTES = 256_000


class _NoticeText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def official_url(url):
    if not isinstance(url, str):
        return False
    try:
        u = urlsplit(url)
        return (u.scheme == "https" and u.netloc in _HOSTS
                and not u.query and not u.fragment
                and _PATH.fullmatch(u.path) is not None)
    except ValueError:
        return False


def parse_notice(html, ticker, kind):
    """Accept only narrow exchange notice wording, otherwise return None."""
    if not re.fullmatch(r"\d{4}\.HK", ticker) or kind not in {"halt", "resume"}:
        return None
    parser = _NoticeText()
    parser.feed(html)
    text = " ".join(" ".join(parser.parts).split())
    code = str(int(ticker[:4])).zfill(5)
    english = re.search(r"shares\s*\(stock code:\s*" + code + r"\)", text, re.I)
    chinese = re.search(r"股份\s*[（(]證券代號[：:]\s*" + code + r"[）)]", text)
    if not (english or chinese):
        return None
    if kind == "halt":
        en = r"EXCHANGE NOTICE\s*[-–]\s*(?:TRADING HALT|SUSPENSION OF TRADING)"
        action = r"(?:will be halted|has been halted|will be suspended)\s+(?:with effect from\s+|at\s+)?9:00\s*a\.m\."
        zh = r"上午九時正起短暫停止買賣"
    else:
        en = r"EXCHANGE NOTICE\s*[-–]\s*RESUMPTION OF TRADING"
        action = r"will be resumed at 9:00\s*a\.m\."
        zh = r"上午九時正(?:起)?恢復買賣"
    if english and not (re.search(en, text, re.I) and re.search(action, text, re.I)):
        return None
    if not english and not re.search(zh, text):
        return None
    dates = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", text)
    if len(set(dates)) != 1:
        return None
    try:
        return datetime.strptime(dates[0], "%d/%m/%Y").date()
    except ValueError:
        return None


class EvidenceLookup:
    """Per-scan request budget, rate limit and positive/negative memory cache."""
    def __init__(self, discover, *, get=requests.get, sleep=time.sleep,
                 clock=time.monotonic, max_symbols=3, max_requests=6):
        self.discover = discover
        self.get = get
        self.sleep = sleep
        self.clock = clock
        self.max_symbols = max_symbols
        self.remaining = max_requests
        self.symbols = set()
        self.cache = {}
        self.last_request = None
        self.blocked = False

    def _fetch(self, url):
        if self.blocked or self.remaining <= 0 or not official_url(url):
            return None
        if self.last_request is not None:
            self.sleep(max(0, 3 - (self.clock() - self.last_request)))
        self.remaining -= 1
        self.last_request = self.clock()
        try:
            with self.get(url, timeout=(4, 8), allow_redirects=False, stream=True) as response:
                if response.status_code == 429:
                    self.blocked = True
                if response.status_code != 200:
                    return None
                if "text/html" not in response.headers.get("Content-Type", "").lower():
                    return None
                raw = bytearray()
                for chunk in response.iter_content(8192):
                    raw.extend(chunk)
                    if len(raw) > _MAX_BYTES:
                        return None
                return bytes(raw).decode(response.encoding or "utf-8", errors="strict")
        except (requests.RequestException, UnicodeError, ValueError, LookupError):
            return None

    def lookup(self, ticker, day):
        key = (ticker, day)
        if key in self.cache:
            return deepcopy(self.cache[key])
        if self.blocked or not re.fullmatch(r"\d{4}\.HK", ticker):
            return None
        if ticker not in self.symbols and len(self.symbols) >= self.max_symbols:
            return None
        self.symbols.add(ticker)
        self.cache[key] = None
        try:
            target = date.fromisoformat(day)
            halt_url, resume_url = self.discover(ticker, day)
            if halt_url == resume_url or not all(map(official_url, (halt_url, resume_url))):
                return None
            halt_html = self._fetch(halt_url)
            if not halt_html or parse_notice(halt_html, ticker, "halt") != target:
                return None
            resume_html = self._fetch(resume_url)
            resume = parse_notice(resume_html, ticker, "resume") if resume_html else None
            if resume is None or resume <= target:
                return None
            # Exact halt date only: never infer subsequent suspension days.
            self.cache[key] = {
                "halt_date": day, "resume_date": resume.isoformat(),
                "halt_url": halt_url, "resume_url": resume_url,
                "source": "HKEX", "verified": True,
            }
            return deepcopy(self.cache[key])
        except Exception:
            return None
