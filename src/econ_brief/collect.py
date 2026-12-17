import re
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser

KST = timezone(timedelta(hours=9), "KST")
USER_AGENT = "econ-brief/0.1 (personal RSS reader)"
ATTEMPTS = 3
TRACKING_PARAMS = (".tsrc", "fbclid", "gclid")


@dataclass(frozen=True)
class Article:
    source: str
    title: str
    url: str
    summary: str
    published: datetime


def parse_date(text):
    """RFC 822 날짜와 연합인포맥스의 시간대 없는 KST 날짜를 처리한다."""
    text = text.strip()
    if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", text):
        return datetime.fromisoformat(text).replace(tzinfo=KST)
    # 매일경제는 +0900 대신 +09:00 을 쓴다.
    parsed = parsedate_to_datetime(re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", text))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def clean(text):
    text = re.sub(r"<a\b.*?</a>", " ", text, flags=re.S | re.I)  # "더보기" 링크
    text = unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def normalize_url(url):
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.startswith("utm_") and key not in TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def parse_feed(source, body):
    articles = []
    for entry in feedparser.parse(body).entries:
        title = clean(entry.get("title", ""))
        url = entry.get("link", "")
        if not title or not url.startswith(("http://", "https://")):
            continue
        try:
            published = parse_date(entry.get("published", ""))
        except (ValueError, TypeError):
            continue
        articles.append(
            Article(source, title, normalize_url(url), clean(entry.get("summary", "")), published)
        )
    return articles


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read()
        except OSError as error:  # URLError, HTTPError, 타임아웃 포함
            permanent = (
                isinstance(error, urllib.error.HTTPError)
                and error.code < 500
                and error.code != 429
            )
            if permanent or attempt == ATTEMPTS:
                raise
            time.sleep(5 * attempt)


def collect(feeds, log=print):
    """모든 피드를 읽는다. 일부 실패는 건너뛰고 실패 목록으로 돌려준다."""
    articles, failures = [], []
    for feed in feeds:
        try:
            found = parse_feed(feed["source"], fetch(feed["url"]))
        except OSError as error:
            failures.append(f"{feed['source']} {feed['url']}: {error}")
            continue
        if not found:
            # HTTP 200 이지만 내용이 없는 경우를 정상으로 넘기지 않는다.
            failures.append(f"{feed['source']} {feed['url']}: 기사 0건")
            continue
        oldest = min(article.published for article in found).astimezone(KST)
        log(f"[수집] {feed['source']} {len(found)}건, 가장 오래된 기사 {oldest:%m-%d %H:%M}")
        articles += found
    return articles, failures


def filter_articles(articles, since, now):
    """기간 밖의 기사와 URL 또는 제목이 같은 기사를 제거한다."""
    kept, seen = [], set()
    for article in sorted(articles, key=lambda item: item.published, reverse=True):
        if not since <= article.published <= now + timedelta(minutes=10):
            continue
        title = re.sub(r"\W+", "", unicodedata.normalize("NFKC", article.title).lower())
        if article.url in seen or title in seen:
            continue
        seen.update((article.url, title))
        kept.append(article)
    return kept


def count_keywords(text, keywords):
    total = 0
    for keyword in keywords:
        if keyword.isascii():
            # \b 는 한글을 단어 문자로 봐서 "Fed가" 를 놓친다.
            pattern = rf"(?<![A-Za-z0-9]){re.escape(keyword)}(?![A-Za-z0-9])"
            # 약어는 대소문자를 구분한다 (ETH, AMD).
            flags = 0 if keyword.isupper() else re.I
            total += bool(re.search(pattern, text, flags))
        else:
            total += keyword in text
    return total


def select(articles, keywords, limit, per_source):
    """제목에 나온 키워드를 더 중요하게 보고, 한 매체에 쏠리지 않게 고른다."""
    scored = []
    for article in articles:
        score = 3 * count_keywords(article.title, keywords)
        score += count_keywords(article.summary, keywords)
        if score:
            scored.append((score, article.published, article))
    scored.sort(key=lambda item: item[:2], reverse=True)

    chosen, rest, used = [], [], {}
    for _, _, article in scored:
        if used.get(article.source, 0) < per_source:
            used[article.source] = used.get(article.source, 0) + 1
            chosen.append(article)
        else:
            rest.append(article)
    return (chosen + rest)[:limit]
