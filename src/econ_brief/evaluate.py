"""1단계 품질 확인용. 같은 기사로 모델을 비교하고 사람의 판단과 대조한다.

snapshot  오늘 기사를 저장하고, 직접 신호를 적을 라벨 파일을 만든다.
run       저장된 기사를 모델로 분석해 결과를 기록한다.
report    라벨과 모델 결과를 비교한다.
"""

import argparse
import json
import re
from dataclasses import asdict
from datetime import datetime

from . import engines
from .__main__ import ROOT, gather, load_config, print_result
from .analyze import analyze_sector
from .collect import KST, Article

EVAL_DIR = ROOT / "data" / "eval"


def snapshot(config):
    now = datetime.now(KST)
    path = EVAL_DIR / f"{now:%Y-%m-%d}.json"
    if path.exists():
        raise SystemExit(f"이미 있습니다: {path}")
    selected, failures = gather(config, now)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    data = {name: [asdict(item) for item in items] for name, items in selected.items()}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))

    lines = [
        f"# {now:%Y-%m-%d} 직접 판단",
        "",
        "기사를 읽고 `신호:` 뒤에 -3 ~ +3 정수를 적는다. 모델 결과를 보기 전에 적어야 한다.",
        "금리/환율은 금리 하락 기대나 원화 강세가 긍정, 에너지는 유가 상승이 긍정이다.",
    ]
    for name, items in selected.items():
        lines += ["", f"## {name}", "", "신호: ", ""]
        for number, item in enumerate(items, 1):
            lines += [f"{number}. **{item.title}** ({item.source})", f"   {item.summary}"]
    path.with_suffix(".labels.md").write_text("\n".join(lines) + "\n")
    print("\n".join(f"[수집 실패] {failure}" for failure in failures))
    print({name: len(items) for name, items in selected.items()})
    print(f"라벨 파일: {path.with_suffix('.labels.md')}")


def load_articles(path):
    data = json.loads(path.read_text())
    return {
        name: [
            Article(**{**item, "published": datetime.fromisoformat(item["published"])})
            for item in items
        ]
        for name, items in data.items()
    }


def run(config, date, engine, model, exclude):
    chat, settings = engines.create(engine, config, model)
    # 엔진이 쓸 수 없는 매체는 항상 빼고, 같은 입력으로 비교할 때는 --exclude 로 맞춘다.
    excluded = {*settings["exclude_sources"], *exclude}
    slug = re.sub(r"[^\w.-]", "_", settings["model"])
    if excluded:
        slug += "-without-" + "-".join(sorted(excluded))
    path = EVAL_DIR / f"{date}.{slug}.result.json"
    # 중간에 실패한 측정은 끝난 분야를 건너뛰고 이어서 한다.
    data = json.loads(path.read_text()) if path.exists() else []
    finished = {item["name"] for item in data}
    for sector, articles in load_articles(EVAL_DIR / f"{date}.json").items():
        if sector in finished:
            continue
        articles = [item for item in articles if item.source not in excluded]
        result = analyze_sector(sector, articles, chat)
        print_result(result)
        data.append(asdict(result))
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))


def read_labels(path):
    pairs = re.findall(r"^## (.+)\n+신호: *([+-]?[0-3])\s*$", path.read_text(), re.M)
    return {name: int(value) for name, value in pairs}


def sign(number):
    return (number > 0) - (number < 0)


def report():
    for path in sorted(EVAL_DIR.glob("*.result.json")):
        results = json.loads(path.read_text())
        labels = read_labels(EVAL_DIR / f"{path.name[:10]}.labels.md")
        quotes = sum(item["first_quotes"] for item in results)
        valid = sum(item["first_valid"] for item in results)
        seconds = sum(item["seconds"] for item in results)
        judged = [item for item in results if item["name"] in labels]
        matched = sum(sign(labels[item["name"]]) == sign(item["signal"]) for item in judged)
        print(
            f"{path.name.removesuffix('.result.json')}: {len(results)}개 분야, 인용 일치 {valid}/{quotes}, "
            f"방향 일치 {matched}/{len(judged)}, "
            f"{seconds:.0f}초, 재시도 {sum(item['retried'] for item in results)}"
        )


def main():
    parser = argparse.ArgumentParser(prog="econ_brief.evaluate")
    parser.add_argument("command", choices=["snapshot", "run", "report"])
    parser.add_argument("--date", default=f"{datetime.now(KST):%Y-%m-%d}")
    parser.add_argument("--engine", choices=sorted(engines.ENGINES), default="local")
    parser.add_argument("--model")
    parser.add_argument("--exclude", action="append", default=[], help="비교에서 뺄 매체")
    args = parser.parse_args()
    config = load_config()
    if args.command == "snapshot":
        snapshot(config)
    elif args.command == "run":
        run(config, args.date, args.engine, args.model, args.exclude)
    else:
        report()


if __name__ == "__main__":
    main()
