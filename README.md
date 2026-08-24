# 🌙 investing analyzer

새벽 시간대(KST 23:30 ~ 06:00) 국내·해외 경제/시황 소스에서 기사를 수집하고,
**Claude Code**로 분야별(반도체·암호화폐·금리/환율·에너지·빅테크 등) 긍/부정 신호를
근거와 함께 분석·시각화한 뒤, 결과를 **Slack**으로 알려주는 로컬 배치 소프트웨어.

---

## 핵심 설계 결정

| 항목 | 결정 | 이유 |
|------|------|------|
| 실행 환경 | 로컬 Docker (단일 호스트) | 개인용·경량 |
| 분석 엔진 | **Claude Code CLI (호스트에서 실행)** | 구독 요금제 사용, API 추가 비용 없음, 컨테이너 OOM 회피 |
| 인증 | Claude Code **OAuth**(구독 크레딧) | API 키 종량제 회피 — 추가 과금 없음 |
| DB | **SQLite 파일** (`data/app.db`) | 별도 DB 컨테이너 불필요, 중복 방지·집계에 충분 |
| 컨테이너↔호스트 연결 | **파일 큐** (공유 볼륨 `./data`) | 결합도 최소, 디버깅 용이 |
| IaC | Docker Compose + Makefile | 이 규모엔 Terraform은 과함 |
| 모니터링 | Micrometer → Prometheus → Grafana | 배치 헬스·수집량·분석 성공률 |

> **왜 Claude Code를 호스트에서 도나요?**
> Claude Code는 최소 4GB RAM을 요구해 컨테이너 안에서 OOM 위험이 있고,
> 호스트에 이미 로그인된 `~/.claude` 인증을 그대로 쓰면 토큰 볼륨 마운트 삽질이 사라집니다.
> 무거운 분석만 호스트로 빼고, 나머지(스크래핑·Slack·모니터링)는 컨테이너에 둡니다.

---

## 아키텍처

```
┌──────────────────────── 호스트 (로컬 PC) ────────────────────────┐
│                                                               │
│  claude (Claude Code CLI, 구독 OAuth 로그인됨)                    │
│    ├─ Skill(/analyze) : 분석 로직·출력 형식                        │
│    ├─ PostToolUse hook: signals.json 스키마 검증                 │
│    └─ Stop hook       : 분석 직후 Slack 발송 (정상 경로)            │
│                                                                │
│  watcher 스크립트 ── ./data 감시 → analyze.ready 감지 시 claude 실행 │
│    └─ claude 실행 자체 실패/타임아웃 시 Slack 경보 (세션 밖 실패)        │
│         │                                                      │
│  ┌──────┴──── docker compose ──────────────────────────────┐   │
│  │  [app]        Kotlin/Spring Boot                        │   │
│  │    ├─ 스크래퍼(RSS 우선) + 스케줄러                           │   │
│  │    ├─ articles.md + analyze.ready 생성                   │   │
│  │    └─ Micrometer 메트릭 (/actuator/prometheus)            │   │
│  │  [prometheus]  메트릭 수집 + 배치 헬스 감시                   │   │
│  │  [grafana]     대시보드 + 무응답 경보 (최종 안전망)             │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  공유 볼륨 ./data : articles.md · signals.json · report.html      │
│                     *.ready / *.done / *.failed · app.db        │
└─────────────────────────────────────────────────────────────────┘
```

> **알림 책임 분리**: app은 알림을 하지 않습니다. 정상 알림은 Claude 세션의
> Stop hook이, 세션이 아예 안 뜨는 실패는 watcher가, 그마저 놓친 경우는
> 모니터링이 잡는 **3중 방어** 구조입니다.

### 야간 흐름 (파일 큐 + hook)

```
1. [app]      23:30~05:30  30분마다 스크래핑 → SQLite로 중복 제거 후 누적
2. [app]      배치 시각(예: 03:00) 누적분 → data/articles.md + data/analyze.ready 생성
3. [watcher]  analyze.ready 감지 → claude -p "/analyze @data/articles.md"
4. [claude]   분석 → signals.json 작성
                → PostToolUse hook: 스키마 검증 (깨지면 Claude가 즉시 수정)
                → report.html 생성
                → Stop hook: signals.json 요약 + report.html 링크 Slack 발송  ✅ 정상 알림
5. [watcher]  claude 실행이 실패/타임아웃 → Slack 경보                        ⚠️ 세션 밖 실패
6. [monitor]  배치 시각 지났는데 신호 없음(수집 0건/무응답) → Grafana 경보     🛡️ 최종 안전망
```

