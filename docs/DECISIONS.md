# 설계 결정 기록 (DECISIONS)

이 문서는 econ-brief 설계 과정에서 내린 핵심 결정과 **그 근거**를 남긴다.
목적은 이후 작업(사람이든 Claude Code든)이 "왜 이렇게 만들었는지"를 다시
논의하지 않고 이어받게 하는 것이다. 각 항목은 결정 / 근거 / 트레이드오프 /
대안(기각 사유) 순으로 적는다.

> 요약 규칙은 `CLAUDE.md`, 전체 개요는 `README.md` 참고. 이 문서는 **배경**을 담는다.

---

## D1. 실행 환경 — 로컬 Docker Compose

**결정**: 로컬 단일 호스트에서 docker-compose 로 구동. 클라우드/오케스트레이션 없음.

**근거**: 개인용·경량 배치 도구. 새벽에 몇 개 소스를 긁어 분석 1~2회 도는 규모라
멀티노드·k8s 가 필요 없다. compose 자체가 이 규모의 IaC 로 충분하다.

**트레이드오프**: 이식성·확장성은 낮지만, 그 대가로 운영 단순성을 얻는다.

---

## D2. 분석 엔진 — Claude Code CLI, **호스트에서 실행**

**결정**: 분석은 Claude Code CLI 로 수행하되, **컨테이너 안이 아니라 호스트에서**
실행한다. app 컨테이너는 분석을 직접 하지 않고 트리거 파일만 만든다.

**근거**:
- Claude Code 는 최소 4GB RAM 을 요구해 컨테이너 안에서 OOM 위험이 있다.
  Docker Desktop 기본 메모리 한도와 충돌하기 쉽다.
- 호스트에 이미 로그인된 `~/.claude` 인증을 그대로 쓰면, 컨테이너에 토큰을
  볼륨 마운트하고 영속화하는 삽질이 사라진다.
- app 컨테이너 이미지에 Node.js + Claude Code 를 안 넣어도 되어 가벼워진다.
- 공식 CLI 를 직접 호출하므로 서드파티 래퍼 이미지의 리스크를 피한다.

**트레이드오프**: "compose up 하면 끝"이 아니라 "호스트에 Claude Code 설치"라는
수동 사전조건이 생긴다. → `make setup` 이 이를 검증하고 README 에 문서화해 완화.

**기각한 대안**: 컨테이너 내부 실행. IaC 완결성은 높지만 OOM·인증·이미지 비대화의
비용이 이 규모엔 과했다.

---

## D3. 인증 — OAuth 구독, API 키 아님

**결정**: Claude Code 를 **OAuth(Pro/Max 구독)** 로 인증한다. API 키를 쓰지 않는다.

**근거**: API 키는 종량 과금이지만, OAuth 는 구독 크레딧을 소모하므로 종량 과금이
없다. 개인 프로젝트의 비용 목표(추가 비용 최소화)에 맞는다.

**주의 (중요)**:
- 헤드리스 컨테이너에서 브라우저 OAuth 로그인은 안 된다. **최초 1회** 대화형으로
  인증(`claude` 로그인 또는 `claude setup-token`)해야 한다.
- OAuth 토큰은 수 주~수 개월 만료. 정확한 TTL 은 비공개. 새벽 배치가 어느 날
  인증 만료로 죽을 수 있으므로, **watcher 가 실패를 감지해 Slack 경보**를 보낸다(D7).
- **헤드리스 별도 풀 주의**: `claude -p` 헤드리스 사용은 인터랙티브 사용과 **별도
  주간 토큰 풀**에서 차감될 수 있다(2026년 변경). "구독이니 완전 무료"가 아니라
  "구독 안의 별도 주간 한도 소모"에 가깝다. 매일 배치를 돌리므로 실제 플랜의
  헤드리스 주간 한도를 반드시 확인할 것. `--max-turns` 가드레일로 폭주를 막는다.

