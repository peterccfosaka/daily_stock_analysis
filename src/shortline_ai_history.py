"""Read-only projection of saved pilot AI reports; never dispatches a job."""
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from src.shortline_ai_report import METRICS, STRATEGIES, LIMITATIONS
from src.shortline_news_quality import _source
from src.shortline_news_cues import TOPICS
from src.shortline_research_interpretation import interpret_metrics

MAX_PAYLOAD = 65536
OBSERVATIONS = {"research_limitations", "ma_bullish_order",
                "volume_below_prior20", "atr_risk_available"}


def _project(raw, run_id, symbol):
    if not isinstance(raw, str) or len(raw) > MAX_PAYLOAD:
        raise ValueError("invalid payload")
    r = json.loads(raw)
    if (r["schema"] != 1 or r["run_id"] != run_id or r["symbol"] != symbol
            or r["market"] not in ("hk", "us")
            or r["research_only"] is not True
            or r["trade_instruction"] is not False or r["signal_promotion"] is not False
            or r["status"] not in ("model_validated", "deterministic_fallback")
            or r["strategy"] not in STRATEGIES
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["bar_date"])):
        raise ValueError("invalid report")
    metrics = {k:r["metrics"][k] for k in METRICS}
    if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v))
           for v in metrics.values()):
        raise ValueError("invalid metrics")
    observations = r["observations"]
    if not isinstance(observations,list) or not observations or len(observations)>4 or any(
            not isinstance(v,str) or v not in OBSERVATIONS for v in observations):
        raise ValueError("invalid observations")
    evidence = []
    if not isinstance(r["evidence"],list) or len(r["evidence"])>5:
        raise ValueError("invalid evidence")
    for i,e in enumerate(r["evidence"],1):
        source = _source(e["url"])
        if (not source or e["id"] != f"N{i}" or e["domain"] != source[1]
                or e["source_class"] != source[2]
                or e["verification"] != "provider_reported_metadata_only"
                or not isinstance(e["title"],str) or not 0<len(e["title"])<=300
                or not isinstance(e["reported_published_at"],str)
                or len(e["reported_published_at"])>40):
            raise ValueError("invalid evidence")
        evidence.append({k:e[k] for k in ("id","title","domain","source_class",
                         "reported_published_at","verification")}|{"url":source[0]})
    news = r["news_status"]
    if news not in ("metadata_available","no_acceptable_news","invalid_response","provider_unavailable"):
        raise ValueError("invalid news state")
    if bool(evidence) != (news=="metadata_available"):
        raise ValueError("inconsistent news state")
    providers = r["provider_status"]
    if providers["tavily"] not in ("metadata_available","no_acceptable_news","invalid_response","unavailable") or providers["gemini"] not in (
            "validated","output_rejected","unavailable","skipped_insufficient_news"):
        raise ValueError("invalid provider state")
    cues = r.get("news_cues", [])
    focus = r.get("news_focus", [])
    allowed_states = {"insufficient_excerpt","ambiguous_language","mixed_language",
                      "potential_positive_language","potential_negative_language","no_directional_cue"}
    if not isinstance(cues,list) or len(cues)>len(evidence):
        raise ValueError("invalid cues")
    projected_cues = []
    ids = set()
    for cue in cues:
        eid = cue["evidence_id"]
        topics = cue["topics"]
        if (eid not in {e["id"] for e in evidence} or eid in ids
                or not isinstance(topics,list) or len(topics)>len(TOPICS)
                or any(not isinstance(t,str) or t not in TOPICS for t in topics)
                or len(set(topics))!=len(topics)
                or cue["cue"] not in allowed_states
                or cue["verification"]!="unverified_lexical_cue"
                or cue["issuer_impact"]!="not_established"):
            raise ValueError("invalid cue")
        ids.add(eid)
        projected_cues.append({k:cue[k] for k in ("evidence_id","topics","cue","verification","issuer_impact")})
    eligible = {c["evidence_id"] for c in projected_cues if c["topics"]}
    if (not isinstance(focus,list) or len(focus)>len(eligible)
            or any(not isinstance(v,str) or v not in eligible for v in focus)
            or len(set(focus))!=len(focus)
            or (focus and r["status"]!="model_validated")):
        raise ValueError("invalid focus")
    return {k:r[k] for k in ("status","market","bar_date","strategy")}|{
        "metrics":metrics,"observations":observations,"evidence":evidence,
        "interpretation":interpret_metrics(metrics),"news_cues":projected_cues,"news_focus":focus,
        "news_fact_check":"not_independently_verified",
        "news_status":news,"provider_status":{k:providers[k] for k in ("gemini","tavily")},
        "limitations":list(LIMITATIONS),"research_only":True,
        "trade_instruction":False,"signal_promotion":False}


def list_saved_research(path: Path):
    """At most 30 records, no DB creation/migration or provider calls."""
    if path.is_symlink():
        raise ValueError("unsafe pilot database")
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError("unsafe pilot database")
    with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_ai_research'").fetchone():
            return []
        rows=db.execute("SELECT run_id,symbol,created,status,CASE WHEN length(payload)<=? THEN payload END "
                        "FROM pilot_ai_research ORDER BY created DESC,run_id,symbol LIMIT 30",(MAX_PAYLOAD,)).fetchall()
    results=[]
    for run_id,symbol,created,status,raw in rows:
        if (not isinstance(run_id,str) or not re.fullmatch(r"[0-9a-f]{32}",run_id)
                or not isinstance(symbol,str) or not re.fullmatch(r"(?:[0-9]{4}\.HK|[A-Z]{1,5}(?:-[A-Z])?)",symbol)
                or type(created) not in (int,float) or not math.isfinite(created)):
            continue
        item={"run_id":run_id,"symbol":symbol,"created_at":created,"status":status,
              "report":None,"read_only":True}
        if status=="complete":
            try:
                item["report"]=_project(raw,run_id,symbol)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                item["status"]="invalid_report"
        elif status not in ("running","failed"):
            item["status"]="invalid_report"
        results.append(item)
    return results
