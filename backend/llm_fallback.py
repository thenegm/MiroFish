"""
Optional chain of fallback LLM models on the same account.

Settings (read from the environment / project .env):
    LLM_FALLBACK_MODELS  Models to try, in order, when LLM_MODEL_NAME is
                         unavailable (default empty = off). Each may end in
                         @N, its calls per minute for simulated agents:
                         model-a@5,model-b@15

A model whose daily quota is used up, or that the account cannot use, is
skipped for an hour. For a per-minute limit, a provider overload or a timeout,
only the affected call moves on to the next model.
"""

import logging
import os
import time
from typing import Dict, List, NamedTuple, Optional

import openai

RECHECK_SECONDS = 3600

logger = logging.getLogger(__name__)
_skip_until: Dict[str, float] = {}


class Fallback(NamedTuple):
    name: str
    requests_per_minute: Optional[int]


def fallbacks_for(model: Optional[str]) -> List[Fallback]:
    """Return the fallback chain for model; empty unless it is LLM_MODEL_NAME."""
    main = os.environ.get("LLM_MODEL_NAME", "").strip()
    if not model or str(model) != main:
        return []

    chain: List[Fallback] = []
    for entry in os.environ.get("LLM_FALLBACK_MODELS", "").split(","):
        name, _, pace = (part.strip() for part in entry.partition("@"))
        if not name and not pace:
            continue
        if not name or ("@" in entry and not (pace.isdecimal() and int(pace) > 0)):
            raise ValueError(
                f"LLM_FALLBACK_MODELS entry {entry.strip()!r} must look like model or model@5"
            )
        if name != main and name not in [item.name for item in chain]:
            chain.append(Fallback(name, int(pace) if pace else None))
    return chain


def is_skipped(model: str) -> bool:
    return time.monotonic() < _skip_until.get(str(model), float("-inf"))


def should_fall_back(model: str, error: Exception) -> bool:
    """Decide whether to try the next model; remembers models to skip."""
    if isinstance(error, openai.RateLimitError):
        # Gemini names the quota, e.g. GenerateRequestsPerDayPerProjectPerModel
        if "perday" in f"{error} {error.body}".lower():
            _skip(model, "its daily quota is used up")
        return True
    if isinstance(error, openai.NotFoundError):
        _skip(model, "the provider does not offer it to this account")
        return True
    return isinstance(error, (openai.InternalServerError, openai.APITimeoutError))


def _skip(model: str, reason: str) -> None:
    _skip_until[str(model)] = time.monotonic() + RECHECK_SECONDS
    logger.warning("Skipping LLM model %s for an hour: %s", model, reason)