**3중 방어 요약**

| 계층 | 담당 | 잡는 실패 |
|------|------|-----------|
| Stop hook (Claude 세션 내부) | 정상 결과 알림 | — (성공 경로) |
| watcher (호스트) | 세션 밖 실패 감지 | claude 미실행·인증 만료·타임아웃 |
| 모니터링 (Grafana) | 무응답 감지 | 배치 자체가 안 돎·수집 0건 |

---

## 디렉토리 구조

```
econ-brief/
├─ .gitignore
├─ README.md
├─ .env.example
├─ CLAUDE.md                    # 분석 상시 규칙 (분야·신호 척도·인용 규칙)
├─ Makefile                     # setup / up / watch / logs
├─ docker-compose.yml           # app + prometheus + grafana
├─ app/
│  ├─ Dockerfile
│  └─ src/main/kotlin/...        # 스크래퍼·스케줄러·메트릭 (알림 없음)
├─ .claude/
│  ├─ skills/analyze/           # /analyze Skill (분석 로직·출력 형식)
│  └─ hooks/
│     ├─ validate-signals.sh    # PostToolUse: signals.json 스키마 검증
│     └─ notify-slack.sh        # Stop: 분석 결과 Slack 발송
├─ scripts/
│  ├─ watch.sh                  # 호스트 워처 (analyze.ready 감시 + 실패 경보)
│  └─ slack.sh                  # Slack 발송 공통 함수 (hook·watcher 공유)
├─ monitoring/
│  ├─ prometheus/prometheus.yml
│  └─ grafana/provisioning/     # datasource + dashboard + 무응답 alert (as code)
└─ data/                        # 런타임 산출물 (git 무시, .gitkeep만 커밋)
   └─ .gitkeep
```

---

## 사전 요구사항

- Docker / Docker Compose
- **호스트에 Claude Code CLI 설치 + OAuth 로그인**
  ```bash
  # 설치 후 최초 1회 로그인 (브라우저 OAuth)
  claude            # /login 또는
  claude setup-token
  ```
  > OAuth 토큰은 수 주~수 개월 만료. 배치가 인증 실패로 죽을 수 있으니
  > watcher가 실패를 감지해 Slack 경보를 보냅니다.
- (선택) `inotify-tools` — watcher가 폴링 대신 파일 이벤트 감시할 때

---

## 빠른 시작

```bash
cp .env.example .env          # SLACK_WEBHOOK_URL 등 채우기
make setup                    # claude 설치 확인, ./data 준비, .env 검증
make up                       # app + prometheus + grafana 기동
make watch                    # (호스트) analyze.ready 감시 데몬 시작
```

| 명령 | 설명 |
|------|------|
| `make setup` | 사전조건 검증 (claude CLI, .env, data 디렉토리) |
| `make up` | compose 기동 (app + 모니터링) |
| `make watch` | 호스트 워처 실행 (분석 트리거 담당) |
| `make logs` | app 로그 tail |
| `make down` | 전체 중지 |

---

## 설정 (.env)

| 변수 | 설명 |
|------|------|
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL |
| `SCRAPE_CRON` | 스크래핑 주기 (기본 23:30~05:30, 30분) |
| `ANALYZE_TRIGGER_TIMES` | 분석 배치 시각 (예: `03:00,06:00`) |
| `CLAUDE_MAX_TURNS` | 새벽 루프 토큰 폭주 방지 가드레일 |
| `SECTORS` | 분석 대상 분야 목록 |

---

## 데이터 소스

법적·차단 리스크를 줄이기 위해 **RSS/API를 우선** 사용합니다. (국내 언론사는 스크래핑에 민감)

- 해외: Reuters, CNBC, MarketWatch, Investing.com, Yahoo Finance (RSS)
- 국내: 한경, 매경, 이데일리, 연합인포맥스 (RSS)
- 데이터: FRED, Alpha Vantage (무료 티어)

각 소스 추가 전 `robots.txt` / 이용약관 확인.

---

