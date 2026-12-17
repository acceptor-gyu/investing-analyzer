# econ-brief

새벽 경제 기사를 모아 **반도체, 암호화폐, 금리/환율, 에너지, 빅테크**의 긍정·부정 신호를 근거와 함께 Slack으로 보내는 개인용 프로그램입니다.

```
🟢 반도체 +2
  메모리 수요 확대와 미중 협력 기대가 업황에 긍정적입니다.
  • "Chip stocks rose on Wednesday" — Yahoo Finance, 기사 링크
```

> 신호는 AI가 뉴스 논조를 요약한 것이며 투자 조언이 아닙니다. 위 내용은 형식을 보여주는 예시입니다.

**현재 상태:** 로컬과 클라우드 방식을 비교하는 시험 단계입니다. 결과는 [모델 비교](docs/MODEL_COMPARISON.md)에 있습니다.

## 어떤 방식을 쓸까요

| | 로컬 | 클라우드 |
|---|---|---|
| AI 실행 위치 | 내 컴퓨터 (Ollama) | Google Gemini 무료 티어 |
| 추가 요금 | 0원 (전기료 제외) | 무료 한도 안에서 0원 |
| 컴퓨터 | 메모리 16GB 이상 | GitHub Actions를 쓰면 필요 없음 |
| 기사 데이터 | 밖으로 나가지 않음 | Google 제품 개선에 쓰이고 사람이 검토할 수 있음 |
| 주의할 점 | 하루치 분석에 8~10분 (M1 기준) | 서버 혼잡이나 요청 제한으로 실패할 수 있음 |

메모리가 16GB보다 적거나 컴퓨터를 켜 두기 어렵다면 클라우드를 쓰세요.

## 최소 사양

| | 로컬 | 클라우드 (내 컴퓨터에서 실행할 때) |
|---|---|---|
| 운영체제 | Apple Silicon Mac | macOS, Linux, Windows |
| 메모리 | **16GB** | 제한 없음 |
| 디스크 여유 | **20GB** | 100MB |
| Python | 3.12 이상 (`uv`가 준비) | 같음 |

- 직접 확인한 환경은 **M1, 메모리 16GB, macOS 26.2** 하나입니다. 나머지는 같은 코드가 동작할 것으로 예상하지만 시험하지 않았습니다.
- 로컬 모델 파일은 7.2GB이고 실행 중 메모리를 약 7.8GB 씁니다. 메모리가 부족하면 스왑 때문에 디스크를 수 GB 더 쓸 수 있습니다.
- 디스크 여유가 6GB 아래로 내려가면 로컬 분석은 스스로 멈춥니다.
- 매일 자동 실행 스크립트는 macOS 전용입니다. 다른 운영체제에서는 GitHub Actions를 쓰거나 직접 예약하세요.

## 설치

### 1. 도구

