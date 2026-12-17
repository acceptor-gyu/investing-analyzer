import json
import sys
from datetime import date, datetime

import pytest

from econ_brief import trial
from econ_brief.__main__ import BriefError, load_config
from econ_brief.analyze import Evidence, SectorResult
from econ_brief.collect import KST, Article
from econ_brief.engines import local
from econ_brief.engines.base import EngineError

SELECTED = {"반도체": [], "에너지": []}


@pytest.fixture
def world(monkeypatch, tmp_path):
    sent, broken = [], {}
    config = load_config()
    monkeypatch.setattr(trial, "TRIAL_DIR", tmp_path)
    monkeypatch.setattr(trial, "load_config", lambda: config)
    monkeypatch.setattr(trial, "gather", lambda *args: (SELECTED, []))
    monkeypatch.setattr(trial.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(trial.engines, "session", lambda name, settings: trial.engines.nullcontext())
    monkeypatch.setattr(trial.slack, "send", lambda url, message: sent.append(message))
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.invalid")

    def analyze(sector, articles, chat):
        if error := broken.get(chat.args[0]["model"]):
            raise error
        article = Article("A", "제목", "https://a.kr", "긴 요약 원문", datetime.now(KST))
        return SectorResult(sector, 1, "좋음", [Evidence(article, "인용", "이유")], 2, 1)

    monkeypatch.setattr(trial, "analyze_sector", analyze)

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["trial", *argv])
        trial.main()

    return go, sent, broken, tmp_path


def test_every_candidate_runs_and_brief_is_sent_once(world):
    go, sent, _, folder = world
    go()
    [path] = folder.glob("20*.json")
    assert [run["ok"] for run in json.loads(path.read_text())["runs"]] == [True] * 4
    assert "긴 요약 원문" not in path.read_text()
    assert len(sent) == 2  # 브리핑 1회, 비교 현황 1회
    assert "gemma4" in sent[0]["blocks"][-1]["elements"][0]["text"]


def test_failures_do_not_stop_others_and_next_success_is_briefed(world):
    go, sent, broken, folder = world
    broken["gemma4:12b-it-qat"] = EngineError("디스크 부족")
    broken["gemini-3.5-flash-lite"] = RuntimeError("비밀")
    go()
    runs = json.loads(next(folder.glob("20*.json")).read_text())["runs"]
    assert [run["ok"] for run in runs] == [False, True, False, True]
    assert runs[2]["error"] == "RuntimeError"
    assert "gemini-4-hydrogen" in sent[0]["blocks"][-1]["elements"][0]["text"]


def test_all_failing_is_reported(world):
    go, sent, broken, _ = world
    for item in load_config()["trial"]["candidates"]:
        broken[item["model"]] = EngineError("실패")
    go()
    assert len(sent) == 1 and "모든 방식이 실패" in sent[0]["text"]


def test_gather_failure_is_recorded(world, monkeypatch):
    go, sent, _, folder = world
    calls = []

    def gather(*args):
        calls.append(1)
        raise BriefError("모든 피드 수집에 실패했습니다.")

    monkeypatch.setattr(trial, "gather", gather)
    go()
    assert len(calls) == trial.GATHER_ATTEMPTS
    assert json.loads(next(folder.glob("20*.json")).read_text())["error"]
    assert "수집에 실패" in sent[0]["text"]


def test_slack_failure_keeps_record(world, monkeypatch):
    go, _, _, folder = world

    def send(*args):
        raise OSError

    monkeypatch.setattr(trial.slack, "send", send)
    go()
    assert list(folder.glob("20*.json"))


def test_test_mode_sends_nothing_and_is_not_counted(world):
    go, sent, _, folder = world
    go("--test")
    assert sent == [] and list(folder.glob("test-*.json")) and not list(folder.glob("20*.json"))


def test_history_uses_first_morning_run_and_tracks_streak(world):
    folder = world[3]

    def write(name, started, ok):
        run = {"model": "m", "ok": ok, "retries": 1, "seconds": 10, "results": []}
        record = {"started": f"{started}+09:00", "error": None, "runs": [run]}
        (folder / f"{name}.json").write_text(json.dumps(record))

    write("2026-12-18-0630", "2026-12-18T06:30:00", False)
    write("2026-12-18-0800", "2026-12-18T08:00:00", True)  # 같은 날 재실행
    write("2026-12-19-2200", "2026-12-19T22:00:00", True)  # 아침이 아님
    write("2026-12-20-0630", "2026-12-20T06:30:00", True)
    write("2026-12-17-0630", "2026-12-17T06:30:00", True)  # 시작 전
    days = trial.load_history(date(2026, 12, 18))
    item = trial.summarize(days)["m"]
    assert (item["ok"], item["days"], item["streak"]) == (1, 2, 1)
    assert "실행되지 않은 날 1일" in trial.format_summary(days, 7)


def test_time_limit_stops_candidate(world, monkeypatch):
    clock = iter(range(0, 100000, 1000))
    monkeypatch.setattr(trial.time, "monotonic", lambda: next(clock))
    candidate = {"engine": "gemini", "model": "gemini-4-hydrogen"}
    assert "초과" in trial.run_candidate(candidate, SELECTED, load_config())["error"]


def test_local_stops_when_disk_is_low(monkeypatch):
    usage = type("Usage", (), {"free": 5e9})
    monkeypatch.setattr(local.shutil, "disk_usage", lambda path: usage)
    with pytest.raises(EngineError, match="디스크"):
        local.chat(load_config()["engines"]["local"], [], {})


def test_server_is_stopped_only_when_we_started_it(monkeypatch):
    events, running = [], iter([False, False, True])

    class Process:
        def poll(self):
            return None

        def terminate(self):
            events.append("terminate")

        def wait(self, timeout):
            events.append("wait")

    monkeypatch.setattr(local.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(local.subprocess, "Popen", lambda *args, **kwargs: Process())
    monkeypatch.setattr(local, "is_running", lambda url: next(running))
    settings = load_config()["engines"]["local"]
    with local.server(settings):
        pass
    assert events == ["terminate", "wait"]

    monkeypatch.setattr(local, "is_running", lambda url: True)
    monkeypatch.setattr(local, "post_json", lambda url, payload, timeout: events.append(payload))
    with local.server(settings):
        pass
    assert events[2:] == [{"model": settings["model"], "keep_alive": 0}]
