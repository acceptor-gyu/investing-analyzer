"""일주일 비교 시험. 같은 기사로 모든 후보를 실행하고 성공 여부를 쌓는다.

한 후보가 실패해도 나머지는 계속한다. 결과는 data/trial/ 에 남고,
SLACK_WEBHOOK_URL 이 있으면 브리핑과 비교 현황을 보낸다.
"""

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from statistics import median

from . import engines, slack
from .__main__ import ROOT, BriefError, gather, load_config
from .analyze import analyze_sector
from .collect import KST
from .engines.base import EngineError

TRIAL_DIR = ROOT / "data" / "trial"
MORNING = range(5, 10)  # 이 시간에 시작한 실행만 "아침" 성적으로 센다.
GATHER_ATTEMPTS = 4


def gather_with_retry(config, now, exclude):
    """잠에서 깬 직후에는 네트워크가 늦게 붙을 수 있어 1분 간격으로 다시 시도한다."""
    for attempt in range(1, GATHER_ATTEMPTS + 1):
        try:
            return gather(config, now, exclude)
        except BriefError:
            if attempt == GATHER_ATTEMPTS:
                raise
            time.sleep(60)


def run_candidate(candidate, selected, config):
    name = candidate["engine"]
    chat, settings = engines.create(name, config, candidate["model"])
    limit = config["trial"][f"{name}_minutes"] * 60
    started, results, error = time.monotonic(), [], None
    try:
        with engines.session(name, settings):
            for sector, articles in selected.items():
                if time.monotonic() - started > limit:
                    raise EngineError(f"제한 시간 {limit // 60}분 초과")
                results.append(analyze_sector(sector, articles, chat))
    except EngineError as caught:
        error = str(caught)
    except Exception as caught:  # 한 후보의 버그가 다른 후보를 막지 않게 한다.
        error = type(caught).__name__
    print(f"[{candidate['model']}] {len(results)}/{len(selected)}개 분야, {error or '성공'}", flush=True)
    return {
        "engine": name,
        "model": candidate["model"],
        "ok": error is None,
        "error": error,
        "seconds": round(time.monotonic() - started),
        "retries": settings.get("retries", 0),
        "results": results,
    }


def run_all(config, selected, on_ready):
    """로컬과 Gemini 는 쓰는 자원이 달라 동시에, 같은 엔진끼리는 차례로 실행한다.

    먼저 끝난 순서가 아니라 설정 순서로 첫 성공 결과를 on_ready 에 넘긴다.
    """
    candidates = config["trial"]["candidates"]
    with ThreadPoolExecutor(1) as local, ThreadPoolExecutor(1) as gemini:
        pools = {"local": local, "gemini": gemini}
        futures = [
            pools[item["engine"]].submit(run_candidate, item, selected, config)
            for item in candidates
        ]
        runs, sent = [], False
        for future in futures:
            runs.append(future.result())
            if runs[-1]["ok"] and not sent:
                on_ready(runs[-1])
                sent = True
    return runs


def to_record(started, runs, error=None):
    """기사 요약은 보관하지 않고 제목, 링크, 짧은 인용만 남긴다 (D12)."""
    data = []
    for run in runs:
        results = [asdict(result) for result in run["results"]]
        for result in results:
            for evidence in result["evidence"]:
                del evidence["article"]["summary"]
        data.append({**run, "results": results})
    return {"started": started.isoformat(), "error": error, "runs": data}


def load_history(start):
    """시작일부터 날짜별 첫 아침 실행만 읽는다. 손으로 다시 돌린 결과가 성적을 바꾸지 않게 한다."""
    days = {}
    for path in sorted(TRIAL_DIR.glob("20*.json")):
        record = json.loads(path.read_text())
        started = datetime.fromisoformat(record["started"])
        if started.date() >= start and started.hour in MORNING:
            days.setdefault(started.date(), record)
    return days


