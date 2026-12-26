"""
Optional throttling and model fallback for the LLM calls of simulated agents.

Settings (read from the environment / project .env):
    LLM_MAX_CONCURRENCY          Max simultaneous calls per platform (default 30)
    LLM_MAX_REQUESTS_PER_MINUTE  Pace shared by both platforms (default 0 = off)
    LLM_FALLBACK_MODELS          Fallback models and their paces, see llm_fallback.py
"""

import asyncio
import copy
import functools
import os
import time
from typing import Any, Dict, Hashable

from llm_fallback import fallbacks_for, is_skipped, should_fall_back

DEFAULT_CONCURRENCY = 30


def _read_int(name: str, default: int, minimum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = minimum - 1
    if value < minimum:
        raise ValueError(f"{name} must be a whole number of at least {minimum}, got {raw!r}")
    return value


def max_concurrency() -> int:
    return _read_int("LLM_MAX_CONCURRENCY", DEFAULT_CONCURRENCY, 1)


class RequestPacer:
    """Spaces calls evenly. Safe for coroutines sharing one event loop."""

    def __init__(self, requests_per_minute: int):
        self._interval = 60.0 / requests_per_minute
        self._last_release = float("-inf")
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        # Measured from the actual previous release, so calls cannot bunch up
        # after the event loop has been blocked.
        async with self._lock:
            delay = self._last_release + self._interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_release = time.monotonic()


_pacers: Dict[Hashable, RequestPacer] = {}


def throttle_model(model: Any, account: Hashable) -> Any:
    """
    Pace model.arun() and give it the configured fallback models.

    Models using the same account share one pace per model name. A fallback
    without its own pace uses LLM_MAX_REQUESTS_PER_MINUTE.
    """
    requests_per_minute = _read_int("LLM_MAX_REQUESTS_PER_MINUTE", 0, 0)
    main_name = getattr(model, "model_type", None)
    fallbacks = fallbacks_for(main_name)
    if requests_per_minute == 0 and not fallbacks:
        return model

    def attempt(name: Any, arun: Any, pace: int) -> tuple:
        pacer = (
            _pacers.setdefault((account, str(name)), RequestPacer(pace)) if pace else None
        )
        return name, arun, pacer

    main_arun = model.arun
    attempts = [attempt(main_name, main_arun, requests_per_minute)]
    for fallback in fallbacks:
        # A copy shares the API client but carries its own model name.
        other = copy.copy(model)
        other.model_type = type(main_name)(fallback.name)
        pace = fallback.requests_per_minute or requests_per_minute
        attempts.append(attempt(fallback.name, other.arun, pace))

    @functools.wraps(main_arun)
    async def arun(*args: Any, **kwargs: Any) -> Any:
        for name, send, pacer in attempts[:-1]:
            if is_skipped(name):
                continue
            if pacer:
                await pacer.wait()
                # The quota may have run out while this call was queued.
                if is_skipped(name):
                    continue
            try:
                return await send(*args, **kwargs)
            except Exception as error:
                if not should_fall_back(name, error):
                    raise

        _, send, pacer = attempts[-1]
        if pacer:
            await pacer.wait()
        return await send(*args, **kwargs)

    model.arun = arun
    return model