## 분석 산출물

- **`signals.json`** — 구조화 데이터 (Slack 요약·시각화의 소스)
  ```json
  {
    "date": "2026-08-24",
    "sectors": [
      { "name": "반도체", "signal": 2, "sentiment": "positive",
        "evidence": [{ "source": "Reuters", "quote": "...", "reason": "..." }],
        "comment": "..." }
    ]
  }
  ```
- **`report.html`** — 분야별 신호 게이지/색상 + 근거 카드 (의존성 없는 단일 파일)

---

## Claude Code 자동화 활용

분석 세션 내부는 Claude Code의 기능으로 자동화한다. (스크래핑→분석 트리거는
hook이 아니라 파일 큐+watcher가 담당 — hook은 Claude 세션 안에서만 발화하므로)

| 기능 | 위치 | 역할 |
|------|------|------|
| **Skill** `/analyze` | `.claude/skills/analyze/` | 분석 로직·신호 척도·출력 형식을 번들화. 매번 긴 프롬프트 대신 한 줄 호출 |
| **CLAUDE.md** | 루트 | 분야 목록·`-3~+3` 척도·"근거는 원문 인용" 등 상시 규칙 |
| **PostToolUse hook** | `.claude/hooks/validate-signals.sh` | `signals.json` 작성 직후 스키마 검증. 깨지면 결과가 Claude에 주입되어 즉시 수정 (결정론적 = 100% 실행) |
| **Stop hook** | `.claude/hooks/notify-slack.sh` | 분석 종료 시 결과 요약 Slack 발송 (정상 알림 경로) |
| (선택) **Subagent** | `.claude/agents/` | 기사량이 많아지면 분야별 병렬 분석. 초기엔 미도입 |

> hook은 **결정론적**이라 규칙을 100% 강제한다. "매번 signals.json 검증"처럼
> 반드시 지켜야 할 규칙은 CLAUDE.md 지시(권고, ~80%)가 아니라 hook으로 건다.

---

## 모니터링

- **메트릭**: `scrape.articles`(소스별 수집량), `analysis.duration`, `slack.sent`, 마지막 실행 시각
- **Grafana**: 소스별 수집·분석 성공/실패·Slack 발송률·배치 헬스체크 (provisioning으로 코드화)
- **3중 방어 알림**:
    - 정상 결과 → **Stop hook**이 Slack 발송
    - 세션 밖 실패(claude 미실행·인증 만료·타임아웃) → **watcher**가 Slack 경보
    - 무응답(배치 미실행·수집 0건) → **Grafana** alert (최종 안전망)

---

## 비용·한도 주의

- OAuth 구독 인증이므로 **API 종량 과금 없음**. 단, **무제한 아님** — 구독 rate limit 적용.
- ⚠️ **헤드리스 별도 풀 주의**: `claude -p` 헤드리스 배치는 인터랙티브 사용과
  **별도 주간 토큰 풀**에서 차감될 수 있음(2026년 변경). 매일 새벽 배치를 돌리므로
  설정 전 본인 플랜(Pro/Max)의 헤드리스 주간 한도를 반드시 확인할 것.
- Claude Code는 에이전트 루프라 토큰 소모가 클 수 있음 → `--max-turns` 가드레일 권장.
- 필터링으로 소수 기사만 분석에 넘겨 노이즈·토큰 절감.

---

## 로드맵

- [ ] b) Kotlin app 골격 (스크래퍼 → articles.md/ready 생성 + 메트릭. 알림 없음)
- [ ] c) analyze Skill + CLAUDE.md + report.html 샘플 + hook 스크립트
- [ ] a) compose + Makefile + watcher 스크립트

---

## 보안 메모

- `.env`, `secrets/`, `data/`, Claude 자격증명 파일은 `.gitignore`로 커밋 차단.
- **`.claude/`는 전체가 아니라 자격증명·상태 파일만 무시** — `skills/`·`hooks/`는
  프로젝트 자산이므로 커밋한다.
- OAuth 자격증명(`.credentials.json`) 유출 = 구독 노출. 절대 커밋 금지.
- hook 스크립트는 셸에서 실행되므로 신뢰할 수 있는 내용만 둘 것.
- 공식 Claude Code CLI를 직접 호출 (서드파티 래퍼 이미지 지양).