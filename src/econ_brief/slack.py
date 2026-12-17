import json
import urllib.request

MAX_SECTION = 2900  # Slack section 블록 한도는 3000자
ICONS = {"positive": "🟢", "neutral": "⚪", "negative": "🔴"}


def escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link(article):
    url = article.url.replace("|", "%7C").replace(">", "%3E").replace("<", "%3C")
    return f"<{url}|{escape(article.title).replace('|', '¦')}>"


def section(text):
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def build_message(results, failures, now, engine):
    title = f"{now:%Y-%m-%d} 새벽 경제 브리핑"
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": title}}]
    for result in results:
        text = f"{ICONS[result.sentiment]} *{escape(result.name)} {result.signal:+d}*\n"
        text += escape(result.comment)[:600]
        for evidence in result.evidence:
            line = (
                f"\n• “{escape(evidence.quote)}” — {escape(evidence.article.source)}, "
                f"{link(evidence.article)}\n   {escape(evidence.reason)[:300]}"
            )
            if len(text) + len(line) <= MAX_SECTION:  # 링크 중간에서 자르지 않는다.
                text += line
        blocks.append(section(text))
    note = f"분석: {engine} · 설명은 AI의 해석이며 투자 조언이 아닙니다."
    if failures:
        note += f" · 수집 실패 피드 {len(failures)}개"
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": note}]})
    return {"text": title, "blocks": blocks}


def send(webhook_url, message):
    request = urllib.request.Request(
        webhook_url,
        data=json.dumps(message).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=20):
        pass
