"""Fail-closed local preflight for HK/US AI submissions.

This checks configuration only. It does not authenticate providers, certify a
free tier, bound provider calls, or guarantee the downstream worker's routing.
Keep submissions disabled until those controls are independently verified.
"""
import os
from pathlib import Path
from src.shortline_ai_readiness import emergency_stop
from src.shortline_ai_credentials import read_pilot_credentials


def provider_preflight(config) -> str | None:
    """Return a stable, secret-free rejection reason, or None."""
    database = getattr(config, "database_path", None)
    path = Path(database).resolve().parent / "shortline_history.sqlite3" if database else None
    if emergency_stop(path):
        return "pilot_emergency_stop"
    if os.environ.get("DSA_PILOT_AI_ENABLED", "").strip().lower() != "true":
        return "pilot_ai_disabled"
    try:
        credentials = read_pilot_credentials(config)
    except ValueError as exc:
        return str(exc)
    if getattr(config, "llm_transport_mode", None) != "litellm":
        return "pilot_provider_config"
    model = "gemini/" + credentials.model
    # Disallow alternative routing layers until reviewed.
    if (getattr(config, "agent_mode", False)
            or getattr(config, "llm_models_source", None) != "legacy_env"
            or getattr(config, "litellm_config_path", None)
            or getattr(config, "litellm_fallback_models", None)):
        return "pilot_provider_config"
    entries = getattr(config, "llm_model_list", None)
    if not isinstance(entries, list) or not entries:
        return "pilot_provider_config"
    for entry in entries:
        if not isinstance(entry, dict):
            return "pilot_provider_config"
        params = entry.get("litellm_params")
        if (not isinstance(params, dict)
                or params.get("model") != model
                or entry.get("model_name") != model
                or params.get("api_base") or params.get("base_url")
                or params.get("custom_llm_provider") not in (None, "gemini")):
            return "pilot_provider_config"
    for field in ("anthropic_api_keys", "openai_api_keys", "deepseek_api_keys",
                  "anspire_api_keys", "bocha_api_keys", "minimax_api_keys",
                  "brave_api_keys", "serpapi_keys"):
        if getattr(config, field, None):
            return "pilot_provider_config"
    # Keep the public gate closed until runtime acceptance is complete.
    return "pilot_runtime_guard_pending"