| 도구 | 용도 | 필요한 경우 |
|---|---|---|
| [Git](https://git-scm.com/downloads) | 코드 내려받기 | 항상 |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Python과 라이브러리 설치 | 항상 |
| [Ollama](https://ollama.com/download) | 로컬 AI 실행 | 로컬만 |

macOS에서 [Homebrew](https://brew.sh)를 쓴다면:

```bash
brew install git uv
brew install ollama      # 로컬 방식만
```

다른 운영체제는 표의 링크에 있는 설치 안내를 따르세요.

### 2. 코드

```bash
git clone https://github.com/acceptor-gyu/investing-analyzer.git
cd investing-analyzer
uv sync
cp .env.example .env
```

기사가 잘 수집되는지 확인합니다. 키가 없어도 됩니다.

```bash
uv run python -m econ_brief --engine gemini --check-feeds
```

`[수집 실패] 0개`가 나오면 정상입니다.

### 3. AI 준비

**로컬:** 모델을 받습니다(7.2GB).

```bash
ollama serve                        # 터미널 하나에서 실행. Ollama 앱을 켜 두었다면 생략
ollama pull gemma4:12b-it-qat       # 다른 터미널에서 실행
```

받은 뒤에는 `ollama serve`를 꺼도 됩니다. 분석할 때 프로그램이 알아서 켜고 끕니다.

**클라우드:** [Google AI Studio](https://aistudio.google.com)에서 API 키를 만들어 `.env`에 넣습니다.

```
GEMINI_API_KEY=발급받은 키
```

요금이 나오지 않게 하려면 **결제 계정을 연결하지 않은 프로젝트**의 키를 쓰세요.

### 4. Slack

1. [Slack 앱 관리 페이지](https://api.slack.com/apps)에서 앱을 만듭니다.
2. **Incoming Webhooks**를 켜고 메시지를 받을 채널을 추가합니다. 나만 보는 채널을 권장합니다.
3. 만들어진 주소를 `.env`에 넣습니다.

```
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
```

`.env`에는 비밀 정보가 있으므로 공유하거나 커밋하지 마세요. Git에서는 이미 제외되어 있습니다.

## 사용법

아래 `local`을 `gemini`로 바꾸면 클라우드 방식으로 실행됩니다.

```bash
# 결과를 터미널에만 출력 (처음에는 이것부터)
uv run --env-file .env python -m econ_brief --engine local --dry-run

# 분석하고 Slack으로 발송
uv run --env-file .env python -m econ_brief --engine local
```

## 매일 자동 실행

### 클라우드: GitHub Actions

컴퓨터가 꺼져 있어도 매일 07:47(한국 시간)에 실행됩니다.

1. 이 저장소를 내 계정으로 포크합니다.
2. **Settings → Secrets and variables → Actions**에 `GEMINI_API_KEY`와 `SLACK_WEBHOOK_URL`을 등록합니다.
3. **Actions** 탭에서 워크플로를 활성화합니다.
4. `econ-brief` → **Run workflow**에서 `check-feeds`로 수집을 확인한 뒤 `send`로 발송을 확인합니다.

예약 실행은 늦어지거나 빠질 수 있습니다. 공개 저장소는 60일 동안 활동이 없으면 예약이 자동으로 꺼집니다. 시각은 `.github/workflows/brief.yml`에서 바꿉니다.

### 로컬: macOS

매일 06:30에 Mac을 깨워 실행합니다. 이 스크립트는 `config.toml`의 `[[trial.candidates]]`에 있는 **모든 모델을 비교 실행**합니다. 한 모델만 쓰려면 나머지 항목을 지우세요.

```bash
deploy/schedule.sh install      # 등록 (관리자 암호 필요)
deploy/schedule.sh status       # 상태와 최근 로그
deploy/schedule.sh uninstall    # 해제
```

- 전원을 연결하고 로그인한 상태로 잠자기에 두세요. 전원이 꺼졌거나 로그아웃했으면 실행되지 않습니다.
- `uninstall`은 Mac의 반복 깨우기 설정을 모두 지웁니다. 다른 용도로 설정한 것이 있으면 주의하세요.
- 결과는 `data/trial/`, 로그는 `~/Library/Logs/econ-brief.log`에 남습니다.
- 누적 성적은 `uv run python -m econ_brief.trial report`로 봅니다.

## 설정 바꾸기

모두 `config.toml`에 있습니다.

| 바꿀 것 | 항목 |
|---|---|
| 기사 출처 | `[[feeds]]` |
| 분야와 키워드 | `[sectors]` |
| 분야당 기사 수 | `max_per_sector` |
| AI 모델 | `[engines.local]`, `[engines.gemini]`의 `model` |

분야를 새로 추가하면 `src/econ_brief/analyze.py`의 `SYSTEM_PROMPT`에 그 분야에서 무엇이 긍정인지도 적어 주세요.

## 문제 해결

| 메시지 | 해결 |
|---|---|
| `GEMINI_API_KEY 가 없습니다` | `.env`에 키를 넣고 명령에 `--env-file .env`가 있는지 확인 |
| `SLACK_WEBHOOK_URL 이 없습니다` | 주소를 넣거나 `--dry-run`으로 실행 |
| `Ollama 호출 실패: HTTP Error 404` | `ollama pull gemma4:12b-it-qat`로 모델 설치 |
| `Ollama 를 시작할 수 없음` | Ollama 설치 여부 확인 |
| `디스크 여유가 ... 로컬 분석을 멈춤` | 디스크를 비우거나 앱을 닫아 스왑을 줄임 |
| `Gemini 호출 실패: HTTP 429` | 요청이 너무 잦음. 시간을 두고 다시 실행 |
| `Gemini 하루 무료 한도 초과` | 초기화된 뒤 실행하거나 다른 모델로 변경. `gemini-4-hydrogen`은 2026년 12월 기준 하루 20회이며 브리핑 한 번에 5~10회 사용 |
| `Gemini 호출 실패: HTTP 503` | Google 서버 혼잡. 나중에 다시 실행 |

## 구조

```
RSS 수집 → 분야별 선별 → AI 분석 → 인용 검증 → Slack
```

AI가 쓴 인용이 실제 기사에 없으면 버립니다. 근거가 하나도 남지 않으면 한 번 더 묻고, 그래도 없으면 중립으로 처리합니다. **인용이 맞아도 해석은 틀릴 수 있으니** 기사 링크를 함께 확인하세요.

```
config.toml               기사 출처, 키워드, 모델
src/econ_brief/
  collect.py              수집과 선별
  analyze.py              지시문과 인용 검증
  engines/                로컬과 Gemini 호출
  slack.py                메시지 작성과 발송
  trial.py, evaluate.py   방식 비교
deploy/schedule.sh        macOS 자동 실행
tests/                    uv run pytest
```

- [기술 선택 근거](docs/TECH_STACK.md)
- [모델 비교](docs/MODEL_COMPARISON.md)
- [개발 기록](docs/DEVLOG.md)
- [초기 설계 기록](docs/DECISIONS.md): 지금 구조와 다른 내용이 많습니다.

## 기사 이용 시 주의

기사의 저작권은 각 언론사에 있습니다. 이 프로그램은 RSS 요약을 분석해 혼자 보는 용도로 만들었습니다. 여러 사람에게 보내거나 공개하려면 각 매체의 약관을 먼저 확인하세요. 연합인포맥스와 매일경제의 이용약관은 아직 확인하지 못했습니다. Gemini 방식에서는 매일경제를 자동으로 제외하며, 이유는 [개발 기록](docs/DEVLOG.md)에 있습니다.

## 라이선스

코드는 [MIT 라이선스](LICENSE)로 공개합니다. 기사와 AI 모델에는 각 제공자의 조건이 적용됩니다.
