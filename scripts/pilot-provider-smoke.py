#!/usr/bin/env python3
"""Explicit one-shot provider connectivity probe; NOT a deployment approval."""
import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.shortline_ai_credentials import valid_key, valid_model
from src.shortline_ai_readiness import emergency_stop
from src.shortline_provider_http import search_news, generate_report, ProviderError


def probe(path, gemini_key, tavily_key, model, confirmed=False):
    if confirmed is not True:
        raise ValueError("free_tier_confirmation_required")
    if not valid_key(gemini_key) or not valid_key(tavily_key) or not valid_model(model):
        raise ValueError("invalid_probe_configuration")
    if path.name != "shortline_history.sqlite3" or path.is_symlink() or not path.is_file():
        raise ValueError("existing_isolated_history_db_required")
    if emergency_stop(path):
        raise ValueError("pilot_emergency_stop")
    # Refuse accidental repeated probes in the same database, even after failure.
    with closing(sqlite3.connect(path,timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS pilot_provider_probe (id INTEGER PRIMARY KEY CHECK(id=1))")
        if db.execute("INSERT OR IGNORE INTO pilot_provider_probe VALUES (1)").rowcount != 1:
            raise ValueError("probe_already_attempted")
    result={"tavily":"not_attempted","gemini":"not_attempted","billing_verified":False,
            "runtime_approved":False,"deep_analysis_verified":False}
    try:
        news=search_news(path,tavily_key,"Tencent company news")
        result["tavily"]="response_valid" if isinstance(news.get("results"),list) else "response_invalid"
    except ProviderError:
        result["tavily"]="unavailable"
    try:
        raw=generate_report(path,gemini_key,model,'Return exactly this JSON object without commentary: {"observations":["research_limitations"]}')
        from src.shortline_ai_report import validate_model_response
        validate_model_response(raw,{"allowed_observations":["research_limitations"]})
        result["gemini"]="response_valid"
    except (ProviderError,ValueError):
        result["gemini"]="unavailable_or_invalid"
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database",type=Path,required=True)
    parser.add_argument("--model",required=True)
    parser.add_argument("--confirm-free-tier",action="store_true")
    args=parser.parse_args()
    # Credentials are read only from the environment, not CLI or logs.
    try:
        result=probe(args.database,os.getenv("PILOT_SMOKE_GEMINI_KEY"),
                     os.getenv("PILOT_SMOKE_TAVILY_KEY"),args.model,args.confirm_free_tier)
    except Exception:
        print("PROVIDER_PROBE_REFUSED_OR_FAILED")
        return 1
    print(json.dumps(result))
    return 0 if result["tavily"]==result["gemini"]=="response_valid" else 1


if __name__=="__main__":
    raise SystemExit(main())
