import shutil
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .base import EngineError, post_json

START_SECONDS = 60


def chat(settings, messages, schema):
    free_gb = shutil.disk_usage(Path.home()).free / 1e9
    if free_gb < settings["min_free_gb"]:
        raise EngineError(f"디스크 여유가 {free_gb:.1f}GB 뿐이라 로컬 분석을 멈춤")
    payload = {
        "model": settings["model"],
        "messages": messages,
        "format": schema,
        "stream": False,
        "think": False,
        "options": {
            "temperature": 0,
            "num_ctx": settings["num_ctx"],
            "num_predict": settings["num_predict"],
        },
    }
    try:
        body = post_json(f"{settings['url']}/api/chat", payload, settings["timeout_seconds"])
        content = body["message"]["content"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise EngineError(f"Ollama 호출 실패: {error}") from error
    # 컨텍스트를 넘으면 Ollama 가 입력을 조용히 자를 수 있다.
    if body.get("prompt_eval_count", 0) + settings["num_predict"] > settings["num_ctx"]:
        raise EngineError("입력이 num_ctx 를 넘을 수 있습니다. 기사 수를 줄이세요.")
    return content


def is_running(url):
    try:
        with urllib.request.urlopen(f"{url}/api/version", timeout=3):
            return True
    except OSError:
        return False


@contextmanager
def server(settings):
    """Ollama 가 꺼져 있으면 켜고, 직접 켠 경우에만 끈다."""
    url = settings["url"]
    if is_running(url):
        try:
            yield
        finally:
            try:  # 사용자가 켜 둔 서버는 두고 모델만 메모리에서 내린다.
                post_json(f"{url}/api/generate", {"model": settings["model"], "keep_alive": 0}, 30)
            except (OSError, ValueError):
                pass
        return

    try:
        process = subprocess.Popen(
            ["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError as error:
        raise EngineError(f"Ollama 를 시작할 수 없음: {error}") from error
    try:
        deadline = time.monotonic() + START_SECONDS
        while not is_running(url):
            if process.poll() is not None or time.monotonic() > deadline:
                raise EngineError("Ollama 가 시작되지 않음")
            time.sleep(1)
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