---

## D4. 저장소 — DB 컨테이너 없이 SQLite 파일

**결정**: 별도 DB 컨테이너(postgres 등)를 두지 않는다. 필요 시 `data/app.db`
(SQLite 파일)만 사용한다.

**근거**: 로컬 단일 호스트·단일 사용자·새벽 배치 규모에서 postgres 는 과하다.
실제 필요한 건 (1) 기사 중복 방지, (2) 이력뿐인데 둘 다 파일로 충분하다.
- 중복 방지: 기사 URL 해시를 SQLite(또는 텍스트)에 저장 후 필터.
- 이력: `data/{날짜}/articles.md · signals.json · report.html` 폴더가 곧 이력.

SQLite 를 택한 이유: 컨테이너 없이 파일 하나, JDBC 로 바로 붙고, 나중에
"지난 7일 반도체 신호 추이" 같은 집계가 필요해지면 그대로 확장된다.

**트레이드오프**: 동시성·대용량엔 약하지만 이 워크로드엔 무관하다.

---

## D5. 컨테이너 ↔ 호스트 연결 — 파일 큐

**결정**: app(컨테이너)과 claude(호스트)는 **공유 볼륨 `./data` 의 파일로만** 통신한다.

**흐름**:
```
app  → data/articles.md + data/analyze.ready 생성
watcher(호스트) → analyze.ready 감지 → claude -p "/analyze @data/articles.md"
claude → data/signals.json + data/report.html 생성
```

**근거**: 결합도가 가장 낮다. 컨테이너가 호스트 프로세스를 직접 부르는 복잡한
연결(소켓·RPC) 없이, 파일 존재 여부만으로 단계가 이어진다. 모든 중간 산출물
(articles.md, signals.json)이 파일이라 눈으로 디버깅하기 쉽다.

**기각한 대안**: app 을 아예 호스트 JVM 에서 실행해 `ProcessBuilder` 로 claude 를
직접 호출. 가장 단순하지만 app 이 컨테이너 밖이라 도커화(격리·재현성) 이점을 잃는다.
파일 큐는 app 을 컨테이너에 남기면서 무거운 claude 만 호스트로 빼는 절충이다.

---

## D6. 알림 책임 — app 이 아니라 Claude Code hook

**결정**: 정상 결과 Slack 알림은 **app 이 하지 않고**, Claude 세션의 **Stop hook**
(`notify-slack.sh`)이 발송한다.

**근거**:
- app 이 report.html 을 폴링해 알림하던 원래 설계에서 **폴링 로직이 사라진다**.
  Claude 가 분석을 끝내는 순간 자기 손으로 알림을 트리거하니 감시 부품이 준다.
- 책임 경계가 깔끔: app=수집·트리거·메트릭 / Claude 세션=분석·검증·알림.
  분석한 주체가 결과를 바로 요약해 보내는 게 응집도가 높다(남의 산출물을 다시
  파싱하지 않음).

**중요한 구현 주의 (문서 확인 결과 정정)**:
- Stop hook 은 "작업 완료 시 1회"가 아니라 **Claude 가 응답을 마칠 때마다** 발화한다.
- SessionEnd hook 은 타입 무관 1.5초 예산을 공유해 네트워크 발송엔 부적합하다.
- 그래서 `notify-slack.sh` 는 **3중 가드**로 실제 발송을 "산출물이 새로 준비된
  순간 1회"로 제한한다: ① `stop_hook_active` 확인(재진입 방지) ② signals.json +
  report.html 둘 다 존재할 때만 ③ `.slack-sent` 마커로 중복 발송 차단.

---

## D7. 실패 감지 — 3중 방어

**결정**: 알림/실패 감지를 3계층으로 나눈다.

