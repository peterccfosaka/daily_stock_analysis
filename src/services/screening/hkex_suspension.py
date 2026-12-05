"""Bounded, fail-closed HKEX exchange notice verification.

Only explicitly paired exchange HTML notices can establish suspension.
Discovery is deliberately separate from verification: titles alone are not proof.
"""
import re
import json
import sqlite3
from pathlib import Path
import time
from copy import deepcopy
from datetime import date, datetime, timedelta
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
    if not english and not (re.search(r"交易所通告\s*[-–－]\s*(?:短暫停牌|停牌|恢復買賣|復牌)", text) and re.search(zh, text)):
        return None
    dates = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", text)
    if len(set(dates)) != 1:
        return None
    try:
        return datetime.strptime(dates[0], "%d/%m/%Y").date()
    except ValueError:
        return None


class RequestBudget:
    """Shared per-scan request budget for discovery and verification."""
    def __init__(self, *, max_requests=6, sleep=time.sleep, clock=time.monotonic):
        self.remaining = max_requests
        self.sleep = sleep
        self.clock = clock
        self.last_request = None
        self.blocked = False

    def acquire(self):
        if self.blocked or self.remaining <= 0:
            return False
        if self.last_request is not None:
            delay = max(0, 3 - (self.clock() - self.last_request))
            if delay:
                self.sleep(delay)
        self.remaining -= 1
        self.last_request = self.clock()
        return True

    def observe(self, status):
        if status == 429:
            self.blocked = True


class EvidenceLookup:
    """Per-scan request budget, rate limit and positive/negative memory cache."""
    def __init__(self, discover, *, get=requests.get, sleep=time.sleep,
                 clock=time.monotonic, max_symbols=3, max_requests=6, budget=None):
        self.discover = discover
        self.get = get
        self.max_symbols = max_symbols
        self.budget = budget if budget is not None else RequestBudget(
            max_requests=max_requests, sleep=sleep, clock=clock)
        self.symbols = set()
        self.cache = {}

    def _fetch(self, url):
        if not official_url(url) or not self.budget.acquire():
            return None
        try:
            with self.get(url, timeout=(4, 8), allow_redirects=False, stream=True) as response:
                self.budget.observe(response.status_code)
                if response.status_code != 200:
                    return None
                if "text/html" not in response.headers.get("Content-Type", "").lower():
                    return None
                raw = bytearray()
                for chunk in response.iter_content(8192):
                    raw.extend(chunk)
                    if len(raw) > _MAX_BYTES:
                        return None
                # HKEX HTML can omit a charset; requests then defaults to Latin-1.
                try:
                    return bytes(raw).decode("utf-8-sig", errors="strict")
                except UnicodeDecodeError:
                    encoding = response.encoding
                    if not encoding or encoding.lower() in {"iso-8859-1", "latin-1"}:
                        return None
                    return bytes(raw).decode(encoding, errors="strict")
        except (requests.RequestException, UnicodeError, ValueError, LookupError):
            return None

    def lookup(self, ticker, day):
        key = (ticker, day)
        if key in self.cache:
            return deepcopy(self.cache[key])
        if self.budget.blocked or self.budget.remaining <= 0 or not re.fullmatch(r"\d{4}\.HK", ticker):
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

 
class PersistentEvidence:
    """SQLite cache local to the configured preview data directory.

    Store candidate URLs, not a trusted verified flag. Each new scan
    revalidates original notice bodies before accepting evidence.
    Negative results expire after 15 minutes.
    """
    def __init__(self, path, discover, *, clock=time.time):
        self.path = Path(path)
        self.discover = discover
        self.clock = clock

    def __call__(self, ticker, day):
        from contextlib import closing
        try:
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS evidence_candidates "
                           "(ticker TEXT, day TEXT, created REAL, urls TEXT, "
                           "PRIMARY KEY(ticker, day))")
                row = db.execute("SELECT created, urls FROM evidence_candidates "
                                 "WHERE ticker=? AND day=?", (ticker, day)).fetchone()
                if row:
                    urls = json.loads(row[1])
                    ttl = 86400 if urls else 900
                    if 0 <= self.clock() - row[0] < ttl:
                        if not urls:
                            return None, None
                        if isinstance(urls, list) and len(urls) == 2 and all(map(official_url, urls)):
                            return tuple(urls)
                urls = self.discover(ticker, day)
                urls = list(urls) if urls and len(urls) == 2 and all(map(official_url, urls)) else []
                db.execute("INSERT OR REPLACE INTO evidence_candidates VALUES (?,?,?,?)",
                           (ticker, day, self.clock(), json.dumps(urls)))
                db.execute("DELETE FROM evidence_candidates WHERE created < ?", (self.clock()-86400*30,))
                db.execute("DELETE FROM evidence_candidates WHERE rowid NOT IN "
                           "(SELECT rowid FROM evidence_candidates ORDER BY created DESC LIMIT 1000)")
                return tuple(urls) if urls else (None, None)
        except (sqlite3.Error, ValueError, TypeError, OSError):
            return None, None


