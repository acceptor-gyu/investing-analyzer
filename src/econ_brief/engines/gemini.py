import json
import os
import time
import urllib.error

from .base import EngineError, post_json

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
RETRY_DELAYS = (15, 30, 60, 120)
MAX_WAIT = 300


def build_payload(settings, messages, schema):
    system, *turns = messages
    # 재시도 때는 이전 답변과 지적을 하나의 입력으로 이어 붙인다.
    labels = {"user": "", "assistant": "[이전 답변]\n"}
    return {
        "model": settings["model"],
        "system_instruction": system["content"],
        "input": "\n\n".join(labels[turn["role"]] + turn["content"] for turn in turns),
        "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
        "generation_config": {
            "thinking_level": settings["thinking_level"],
            "max_output_tokens": settings["max_output_tokens"],
        },
        "store": False,
    }


def error_code(error):
    try:
        return json.load(error)["error"]["code"]
    except (ValueError, KeyError, TypeError, OSError):
        return "unknown"


def retry_after(error):
    """서버가 알려준 대기 시간(초). 없거나 읽을 수 없으면 0."""
    try:
        return int(error.headers.get("Retry-After") or 0)
    except ValueError:
        return 0


def chat(settings, messages, schema):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise EngineError("GEMINI_API_KEY 가 없습니다.")
    headers = {"x-goog-api-key": key, "Api-Revision": API_REVISION}
    payload = build_payload(settings, messages, schema)

    for delay in (*RETRY_DELAYS, None):
        try:
            body = post_json(URL, payload, settings["timeout_seconds"], headers)
            break
        except urllib.error.HTTPError as error:
            code = error_code(error)
            wait = retry_after(error)
            # 하루 한도 초과도 분당 한도와 같은 429 로 오지만 대기 시간이 몇 시간이다.
            if error.code == 429 and wait > MAX_WAIT:
                raise EngineError(f"Gemini 하루 무료 한도 초과, 약 {wait / 3600:.0f}시간 뒤 초기화") from error
            temporary = error.code in (408, 429) or error.code >= 500
            if delay is None or not temporary or code == "quota_exceeded":
                raise EngineError(f"Gemini 호출 실패: HTTP {error.code} ({code})") from error
            settings["retries"] = settings.get("retries", 0) + 1
            delay = max(delay, wait)
            print(f"[재시도] Gemini HTTP {error.code} ({code}), {delay}초 대기")
        except (OSError, ValueError) as error:
            if delay is None:
                raise EngineError(f"Gemini 호출 실패: {type(error).__name__}") from error
            settings["retries"] = settings.get("retries", 0) + 1
            print(f"[재시도] Gemini {type(error).__name__}, {delay}초 대기")
        time.sleep(delay)

    if body.get("status") != "completed":
        raise EngineError(f"Gemini 응답이 완료되지 않음: {body.get('status')}")
    text = "".join(
        part.get("text", "")
        for step in body.get("steps", [])
        if step.get("type") == "model_output"
        for part in step.get("content", [])
        if part.get("type") == "text"
    )
    if not text:
        raise EngineError("Gemini 응답에 본문이 없습니다.")
    return text
