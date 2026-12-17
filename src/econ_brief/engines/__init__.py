"""분석 엔진. 각 모듈은 chat(settings, messages, schema) -> str 하나만 제공한다."""

from contextlib import nullcontext
from functools import partial

from . import gemini, local

ENGINES = {"local": local.chat, "gemini": gemini.chat}


def create(name, config, model=None):
    """설정을 묶어 analyze_sector 에 넘길 chat(messages, schema) 를 만든다."""
    settings = dict(config["engines"][name])
    if model:
        settings["model"] = model
    return partial(ENGINES[name], settings), settings


def session(name, settings):
    """엔진을 쓰는 동안 필요한 준비와 정리. Gemini 는 할 일이 없다."""
    return local.server(settings) if name == "local" else nullcontext()
