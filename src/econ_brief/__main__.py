import argparse
import os
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from . import engines, slack
from .analyze import analyze_sector
from .collect import KST, collect, filter_articles, select
from .engines.base import EngineError

ROOT = Path(__file__).resolve().parents[2]


class BriefError(Exception):
    """원인이 분명해 그대로 알려도 되는 실패."""


def load_config(path=ROOT / "config.toml"):
    with open(path, "rb") as file:
        return tomllib.load(file)


def gather(config, now, exclude_sources=()):
    """수집부터 분야별 선별까지. 분야 이름 → 기사 목록과 피드 실패 목록을 돌려준다."""
    options = config["collect"]
    feeds = [feed for feed in config["feeds"] if feed["source"] not in exclude_sources]
    articles, failures = collect(feeds)
    if not articles:
        raise BriefError("모든 피드 수집에 실패했습니다.")
    since = now - timedelta(hours=options["max_age_hours"])
    articles = filter_articles(articles, since, now)
    selected = {
        sector: select(articles, keywords, options["max_per_sector"], options["max_per_source"])
        for sector, keywords in config["sectors"].items()
    }
    return selected, failures


def print_result(result):
    print(f"\n■ {result.name} {result.signal:+d} ({result.sentiment}) {result.seconds:.0f}초")
    print(f"  {result.comment}")
    for evidence in result.evidence:
        print(f'  - "{evidence.quote}" ({evidence.article.source})')
        print(f"    {evidence.reason}")
        print(f"    {evidence.article.url}")


def run(args, config, now, webhook):
    chat, settings = engines.create(args.engine, config, args.model)
    selected, failures = gather(config, now, settings["exclude_sources"])
    # 공개 저장소의 Actions 로그에 남으므로 기사 내용은 출력하지 않는다.
    print(f"[선별] {', '.join(f'{name} {len(items)}건' for name, items in selected.items())}")
    print(f"[수집 실패] {len(failures)}개")
    if args.check_feeds:
        for failure in failures:
            print(failure)
        return
    results = []
    with engines.session(args.engine, settings):
        for sector, articles in selected.items():
            results.append(analyze_sector(sector, articles, chat))
            if args.dry_run:
                print_result(results[-1])
    print(f"[분석] {len(results)}개 분야, {sum(item.seconds for item in results):.0f}초")
    if not args.dry_run:
        slack.send(webhook, slack.build_message(results, failures, now, settings["model"]))
        print("[발송] 완료")


def main():
    parser = argparse.ArgumentParser(prog="econ_brief")
    parser.add_argument("--engine", choices=sorted(engines.ENGINES), required=True)
    parser.add_argument("--model", help="config.toml 의 모델 대신 사용할 이름")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="발송하지 않고 결과를 터미널에 출력")
    mode.add_argument("--check-feeds", action="store_true", help="수집만 확인하고 건수를 출력")
    args = parser.parse_args()

    webhook = os.environ.get("SLACK_WEBHOOK_URL")
    test_only = args.dry_run or args.check_feeds
    if not test_only and not webhook:
        sys.exit("SLACK_WEBHOOK_URL 이 없습니다.")
    try:
        run(args, load_config(), datetime.now(KST), webhook)
    except Exception as error:
        known = isinstance(error, (BriefError, EngineError))
        if test_only and not known:
            raise
        # 예상하지 못한 예외의 메시지에는 기사나 웹훅 주소가 들어 있을 수 있다.
        reason = str(error) if known else type(error).__name__
        if not test_only:
            try:
                slack.send(webhook, {"text": f"⚠️ 경제 브리핑 실패 ({args.engine}): {reason}"})
            except Exception as send_error:
                print(f"실패 알림도 보내지 못함: {type(send_error).__name__}", file=sys.stderr)
        sys.exit(f"실패: {reason}")


if __name__ == "__main__":
    main()
