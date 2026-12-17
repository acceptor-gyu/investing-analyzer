import io
import json
import urllib.error

import pytest

from econ_brief import engines
from econ_brief.__main__ import load_config
from econ_brief.engines import gemini, local
from econ_brief.engines.base import EngineError

MESSAGES = [
    {"role": "system", "content": "규칙"},
    {"role": "user", "content": "기사"},
    {"role": "assistant", "content": "{}"},
    {"role": "user", "content": "고쳐라"},
]
CONFIG = load_config()
DONE = {
    "status": "completed",
    "steps": [
        {"type": "thought", "content": [{"type": "text", "text": "생각"}]},
        {"type": "model_output", "content": [{"type": "text", "text": '{"signal": 1}'}]},
    ],
}


def http_error(status, code="x", wait=None):
    body = io.BytesIO(json.dumps({"error": {"code": code, "message": "비밀"}}).encode())
    return urllib.error.HTTPError("https://x", status, "x", {"Retry-After": wait} if wait else {}, body)


@pytest.fixture
def fake_post(monkeypatch):
    calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    monkeypatch.setattr(gemini.time, "sleep", lambda seconds: None)

    def install(module, *outcomes):
        remaining = list(outcomes)

        def post_json(url, payload, timeout, headers=None):
            calls.append((url, payload, headers))
            outcome = remaining.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(module, "post_json", post_json)
        return calls

    return install


def test_gemini_request_and_response(fake_post):
    calls = fake_post(gemini, DONE)
    chat, _ = engines.create("gemini", CONFIG)
    assert chat(MESSAGES, {"type": "object"}) == '{"signal": 1}'
    _, payload, headers = calls[0]
    assert payload["store"] is False
    assert payload["system_instruction"] == "규칙"
    assert payload["input"] == "기사\n\n[이전 답변]\n{}\n\n고쳐라"
    assert headers["x-goog-api-key"] == "key"


def test_gemini_retries_temporary_errors(fake_post):
    calls = fake_post(gemini, http_error(429, "rate_limit_exceeded"), http_error(503), DONE)
    engines.create("gemini", CONFIG)[0](MESSAGES, {})
    assert len(calls) == 3


@pytest.mark.parametrize("error", [http_error(429, "too_many_requests", "62939"), http_error(429, "quota_exceeded"), http_error(400)])
def test_gemini_does_not_retry_permanent_errors(fake_post, error):
    calls = fake_post(gemini, error)
    with pytest.raises(EngineError) as caught:
        engines.create("gemini", CONFIG)[0](MESSAGES, {})
    assert len(calls) == 1
    assert "비밀" not in str(caught.value)


def test_gemini_rejects_truncated_answer(fake_post):
    fake_post(gemini, {**DONE, "status": "incomplete"})
    with pytest.raises(EngineError):
        engines.create("gemini", CONFIG)[0](MESSAGES, {})


def test_gemini_requires_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(EngineError):
        engines.create("gemini", CONFIG)[0](MESSAGES, {})


def test_local_uses_model_override_and_checks_context(fake_post):
    calls = fake_post(
        local,
        {"message": {"content": "{}"}, "prompt_eval_count": 100},
        {"message": {"content": "{}"}, "prompt_eval_count": 8000},
    )
    chat, settings = engines.create("local", CONFIG, "other")
    assert chat(MESSAGES, {}) == "{}"
    assert calls[0][1]["model"] == settings["model"] == "other"
    with pytest.raises(EngineError):
        chat(MESSAGES, {})


def test_free_gemini_excludes_publisher_that_forbids_training():
    assert "매일경제" in CONFIG["engines"]["gemini"]["exclude_sources"]
