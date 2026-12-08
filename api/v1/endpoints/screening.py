# -*- coding: utf-8 -*-
"""Stock screening routes."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from api.deps import get_config_dep, get_database_manager, get_system_config_service
from api.v1.errors import api_error
from src.config import Config
from src.services.screening.config import Config as ScreeningRuntimeConfig
from src.services.screening.filter import check_hard_filters, validate_check_snapshot
from src.services.screening.strategy import load_all_strategies
from src.services.screening_service import ScreeningService, _ensure_screening_enabled
from src.services.system_config_service import ConfigConflictError, SystemConfigService
from src.services.task_queue import TaskStatus as QueueTaskStatus
from src.services.task_queue import get_task_queue
from src.storage import DatabaseManager

router = APIRouter()


class ScreeningScreenRequest(BaseModel):
    market: str = Field("cn", min_length=1, max_length=16)
    strategy: str = Field("dual_low", min_length=1, max_length=64)
    max_results: int = Field(20, ge=1, le=100)
    variant_seed: str = Field("", max_length=128)


class ScreeningCheckRequest(BaseModel):
    market: Literal["cn", "us"] = "cn"
    strategy: str = Field("dual_low", min_length=1, max_length=64)
    snapshot: Dict[str, Any] = Field(description="One supplied row; no live data is fetched")

    @field_validator("snapshot", mode="before")
    @classmethod
    def validate_snapshot(cls, value: Any) -> Dict[str, Any]:
        try:
            return validate_check_snapshot(value)
        except ValueError as exc:
            raise api_error(422, "screening_invalid_snapshot", str(exc)) from exc


class ScreeningConditionCheck(BaseModel):
    filter: str
    field: str
    source_field: Optional[str]
    threshold: Any
    current_value: Any
    status: Literal["pass", "fail", "missing"]
    passed: Optional[bool]
    missing_reason: Optional[str]


class ScreeningCheckResponse(BaseModel):
    strategy: str
    strategy_version: str
    market: Literal["cn", "us"]
    provenance: Literal["supplied_snapshot"] = "supplied_snapshot"
    passed: bool
    checks: List[ScreeningConditionCheck]


class ScreeningStrategyResponse(BaseModel):
    id: str
    name: str = ""
    title: str = ""
    description: str = ""
    category: str = ""
    tag: str = ""
    tags: List[str] = Field(default_factory=list)
    market_scope: List[str] = Field(default_factory=list)
    market: str = ""
    analysis_skills: List[str] = Field(default_factory=list)
    requires_daily_features: bool = False
    active_filters: List[str] = Field(default_factory=list)
    factor_weights: Dict[str, float] = Field(default_factory=dict)
    style: Dict[str, Any] = Field(default_factory=dict)


class ScreeningScreenAccepted(BaseModel):
    task_id: str
    trace_id: str
    status: str = "pending"
    message: str
    strategy: str
    market: str
    max_results: int


class ScreeningScreenTaskStatus(BaseModel):
    task_id: str
    trace_id: Optional[str] = None
    status: str
    progress: int = 0
    message: Optional[str] = None
    error: Optional[str] = None
    result: Optional[Dict[str, Any]] = None


def _service(config: Config, db_manager: Any = None) -> ScreeningService:
    usable_db = db_manager if callable(getattr(db_manager, "save_screening_run", None)) else None
    return ScreeningService(config=config, db_manager=usable_db)


def _screening_task_not_found(task_id: str) -> HTTPException:
    return api_error(
        404,
        "screening_screen_task_not_found",
        f"选股任务 {task_id} 不存在或已过期",
    )


@router.get("/status")
def screening_status(config: Config = Depends(get_config_dep)) -> Dict[str, Any]:
    return _service(config).status()


@router.get("/strategies")
def screening_strategies(
    request: Request,
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    return _service(config).strategies()


@router.get("/hotspots")
def screening_hotspots(
    provider: str = Query("", max_length=32),
    top: int = Query(12, ge=1, le=50),
    refresh: bool = Query(False),
    include_details: bool = Query(False),
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    refresh_value = refresh if isinstance(refresh, bool) else bool(getattr(refresh, "default", False))
    include_details_value = (
        include_details
        if isinstance(include_details, bool)
        else bool(getattr(include_details, "default", False))
    )
    return _service(config).hotspots(
        provider=provider,
        top=top,
        refresh=refresh_value,
        include_details=include_details_value,
    )


@router.get("/hotspots/{topic:path}")
def screening_hotspot_detail(
    topic: str,
    provider: str = Query("", max_length=32),
    refresh: bool = Query(False),
    include_search: bool = Query(False),
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    refresh_value = refresh if isinstance(refresh, bool) else bool(getattr(refresh, "default", False))
    include_search_value = (
        include_search
        if isinstance(include_search, bool)
        else bool(getattr(include_search, "default", False))
    )
    return _service(config).hotspot_detail(
        topic=topic,
        provider=provider,
        refresh=refresh_value,
        include_search=include_search_value,
    )


@router.post("/screen/check", response_model=ScreeningCheckResponse)
def screening_check(
    request: ScreeningCheckRequest,
    config: Config = Depends(get_config_dep),
) -> ScreeningCheckResponse:
    """Check supplied values against all strategy hard filters, without fetching."""
    _ensure_screening_enabled(config)
    strategies = load_all_strategies(ScreeningRuntimeConfig.from_env().strategies_dir)
    # Lookup catalog IDs only; never interpolate caller input into a file path.
    strategy = strategies.get(request.strategy)
    if strategy is None:
        raise api_error(422, "screening_invalid_strategy", "Unknown or disabled screening strategy.")
    if request.market not in strategy.screening.market_scope:
        raise api_error(422, "screening_invalid_market", "Strategy does not support this market.")
    checks = check_hard_filters(request.snapshot, strategy.screening.hard_filters)
    return ScreeningCheckResponse(
        strategy=strategy.name,
        strategy_version=strategy.version,
        market=request.market,
        passed=all(item["passed"] is True for item in checks),
        checks=checks,
    )


@router.post("/screen/tasks", status_code=202, response_model=ScreeningScreenAccepted)
def screening_start_screen_task(
    request: ScreeningScreenRequest,
    http_request: Request,
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> ScreeningScreenAccepted:
    task_id = uuid.uuid4().hex
    task_queue = get_task_queue()

    def run_screen() -> Dict[str, Any]:
        task_queue.update_task_progress(
            task_id,
            20,
            "正在执行选股，外部数据源较慢时会持续后台运行",
        )

        def report_progress(progress: int, message: str) -> None:
            task_queue.update_task_progress(task_id, progress, message)

        result = _service(config, db_manager).screen(
            strategy=request.strategy,
            market=request.market,
            max_results=request.max_results,
            selection_seed=request.variant_seed,
            progress_callback=report_progress,
        )
        task_queue.update_task_progress(
            task_id,
            98,
            f"选股已完成，正在整理 {result.get('candidate_count', 0)} 条候选",
        )
        return result

    task = task_queue.submit_background_task(
        run_screen,
        stock_code="screening_screen",
        stock_name=f"{request.strategy} / {request.market}",
        report_type="screening_screen",
        message="选股任务已提交",
        task_id=task_id,
        trace_id=task_id,
    )
    return ScreeningScreenAccepted(
        task_id=task.task_id,
        trace_id=task.trace_id or task.task_id,
        status=task.status.value if isinstance(task.status, QueueTaskStatus) else str(task.status),
        message=task.message or "选股任务已提交",
        strategy=request.strategy,
        market=request.market,
        max_results=request.max_results,
    )


@router.get("/screen/tasks/{task_id}", response_model=ScreeningScreenTaskStatus)
def screening_screen_task_status(task_id: str) -> ScreeningScreenTaskStatus:
    task = get_task_queue().get_task(task_id)
    if task is None or task.report_type != "screening_screen":
        raise _screening_task_not_found(task_id)

    result = task.result if task.status == QueueTaskStatus.COMPLETED and isinstance(task.result, dict) else None
    return ScreeningScreenTaskStatus(
        task_id=task.task_id,
        trace_id=task.trace_id or task.task_id,
        status=task.status.value if isinstance(task.status, QueueTaskStatus) else str(task.status),
        progress=task.progress,
        message=task.message,
        error=task.error,
        result=result,
    )


@router.post("/screen")
def screening_screen(
    request: ScreeningScreenRequest,
    http_request: Request,
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> Dict[str, Any]:
    return _service(config, db_manager).screen(
        strategy=request.strategy,
        market=request.market,
        max_results=request.max_results,
        selection_seed=request.variant_seed,
    )


@router.get("/history")
def screening_history(
    limit: int = Query(20, ge=1, le=100),
    strategy: str = Query("", max_length=64),
    market: str = Query("", max_length=16),
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> Dict[str, Any]:
    return _service(config, db_manager).history(
        limit=limit,
        strategy=strategy,
        market=market,
    )


@router.get("/history/{run_id}")
def screening_history_detail(
    run_id: str,
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> Dict[str, Any]:
    return _service(config, db_manager).history_detail(run_id)


@router.get("/source-history")
def screening_source_history(
    limit: int = Query(100, ge=1, le=100),
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> Dict[str, Any]:
    return _service(config, db_manager).source_history(limit=limit)


class ScreeningPromoteRequest(BaseModel):
    top_n: int = Field(10, ge=1, le=30)


class ScreeningAnalyzeTopRequest(BaseModel):
    top_n: int = Field(5, ge=1, le=10)
    report_type: Literal["simple", "detailed", "full", "brief"] = "detailed"


@router.post("/runs/{run_id}/promote-watchlist")
def promote_screening_run_to_watchlist(
    run_id: str,
    request: Optional[ScreeningPromoteRequest] = None,
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
    config_service: SystemConfigService = Depends(get_system_config_service),
) -> Dict[str, Any]:
    from src.services.screening_funnel_service import promote_screening_to_watchlist

    _ensure_screening_enabled(config)
    req = request or ScreeningPromoteRequest()
    try:
        return promote_screening_to_watchlist(
            run_id, top_n=req.top_n, db_manager=db_manager, config_service=config_service,
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise api_error(404, "screening_run_not_found", str(exc)) from exc
    except ConfigConflictError as exc:
        raise api_error(409, "config_conflict", str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": "screening_promote_failed", "message": str(exc)},
        ) from exc


@router.post("/runs/{run_id}/analyze-top")
def analyze_screening_run_top(
    run_id: str,
    request: Optional[ScreeningAnalyzeTopRequest] = None,
    config: Config = Depends(get_config_dep),
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> Dict[str, Any]:
    from src.services.screening_funnel_service import analyze_screening_candidates

    _ensure_screening_enabled(config)
    req = request or ScreeningAnalyzeTopRequest()
    try:
        return analyze_screening_candidates(
            run_id,
            top_n=req.top_n,
            report_type=req.report_type,
            db_manager=db_manager,
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise api_error(404, "screening_run_not_found", str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": "screening_analyze_failed", "message": str(exc)},
        ) from exc


# HK/US pilot: isolated from the original A-share registry and database tables.
from threading import Lock
from pathlib import Path
import json
import sqlite3
import time

_pilot_lock = Lock()
_pilot_task = None
_pilot_analysis = None
_ACTIVE = (QueueTaskStatus.PENDING, QueueTaskStatus.PROCESSING, QueueTaskStatus.CANCEL_REQUESTED)


def _pilot_db(config):
    path = Path(config.database_path).resolve().parent / "shortline_history.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created REAL, market TEXT, mode TEXT, lim INTEGER, payload TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS usage (created REAL)")
    return db


class PilotRequest(BaseModel):
    market: Literal["hk", "us"] = "hk"
    mode: Literal["auto", "pullback", "breakout", "recovery"] = "auto"
    limit: int = Field(5, ge=1, le=10)


class PilotAnalysisRequest(BaseModel):
    symbol: str = Field(max_length=20)
    run_id: str = Field(max_length=64)


@router.post("/pilot/run", status_code=202)
def pilot_start(request: PilotRequest, config: Config = Depends(get_config_dep)):
    _ensure_screening_enabled(config)
    from tools.shortline.hk_us_pullback import POOLS, scan, PRIMARY, BREAKOUT, RECOVERY
    from src.shortline_data_guard import expected_session, guarded_download, verified, finalize_report
    from contextlib import closing
    global _pilot_task
    queue = get_task_queue()
    with _pilot_lock:
        with closing(_pilot_db(config)) as db:
            row = db.execute("SELECT payload FROM runs WHERE market=? AND mode=? AND lim=? AND created>? ORDER BY created DESC LIMIT 1",
                             (request.market, request.mode, request.limit, time.time()-900)).fetchone()
            if row:
                cached = json.loads(row[0])
                if verified(cached, expected_session(request.market)):
                    return {"result": cached, "cached": True}
        active = queue.get_task(_pilot_task) if _pilot_task else None
        if active and active.status in _ACTIVE:
            raise api_error(409, "pilot_busy", "A HK/US scan is already active.")
        run_id = uuid.uuid4().hex
        def run():
            mode = {"auto": None, "pullback": PRIMARY, "breakout": BREAKOUT, "recovery": RECOVERY}[request.mode]
            import yfinance as yf
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            expected = expected_session(request.market, now)
            from src.services.screening.data_quality import compare_hk_repair_reference
            recovery = []
            evidence_lookup = None
            if request.market == "hk":
                from src.services.screening.hkex_suspension import build_lookup
                evidence_lookup = build_lookup(config.database_path)
            def individual(ticker, repair=False):
                return yf.Ticker(ticker).history(period="3mo", interval="1d",
                    auto_adjust=False, repair=repair, prepost=False, timeout=15)
            result = scan(request.market, POOLS[request.market], request.limit, strategy=mode,
                          now=now, downloader=guarded_download(request.market, expected, yf.download,
                              individual=individual, repair=lambda ticker: individual(ticker, True),
                              audit=recovery, crosscheck=compare_hk_repair_reference,
                              evidence_lookup=evidence_lookup))
            result.update(run_id=run_id, mode=request.mode, created_at=time.time(),
                          data_recovery=recovery)
            if request.market == "hk":
                confirmed = {row["symbol"] for row in recovery
                             if row.get("status") == "Confirmed Suspension"
                             and row.get("data_integrity") is True
                             and row.get("strategy_eligible") is False}
                count = result["valid_data_count"]
                total = result["universe_size"]
                result.update(data_integrity_count=min(total, count + len(confirmed)),
                              strategy_eligible_count=count)
            previous = None
            with closing(_pilot_db(config)) as db:
                for (payload,) in db.execute(
                    "SELECT payload FROM runs WHERE market=? AND mode=? AND lim=? ORDER BY created DESC",
                    (request.market, request.mode, request.limit),
                ):
                    try:
                        candidate = json.loads(payload)
                        if verified(candidate, candidate.get("data_session_date")):
                            previous = candidate
                            break
                    except (ValueError, TypeError, AttributeError):
                        continue
            result = finalize_report(result, expected, previous)
            with closing(_pilot_db(config)) as db, db:
                db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)", (run_id, result["created_at"], request.market, request.mode, request.limit, json.dumps(result, allow_nan=False)))
                db.execute("DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY created DESC LIMIT 100)")
            return result
        task = queue.submit_background_task(run, stock_code="shortline_pilot", stock_name="HK/US screening", report_type="shortline_pilot", task_id=run_id)
        _pilot_task = task.task_id
        return {"task_id": task.task_id}


@router.get("/pilot/tasks/{task_id}")
def pilot_status(task_id: str, config: Config = Depends(get_config_dep)):
    _ensure_screening_enabled(config)
    task = get_task_queue().get_task(task_id)
    if task is None or task.report_type != "shortline_pilot":
        raise api_error(404, "pilot_not_found", "Task expired; check history.")
    return {"status": task.status.value, "progress": task.progress, "result": task.result,
            "error": "Scan failed; inspect server logs." if task.error else None}


@router.get("/pilot/references")
def pilot_references(symbol: str = Query(..., min_length=1, max_length=15),
                     exchange: Literal["nasdaq", "nyse"] = Query(...),
                     config: Config = Depends(get_config_dep)):
    _ensure_screening_enabled(config)
    from src.shortline_references import reference_quotes
    try:
        return reference_quotes(symbol, exchange)
    except ValueError:
        raise api_error(422, "pilot_reference_symbol", "Unsupported instrument.")
    except RuntimeError:
        raise api_error(429, "pilot_reference_limit", "Reference lookup busy or cooling down.")


@router.get("/pilot/history")
def pilot_history(config: Config = Depends(get_config_dep)):
    _ensure_screening_enabled(config)
    from contextlib import closing
    with closing(_pilot_db(config)) as db:
        return [json.loads(row[0]) for row in db.execute("SELECT payload FROM runs ORDER BY created DESC LIMIT 30")]


@router.get("/pilot/ai-readiness")
def pilot_ai_readiness(config: Config = Depends(get_config_dep)):
    """Readiness and local reservation counts only, never authenticate providers."""
    _ensure_screening_enabled(config)
    from src.shortline_ai_preflight import provider_preflight
    from src.shortline_ai_readiness import budget_snapshot
    path = Path(config.database_path).resolve().parent / "shortline_history.sqlite3"
    reason = provider_preflight(config)
    try:
        budgets = budget_snapshot(path)
    except (sqlite3.Error, OSError, ValueError):
        budgets = {"available": False}
    return {"enabled": False, "reason": reason or "pilot_runtime_guard_pending",
            "budgets": budgets, "billing_verified": False, "read_only": True}


@router.get("/pilot/ai-history")
def pilot_ai_history(config: Config = Depends(get_config_dep)):
    """Read saved research only; no migrations, model calls or signal changes."""
    _ensure_screening_enabled(config)
    from src.shortline_ai_history import list_saved_research
    path = Path(config.database_path).resolve().parent / "shortline_history.sqlite3"
    try:
        return list_saved_research(path)
    except (sqlite3.Error, OSError, ValueError):
        raise api_error(503, "pilot_ai_history_unavailable", "Saved AI research is unavailable.")


@router.post("/pilot/analyze", status_code=202)
def pilot_analyze(request: PilotAnalysisRequest, config: Config = Depends(get_config_dep)):
    _ensure_screening_enabled(config)
    from contextlib import closing
    global _pilot_analysis
    queue = get_task_queue()
    with _pilot_lock, closing(_pilot_db(config)) as db, db:
        row = db.execute("SELECT payload FROM runs WHERE id=?", (request.run_id,)).fetchone()
        if not row:
            raise api_error(404, "pilot_not_found", "Run not found.")
        report = json.loads(row[0])
        from src.shortline_data_guard import expected_session, verified
        if not verified(report, expected_session(report["market"])):
            raise api_error(409, "pilot_data_unverified", "Data is stale or unverified. Run a fresh scan before analysis.")
        if not any(x["symbol"] == request.symbol for x in report["candidates"]):
            raise api_error(422, "pilot_not_qualified", "Only qualified candidates can use this analysis entry.")
        active = queue.get_task(_pilot_analysis) if _pilot_analysis else None
        if active and active.status in _ACTIVE:
            raise api_error(409, "pilot_busy", "One analysis is already running.")
        from src.shortline_ai_preflight import provider_preflight
        blocked = provider_preflight(config)
        if blocked is not None:
            raise api_error(503, blocked, "Pilot AI analysis is unavailable until provider and runtime safety checks pass.")
        # The independent store owns the atomic submission reservation and
        # duplicate claim. Never reserve here or route to the shared analyzer.
        from src.shortline_ai_store import run_saved_research
        from src.shortline_issuer_aliases import ISSUERS
        if request.symbol not in ISSUERS:
            raise api_error(422, "pilot_issuer_unavailable", "Issuer research mapping unavailable.")
        path = Path(config.database_path).resolve().parent / "shortline_history.sqlite3"
        from src.shortline_ai_credentials import read_pilot_credentials
        try:
            credentials = read_pilot_credentials(config)
        except ValueError:
            raise api_error(503, "pilot_credential_config", "Invalid pilot credential configuration.") from None
        run_id, symbol = request.run_id, request.symbol

        def research_task():
            # Keep the gate at execution as well as submission. Public dispatch
            # stays disabled until explicit runtime acceptance is implemented.
            try:
                current = get_config_dep()
                if provider_preflight(current) is not None:
                    raise RuntimeError("pilot_ai_disabled")
                if (read_pilot_credentials(current) != credentials
                        or Path(current.database_path).resolve().parent / "shortline_history.sqlite3" != path):
                    raise RuntimeError("pilot_configuration_changed")
                result = run_saved_research(path,run_id,symbol,
                    gemini_key=credentials.gemini_key,tavily_key=credentials.tavily_key,
                    model=credentials.model)
                # Shared task events carry only a pointer, never provider data.
                return {"run_id":run_id,"symbol":symbol,"status":result["status"]}
            except ValueError as exc:
                # Expose only known local rejection codes, never provider text.
                code = str(exc)
                if code in ("research_already_claimed", "research_provider_budget_blocked",
                            "research_submission_budget_blocked"):
                    raise RuntimeError(code) from None
                raise RuntimeError("pilot_research_failed") from None
            except Exception:
                raise RuntimeError("pilot_research_failed") from None

        try:
            task = queue.submit_background_task(research_task, stock_code=symbol,
                stock_name=symbol, report_type="shortline_ai_research")
        except Exception:
            raise api_error(503, "pilot_dispatch_failed", "Research task could not be queued.") from None
        _pilot_analysis = task.task_id
        return {"task_id": _pilot_analysis, "stock_code": symbol}


@router.get("/pilot/ai-tasks/{task_id}")
def pilot_ai_task_status(task_id: str, config: Config = Depends(get_config_dep)):
    """Project only safe task state; saved reports are read via ai-history."""
    _ensure_screening_enabled(config)
    if len(task_id) > 64:
        raise api_error(404, "pilot_ai_task_not_found", "Research task unavailable; check saved history.")
    task = get_task_queue().get_task(task_id)
    if task is None or task.report_type != "shortline_ai_research":
        raise api_error(404, "pilot_ai_task_not_found", "Research task unavailable; check saved history.")
    state = task.status.value
    outcome = None
    error = None
    if state == "completed":
        result = task.result if isinstance(task.result, dict) else {}
        outcome = result.get("status")
        if outcome not in ("model_validated", "deterministic_fallback"):
            state, outcome, error = "failed", None, "pilot_research_failed"
    elif state == "failed":
        error = task.error if task.error in (
            "research_already_claimed", "research_provider_budget_blocked",
            "research_submission_budget_blocked", "pilot_research_failed",
        ) else "pilot_research_failed"
    elif state not in ("pending", "processing", "cancel_requested", "cancelled"):
        state, error = "failed", "pilot_research_failed"
    return {"status": state, "outcome": outcome, "error": error,
            "read_only": True}


@router.get("/pilot/research")
def pilot_research(market: Literal["hk", "us"] = "hk",
                   config: Config = Depends(get_config_dep)):
    """Saved research only; no scan, provider calls, trade or promotion."""
    from datetime import datetime, timezone
    from src.shortline_research_view import dashboard, read_json, fields, METRICS
    from tools.shortline.shortline_holdout_v21 import protocol, assess, START, FIRST_RUN

    _ensure_screening_enabled(config)
    root = Path(__file__).resolve().parents[3] / "reports"
    result = dashboard(root, market)
    today = datetime.now(timezone.utc).date()
    frozen = protocol()
    holdout = {"protocol": frozen, "status": "not_started" if today < START else
               "observing" if today < FIRST_RUN else "awaiting_report",
               "assessment": None, "live_approved": False}
    if today >= FIRST_RUN:
        try:
            saved = read_json(root, f"{market}_holdout_v21.json")
            if saved["protocol"] != frozen:
                raise ValueError("protocol mismatch")
            a = assess(saved["research"], market)
            holdout.update(status=a["status"], assessment={
                "candidate": a["candidate"], "data_issues": a["data_issues"],
                "failed_thresholds": a["failed_thresholds"],
                "baseline_metrics": fields(a["baseline_metrics"], METRICS),
                "candidate_metrics": fields(a["candidate_metrics"], METRICS)})
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, OSError, AttributeError, OverflowError):
            holdout["status"] = "invalid_report"
    result["holdout"] = holdout
    return result
