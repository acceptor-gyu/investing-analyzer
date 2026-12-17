import sys
from datetime import datetime

import pytest

from econ_brief import __main__ as app
from econ_brief import slack
from econ_brief.analyze import Evidence, SectorResult
from econ_brief.collect import KST, Article

NOW = datetime(2026, 12, 17, 6, 30, tzinfo=KST)


def article(source="A", title="비밀 기사 제목", url="https://a.kr/1"):
    return Article(source, title, url, "반도체 요약", datetime.now(KST))


def result(**changes):
    evidence = [Evidence(article(title="A|B <C>"), "x & y", "이유")]
    return SectorResult(**{"name": "반도체", "signal": 2, "comment": "좋음", "evidence": evidence, **changes})


def test_slack_message_escapes_and_links():
    message = slack.build_message([result()], ["실패"], NOW, "모델")
    text = message["blocks"][1]["text"]["text"]
    assert "🟢 *반도체 +2*" in text
    assert "x &amp; y" in text
    assert "<https://a.kr/1|A¦B &lt;C&gt;>" in text
    assert "수집 실패 피드 1개" in message["blocks"][-1]["elements"][0]["text"]


def test_slack_section_stays_under_limit():
    long = [Evidence(article(url="https://a.kr/" + "x" * 1200), "인용", "이유")] * 3
    text = slack.build_message([result(evidence=long)], [], NOW, "m")["blocks"][1]["text"]["text"]
    assert len(text) <= 3000
    assert text.count("<https") == 2


@pytest.fixture
def execute(monkeypatch):
    sent = []
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.invalid/secret")
    monkeypatch.setattr(app.slack, "send", lambda url, message: sent.append(message))

    def go(*argv, collected=None, analyze=None):
        monkeypatch.setattr(app, "collect", lambda feeds: collected or ([article()], []))
        monkeypatch.setattr(app, "analyze_sector", analyze or (lambda name, items, chat: result(name=name)))
        monkeypatch.setattr(sys, "argv", ["econ_brief", *argv])
        app.main()

    return go, sent


def test_run_sends_once_and_logs_no_article_text(execute, capsys):
    go, sent = execute
    go("--engine", "gemini")
    assert len(sent) == 1
    output = capsys.readouterr().out
    assert "비밀 기사" not in output and "좋음" not in output


@pytest.mark.parametrize("mode", ["--dry-run", "--check-feeds"])
def test_test_modes_never_send(execute, mode):
    go, sent = execute
    go("--engine", "local", mode)
    assert sent == []


def test_unexpected_failure_alerts_without_details(execute, capsys):
    def broken(*args):
        raise RuntimeError("비밀 내용")

    go, sent = execute
    with pytest.raises(SystemExit):
        go("--engine", "gemini", analyze=broken)
    assert "RuntimeError" in sent[0]["text"]
    assert "비밀" not in sent[0]["text"] + capsys.readouterr().err


def test_all_feeds_failing_is_reported(execute):
    go, sent = execute
    with pytest.raises(SystemExit):
        go("--engine", "gemini", collected=([], ["x"]))
    assert "모든 피드" in sent[0]["text"]
