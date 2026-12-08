"""Local pilot credential validation only; never authenticates or sends requests."""
import re
from dataclasses import dataclass, field


def valid_key(value):
    # Conservative opaque-token syntax, not a vendor authenticity check.
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value) is not None


def valid_model(value):
    return isinstance(value, str) and re.fullmatch(r"gemini-[A-Za-z0-9._-]{1,100}", value) is not None


@dataclass(frozen=True)
class PilotCredentials:
    gemini_key: str = field(repr=False)
    tavily_key: str = field(repr=False)
    model: str = field(repr=False)


def _single_key(config, field_name, missing_code):
    keys = getattr(config, field_name, None)
    if keys is None or keys == [] or keys == ():
        raise ValueError(missing_code)
    if not isinstance(keys, (list, tuple)) or len(keys) != 1 or not valid_key(keys[0]):
        raise ValueError("pilot_credential_config")
    return keys[0]


def read_pilot_credentials(config):
    """Exactly one explicit key per provider. No rotation, trimming or fallback."""
    gemini = _single_key(config, "gemini_api_keys", "pilot_gemini_missing")
    tavily = _single_key(config, "tavily_api_keys", "pilot_tavily_missing")
    model = getattr(config, "litellm_model", None)
    if not isinstance(model, str) or not model.startswith("gemini/") or not valid_model(model[7:]):
        raise ValueError("pilot_provider_config")
    return PilotCredentials(gemini, tavily, model[7:])
