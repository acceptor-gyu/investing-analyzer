import io
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from econ_brief import collect as c

NOW = datetime(2026, 12, 16, 21, 0, tzinfo=c.KST)


def article(title="제목", url="https://a.kr/1", source="A", summary="", hours=1):
    return c.Article(source, title, url, summary, NOW - timedelta(hours=hours))


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-16 21:00:00",
        "Wed, 16 Dec 2026 21:00:00 +09:00",
        "Wed, 16 Dec 2026 21:00:00 +0900",
        "Wed, 16 Dec 2026 12:00:00 GMT",
    ],
)
def test_parse_date_formats(text):
    assert c.parse_date(text) == NOW


def test_parse_feed_cleans_text_and_skips_bad_items():
    body = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
    <item><title><![CDATA[유가 &amp; 환율]]></title><link>https://a.kr/n?id=1&amp;utm_source=x</link>
    <description><![CDATA[<p>첫 줄<br>둘째 줄</p> <a href="https://a.kr">더보기</a>]]></description>
    <pubDate>2026-12-16 21:00:00</pubDate></item>
    <item><title>날짜 없음</title><link>https://a.kr/2</link></item>
    <item><title>나쁜 링크</title><link>javascript:alert(1)</link>
    <pubDate>2026-12-16 21:00:00</pubDate></item>
    </channel></rss>""".encode()
    [item] = c.parse_feed("A", body)
    assert (item.title, item.url, item.summary) == ("유가 & 환율", "https://a.kr/n?id=1", "첫 줄 둘째 줄")
    assert item.published == NOW


def test_normalize_url_keeps_article_id():
    url = "https://news.einfomax.co.kr/news/articleView.html?idxno=4449957"
    assert c.normalize_url(url) == url
    assert c.normalize_url("https://finance.yahoo.com/a.html?.tsrc=rss") == "https://finance.yahoo.com/a.html"


def test_filter_removes_old_future_and_duplicates():
    items = [
        article("유가 상승!", "https://a.kr/1"),
        article("다른 제목", "https://a.kr/1", hours=2),
        article("유가  상승", "https://b.kr/9", hours=3),
        article("오래됨", "https://a.kr/3", hours=30),
        article("미래", "https://a.kr/4", hours=-5),
    ]
    assert [i.title for i in c.filter_articles(items, NOW - timedelta(hours=24), NOW)] == ["유가 상승!"]


@pytest.mark.parametrize(
    ("text", "keyword", "expected"),
    [
        ("Fed가 동결", "Fed", 1),
        ("FedEx earnings", "Fed", 0),
        ("whether", "ETH", 0),
        ("eth", "ETH", 0),
        ("NVIDIA rally", "Nvidia", 1),
        ("국제유가 급등", "유가", 1),
    ],
)
def test_count_keywords(text, keyword, expected):
    assert c.count_keywords(text, [keyword]) == expected


def test_select_balances_sources_and_ignores_unrelated():
    items = [article(f"반도체 {n}", f"https://a.kr/{n}", "A", hours=n) for n in range(5)]
    items += [article("뉴스", "https://b.kr/1", "B", summary="반도체"), article("축구", "https://b.kr/2", "B")]
    chosen = c.select(items, ["반도체"], limit=3, per_source=2)
    assert [(i.source, i.title) for i in chosen] == [("A", "반도체 0"), ("A", "반도체 1"), ("B", "뉴스")]


def test_fetch_retries_429_but_not_404(monkeypatch):
    calls = []
    monkeypatch.setattr(c.time, "sleep", lambda seconds: None)

    def fake(code, succeed_on=None):
        def urlopen(request, timeout):
            calls.append(code)
            if len(calls) == succeed_on:
                return io.BytesIO(b"ok")
            raise urllib.error.HTTPError(request.full_url, code, "x", {}, None)

        return urlopen

    monkeypatch.setattr(c.urllib.request, "urlopen", fake(429, succeed_on=2))
    assert c.fetch("https://a.kr") == b"ok"
    calls.clear()
    monkeypatch.setattr(c.urllib.request, "urlopen", fake(404))
    with pytest.raises(urllib.error.HTTPError):
        c.fetch("https://a.kr")
    assert len(calls) == 1


def test_collect_reports_failed_and_empty_feeds(monkeypatch):
    def fetch(url):
        if "down" in url:
            raise OSError("연결 실패")
        return b"<html>blocked</html>"

    monkeypatch.setattr(c, "fetch", fetch)
    articles, failures = c.collect(
        [{"source": "A", "url": "https://down"}, {"source": "B", "url": "https://empty"}]
    )
    assert articles == []
    assert len(failures) == 2