class HKEXDiscovery:
    """Experimental official-site title search; candidate links only.

    No stock-ID guess: search exchange notice titles in a short window,
    then require the exact stock code in the returned record. Ambiguity,
    truncation, unexpected schema, or any failure returns no evidence.
    """
    endpoint = "https://www1.hkexnews.hk/search/titleSearchServlet.do"

    def __init__(self, *, get=requests.get, sleep=time.sleep, clock=time.monotonic, budget=None):
        self.get = get
        self.budget = budget if budget is not None else RequestBudget(sleep=sleep, clock=clock)

    def _search(self, ticker, day, kind):
        target = date.fromisoformat(day)
        if not self.budget.acquire():
            return None
        title = "TRADING HALT" if kind == "halt" else "RESUMPTION OF TRADING"
        end = target if kind == "halt" else min(target + timedelta(days=14), date.today())
        params = dict(sortDir=0, sortByOptions="DateTime", category=0,
                      market="SEHK", stockId=-1, documentType=-1,
                      fromDate=target.strftime("%Y%m%d"), toDate=end.strftime("%Y%m%d"),
                      title=title, searchType=0, rowRange=100, lang="EN")
        try:
            with self.get(self.endpoint, params=params, timeout=(4,8),
                          allow_redirects=False, stream=True) as response:
                self.budget.observe(response.status_code)
                if response.status_code != 200:
                    return None
                raw = bytearray()
                for chunk in response.iter_content(8192):
                    raw.extend(chunk)
                    if len(raw) > 512000:
                        return None
            payload = json.loads(raw)
            rows = payload.get("result")
            if isinstance(rows, str):
                rows = json.loads(rows)
            if not isinstance(rows, list) or len(rows) >= 100:
                return None
            code = str(int(ticker[:4])).zfill(5)
            links = set()
            for row in rows:
                if not isinstance(row, dict):
                    continue
                codes = re.split(r"<br\s*/?>", str(row.get("STOCK_CODE", "")), flags=re.I)
                if code not in {item.strip() for item in codes}:
                    continue
                if title not in str(row.get("TITLE", "")).upper():
                    continue
                link = row.get("FILE_LINK")
                if isinstance(link, str) and link.startswith("/listedco/"):
                    link = "https://www1.hkexnews.hk" + link
                if official_url(link):
                    links.add(link)
            return next(iter(links)) if len(links) == 1 else None
        except (requests.RequestException, ValueError, TypeError, AttributeError, OSError):
            return None

    def __call__(self, ticker, day):
        if not re.fullmatch(r"\d{4}\.HK", ticker):
            return None, None
        halt = self._search(ticker, day, "halt")
        if not halt:
            return None, None
        return halt, self._search(ticker, day, "resume")


def build_lookup(database_path):
    """Opt-in experimental discovery; never an input to frozen strategy."""
    import os
    if os.environ.get("DSA_HKEX_DISCOVERY_ENABLED", "").lower() != "true":
        return None
    path = Path(database_path).resolve().parent / "hkex_suspension_cache.sqlite3"
    budget = RequestBudget()
    discovery = HKEXDiscovery(budget=budget)
    return EvidenceLookup(PersistentEvidence(path, discovery), budget=budget).lookup
