"""Fail-closed local preflight for HK/US AI submissions.

This checks configuration only. It does not authenticate providers, certify a
free tier, bound provider calls, or guarantee the downstream worker's routing.
Keep submissions disabled until those controls are independently verified.
"""
import os
import re


def provider_preflight(config) -> str | None:
    """Return a stable, secret-free rejection reason, or None."""
    if os.environ.get("DSA_PILOT_AI_ENABLED", "").strip().lower() != "true":
        return "pilot_ai_disabled"
    if not any(isinstance(k, str) and k.strip() for k in getattr(config, "gemini_api_keys", []) or []):
        return "pilot_gemini_missing"
    if not any(isinstance(k, str) and k.strip() for k in getattr(config, "tavily_api_keys", []) or []):
        return "pilot_tavily_missing"
    if getattr(config, "llm_transport_mode", None) != "litellm":
        return "pilot_provider_config"
    model = getattr(config, "litellm_model", "")
    if not isinstance(model, str) or not re.fullmatch(r"gemini/gemini-[a-zA-Z0-9._-]+", model):
        return "pilot_provider_config"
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
    # Configuration alone is insufficient: the shared worker does not yet
    # enforce a pilot-specific provider-call budget or pinned routing.
    return "pilot_runtime_guard_pending"
