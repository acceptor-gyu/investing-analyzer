import json
from datetime import datetime

import pytest

from econ_brief.analyze import analyze_sector, build_prompt
from econ_brief.collect import KST, Article

ARTICLES = [
    Article(
        "연합인포맥스",
        "삼성전자, HBM 공급 확대",
        "https://a.kr/1",
        "삼성전자가 내년 HBM 공급을 “두 배로” 늘린다고 밝혔다.",
        datetime(2026, 12, 16, tzinfo=KST),
    )
]


def reply(signal=2, quote="HBM 공급 확대", number=1, evidence=None):
    if evidence is None:
        evidence = [{"article_id": number, "quote": quote, "reason": "수요 증가"}]
    return json.dumps({"signal": signal, "comment": "요약", "evidence": evidence})


def run(*replies):
    remaining, seen = list(replies), []

    def chat(messages, schema):
        seen.append(list(messages))
        return remaining.pop(0)

    return analyze_sector("반도체", ARTICLES, chat), seen


def test_valid_quote_is_kept_with_source():
    result, calls = run(reply())
    assert (result.signal, result.sentiment, result.retried) == (2, "positive", False)
    assert result.evidence[0].article.url == "https://a.kr/1"
    assert len(calls) == 1


def test_quote_matches_despite_quote_marks_and_spaces():
    result, _ = run(reply(quote='공급을  "두 배로" 늘린다고'))
    assert len(result.evidence) == 1


@pytest.mark.parametrize(
    "bad",
    [
        reply(quote="HBM 공급 세 배 확대"),
        reply(number=9),
        reply(quote="HBM"),
        reply(evidence=[]),
        reply(signal=5),
        "{잘린 JSON",
    ],
)
def test_bad_response_retries_then_becomes_neutral(bad):
    result, calls = run(bad, bad)
    assert (result.signal, result.evidence, result.retried) == (0, [], True)
    assert len(calls) == 2
    assert "고쳐" in calls[1][-1]["content"]


def test_retry_can_recover_and_first_attempt_is_measured():
    result, _ = run(reply(quote="지어낸 인용문입니다"), reply(signal=-1))
    assert (result.signal, result.first_quotes, result.first_valid) == (-1, 1, 0)


def test_fake_quote_is_dropped_but_valid_one_survives():
    items = [
        {"article_id": 1, "quote": "지어낸 인용문입니다", "reason": "x"},
        {"article_id": 1, "quote": "HBM 공급 확대", "reason": "y"},
    ]
    result, _ = run(reply(evidence=items))
    assert [e.reason for e in result.evidence] == ["y"]


def test_long_quote_is_rejected():
    words = " ".join(f"단어{n}" for n in range(15))
    long = [Article("A", "제목", "https://a.kr", words, datetime(2026, 12, 16, tzinfo=KST))]
    result = analyze_sector("반도체", long, lambda *args: reply(quote=words))
    assert result.signal == 0


def test_no_articles_skips_model():
    def chat(*args):
        raise AssertionError("호출하면 안 된다")

    assert analyze_sector("에너지", [], chat).comment == "관련 기사 없음"


def test_prompt_numbers_articles():
    assert "[기사 1] (연합인포맥스)" in build_prompt("반도체", ARTICLES)