| 계층 | 담당 | 잡는 실패 |
|------|------|-----------|
| Stop hook (Claude 세션 내부) | 정상 결과 알림 | — (성공 경로) |
| watcher (호스트) | 세션 밖 실패 감지 | claude 미실행·인증 만료·타임아웃 |
| 모니터링 (Grafana) | 무응답 감지 | 배치 자체가 안 돎·수집 0건 |

**근거**: hook 은 Claude 세션이 실제로 떠야 발화한다. 따라서 "세션이 시작조차
못 한 실패"(watcher 죽음, 인증 만료로 claude 즉시 실패)는 hook 이 못 잡는다.
watcher 가 claude 실행 자체의 실패/타임아웃을 잡고, 그마저 놓친 경우(배치가 아예
안 돎)를 모니터링이 최종적으로 잡는다. hook 은 편하지만 만능이 아니라는 인식이 핵심.

---

## D8. 결정론적 규칙은 hook 으로 강제

**결정**: "signals.json 을 매번 스키마 검증" 같은 반드시 지킬 규칙은 CLAUDE.md
지시가 아니라 **PostToolUse hook**(`validate-signals.sh`)으로 건다.

**근거**: CLAUDE.md 지시는 권고라 모델이 약 80% 만 따른다. hook 은 결정론적이라
100% 실행된다. signals.json 은 시각화·Slack 의 데이터 소스이므로 스키마가 깨지면
파이프라인 전체가 깨진다 → 결정론적 강제가 필요하다. 검증 실패 시 `exit 2` +
stderr 로 이유를 반환하면 Claude 가 그 피드백을 받아 즉시 수정한다.

---

## D9. 데이터 소스 — RSS/API 우선

**결정**: 스크래핑보다 RSS/API 를 우선한다. 첫 구현은 RSS 2개(Reuters + 한경)로
뼈대를 검증하고 나머지는 설정으로 확장한다.

**근거**: 임의 HTML 스크래핑은 법적·차단 리스크가 있고, 특히 국내 언론사는
민감하다. RSS 는 안전하고 파싱이 안정적이다. 소스 추가 전 robots.txt/이용약관 확인.

---

## D10. 프레임워크 — Kotlin + Spring Boot

**결정**: app 은 Kotlin + Spring Boot. 스케줄링은 `@Scheduled`, 모니터링은
Actuator + Micrometer.

**근거**: 사용자 주력 언어가 Java/Kotlin. Micrometer→Prometheus→Grafana 로
메트릭을 코드 변경 없이 노출할 수 있어 "간단한 모니터링" 요구에 맞는다.

---

## D11. IntelliJ ↔ 배치 컨텍스트 공유는 파일로

**결정**: Claude.ai 대화 내용은 Claude Code CLI 에 자동 공유되지 않는다. 설계
맥락은 `CLAUDE.md`(세션마다 자동 로드) + `README.md` + 이 `docs/DECISIONS.md` 로
남겨 CLI 가 파일을 통해 이어받게 한다.

**근거**: Claude.ai(웹/앱)와 Claude Code CLI 는 메모리·대화 이력 저장소가 분리돼
있다. 유일하게 신뢰할 수 있는 공유 경로는 **레포 안의 파일**이다. IntelliJ 의
Claude Code 는 프로젝트 루트에서 실행되면 CLAUDE.md 를 자동으로 읽고, 나머지
문서는 `@파일` 참조나 인덱싱으로 참고한다. 그래서 인터랙티브(IDE)에서 튜닝한
Skill·hook·규칙이 새벽 배치의 `claude -p` 에서도 동일하게 작동한다.

---

## 로드맵 상태

- [x] 프로젝트 스캐폴딩: .gitignore, README, CLAUDE.md
- [x] c) analyze Skill + hooks(validate/notify) + settings.json + report 샘플
- [x] docs/DECISIONS.md (이 문서)
- [ ] b) Kotlin app 골격 (스크래퍼 → articles.md/ready 생성 + 메트릭. 알림 없음)
- [ ] a) compose + Makefile + watcher 스크립트