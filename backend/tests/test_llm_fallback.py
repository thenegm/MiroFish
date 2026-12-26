import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

import llm_fallback
from app.utils.openai_chat_compat import create_chat_completion

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import llm_throttle  # noqa: E402


def _error(cls, status, quota=""):
    response = httpx.Response(status, request=httpx.Request("POST", "http://test"))
    return cls("refused", response=response, body=[{"error": {"quotaId": quota}}])


DAILY = _error(openai.RateLimitError, 429, "GenerateRequestsPerDayPerProjectPerModel-FreeTier")
MINUTE = _error(openai.RateLimitError, 429, "GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
OVERLOADED = _error(openai.InternalServerError, 503)
BAD_REQUEST = _error(openai.BadRequestError, 400)
UNKNOWN = _error(openai.NotFoundError, 404)


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_NAME", "main")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "second@60000, last@60000")
    monkeypatch.setenv("LLM_MAX_REQUESTS_PER_MINUTE", "60000")
    monkeypatch.setattr(llm_fallback, "_skip_until", {})
    monkeypatch.setattr(llm_throttle, "_pacers", {})


def _backend(error, failing=("main",)):
    """Two calls through the backend helper; returns the models requested."""
    calls = []

    def create(**kwargs):
        calls.append(kwargs["model"])
        if error and kwargs["model"] in failing:
            raise error
        return kwargs["model"]

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    for _ in range(2):
        create_chat_completion(client, model="main", messages=[])
    return calls


def _agents(error, failing=("main",)):
    """Two calls through a simulated agent's model."""
    calls = []

    class Model:
        model_type = "main"

        async def arun(self):
            calls.append(self.model_type)
            if error and self.model_type in failing:
                raise error

    async def run():
        model = llm_throttle.throttle_model(Model(), "account")
        for _ in range(2):
            await model.arun()

    asyncio.run(run())
    return calls


@pytest.mark.parametrize("send", [_backend, _agents])
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, ["main", "main"]),
        (DAILY, ["main", "second", "second"]),
        (UNKNOWN, ["main", "second", "second"]),
        (MINUTE, ["main", "second", "main", "second"]),
        (OVERLOADED, ["main", "second", "main", "second"]),
    ],
)
def test_model_used(send, error, expected):
    assert send(error) == expected


@pytest.mark.parametrize("send", [_backend, _agents])
def test_other_errors_are_not_hidden(send):
    with pytest.raises(openai.BadRequestError):
        send(BAD_REQUEST)


@pytest.mark.parametrize("send", [_backend, _agents])
def test_off_by_default(send, monkeypatch):
    monkeypatch.delenv("LLM_FALLBACK_MODELS")
    with pytest.raises(openai.RateLimitError):
        send(DAILY)


def test_main_model_is_tried_again_later(monkeypatch):
    _backend(DAILY)
    now = llm_fallback.time.monotonic()
    monkeypatch.setattr(
        llm_fallback, "time", SimpleNamespace(monotonic=lambda: now + llm_fallback.RECHECK_SECONDS + 1)
    )
    assert _backend(None) == ["main", "main"]


@pytest.mark.parametrize("send", [_backend, _agents])
def test_goes_down_the_chain_in_order(send):
    assert send(DAILY, ("main", "second")) == ["main", "second", "last", "last"]


@pytest.mark.parametrize("send", [_backend, _agents])
def test_error_is_raised_when_every_model_fails(send):
    with pytest.raises(openai.RateLimitError):
        send(DAILY, ("main", "second", "last"))


def test_each_model_has_its_own_pace(monkeypatch):
    monkeypatch.setenv("LLM_MAX_REQUESTS_PER_MINUTE", "6000")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "second@3000,last")
    _agents(None)
    paces = {name: 60 / pacer._interval for (_, name), pacer in llm_throttle._pacers.items()}
    assert paces == pytest.approx({"main": 6000, "second": 3000, "last": 6000})


@pytest.mark.parametrize("value", ["second@", "second@0", "second@fast", "@5"])
def test_bad_setting_is_reported(value, monkeypatch):
    monkeypatch.setenv("LLM_FALLBACK_MODELS", value)
    with pytest.raises(ValueError, match="LLM_FALLBACK_MODELS"):
        llm_fallback.fallbacks_for("main")