def summarize(days):
    """모델별 누적 성적. 수집 자체가 실패한 날은 모델 탓이 아니므로 뺀다."""
    stats = {}
    for day in sorted(days):
        for run in days[day]["runs"]:
            item = stats.setdefault(
                run["model"],
                {"days": 0, "ok": 0, "streak": 0, "quotes": 0, "valid": 0, "retries": 0, "seconds": []},
            )
            item["days"] += 1
            item["ok"] += run["ok"]
            item["streak"] = item["streak"] + 1 if run["ok"] else 0
            item["retries"] += run["retries"]
            item["quotes"] += sum(result["first_quotes"] for result in run["results"])
            item["valid"] += sum(result["first_valid"] for result in run["results"])
            if run["ok"]:
                item["seconds"].append(run["seconds"])
    return stats


def format_summary(days, target):
    if not days:
        return "아직 아침 실행 기록이 없습니다."
    first, last = min(days), max(days)
    missing = (last - first).days + 1 - len(days)
    lines = [f"시험 {len(days)}/{target}일차 (실행되지 않은 날 {missing}일)"]
    for model, item in summarize(days).items():
        speed = f"{median(item['seconds']):.0f}초" if item["seconds"] else "-"
        lines.append(
            f"- {model}: 성공 {item['ok']}/{item['days']}일 (연속 {item['streak']}일), "
            f"인용 일치 {item['valid']}/{item['quotes']}, 보통 {speed}, 재시도 {item['retries']}회"
        )
    if len(days) >= target:
        lines.append("시험 기간이 끝났습니다. 계속 쓸 방식을 정해 주세요.")
    return "\n".join(lines)


def format_today(record):
    lines = []
    for run in record["runs"]:
        signals = ", ".join(f"{item['name']} {item['signal']:+d}" for item in run["results"])
        status = "성공" if run["ok"] else f"실패: {run['error']}"
        lines.append(f"- {run['model']} ({run['seconds']}초, {status}) {signals}")
    return "\n".join(lines)


def deliver(webhook, message):
    """발송 실패가 기록을 막지 않게 한다."""
    if not webhook:
        return
    try:
        slack.send(webhook, message)
    except Exception as error:
        print(f"Slack 발송 실패: {type(error).__name__}", flush=True)


def text_message(text):
    return {"text": slack.escape(text)[:3900]}


def main():
    parser = argparse.ArgumentParser(prog="econ_brief.trial")
    parser.add_argument("command", nargs="?", choices=["run", "report"], default="run")
    parser.add_argument("--test", action="store_true", help="시험 성적에 넣지 않고 발송도 하지 않음")
    args = parser.parse_args()
    config = load_config()
    target, start = config["trial"]["days"], config["trial"]["start"]
    if args.command == "report":
        print(format_summary(load_history(start), target))
        return

    started = datetime.now(KST)
    webhook = None if args.test else os.environ.get("SLACK_WEBHOOK_URL")
    print(f"=== {started:%Y-%m-%d %H:%M} 시작", flush=True)
    # 모든 후보가 같은 기사를 보도록, 한 엔진이라도 못 쓰는 매체는 함께 뺀다.
    used = {item["engine"] for item in config["trial"]["candidates"]}
    exclude = {source for name in used for source in config["engines"][name]["exclude_sources"]}
    runs, error = [], None
    try:
        selected, failures = gather_with_retry(config, started, exclude)
        runs = run_all(
            config,
            selected,
            lambda run: deliver(
                webhook, slack.build_message(run["results"], failures, started, run["model"])
            ),
        )
    except Exception as caught:
        error = str(caught) if isinstance(caught, BriefError) else type(caught).__name__

    record = to_record(started, runs, error)
    TRIAL_DIR.mkdir(parents=True, exist_ok=True)
    prefix = "test-" if args.test else ""
    path = TRIAL_DIR / f"{prefix}{started:%Y-%m-%d-%H%M}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str))

    report = f"⚠️ 시험 실행 실패: {error}" if error else "오늘 결과\n" + format_today(record)
    if not error and not any(run["ok"] for run in runs):
        report = "⚠️ 모든 방식이 실패해 오늘 브리핑이 없습니다.\n" + report
    report += "\n\n" + format_summary(load_history(start), target)
    print(report, flush=True)
    deliver(webhook, text_message(report))


if __name__ == "__main__":
    main()
