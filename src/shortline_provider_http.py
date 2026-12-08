"""Isolated pilot HTTP transport for the research worker.

One reservation per HTTPS POST; no redirects, retries, proxy environment,
or cross-provider fallback. Do not expose this as a generic HTTP endpoint.
"""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter

from src.shortline_ai_readiness import emergency_stop
from src.shortline_ai_credentials import valid_key, valid_model
from src.shortline_provider_budget import reserve_provider_call, record_provider_status

MAX_RESPONSE = 2 * 1024 * 1024
MAX_INPUT = 32 * 1024


class ProviderError(RuntimeError):
    """Stable, secret-free error code."""


def _post(db_path: Path, provider: str, url: str, key: str, payload: dict) -> dict:
    if emergency_stop(db_path):
        raise ProviderError("pilot_emergency_stop")
    if not valid_key(key):
        raise ProviderError("invalid_credential")
    prefix = "https://generativelanguage.googleapis.com/v1beta/models/"
    suffix = ":generateContent"
    approved = (provider == "tavily" and url == "https://api.tavily.com/search") or (
        provider == "gemini" and url.startswith(prefix) and url.endswith(suffix)
        and valid_model(url[len(prefix):-len(suffix)]))
    if not approved:
        raise ProviderError("invalid_provider_endpoint")
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_INPUT:
        raise ProviderError("request_too_large")
    with closing(sqlite3.connect(db_path, timeout=10)) as db:
        if not reserve_provider_call(db, provider, time.time()):
            raise ProviderError("provider_budget_blocked")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if provider == "gemini":
        headers["x-goog-api-key"] = key
    else:
        headers["Authorization"] = "Bearer " + key
    try:
        with requests.Session() as session:
            session.trust_env = False
            session.mount("https://", HTTPAdapter(max_retries=0))
            if emergency_stop(db_path):
                raise ProviderError("pilot_emergency_stop")
            with session.post(url, data=raw, headers=headers, timeout=(5, 30),
                              allow_redirects=False, stream=True, verify=True) as response:
                status = response.status_code
                with closing(sqlite3.connect(db_path, timeout=10)) as db:
                    record_provider_status(db, provider, time.time(), status)
                if status != 200:
                    raise ProviderError("provider_http_" + str(status))
                data = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE:
                        raise ProviderError("response_too_large")
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise ProviderError("invalid_provider_response")
                return result
    except (requests.RequestException, ValueError, UnicodeError):
        raise ProviderError("provider_transport_or_json_error") from None


def search_news(db_path: Path, key: str, query: str) -> dict:
    if not isinstance(query, str) or not query.strip() or len(query) > 400:
        raise ProviderError("invalid_query")
    return _post(db_path, "tavily", "https://api.tavily.com/search", key,
                 {"query": query, "search_depth": "basic", "auto_parameters": False, "topic": "news",
                  "days": 7, "max_results": 5, "include_answer": False,
                  "include_raw_content": False, "include_images": False})


def generate_report(db_path: Path, key: str, model: str, prompt: str) -> dict:
    if not valid_model(model):
        raise ProviderError("invalid_model")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ProviderError("invalid_prompt")
    return _post(db_path, "gemini",
                 "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent",
                 key, {"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"maxOutputTokens": 2048}})
