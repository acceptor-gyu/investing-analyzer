#!/bin/bash
# 일주일 시험을 매일 아침 실행하도록 등록하거나 해제한다.
#   deploy/schedule.sh install | uninstall | status
set -euo pipefail

LABEL="com.econ-brief.trial"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/econ-brief.log"
DOMAIN="gui/$(id -u)"

case "${1:-}" in
install)
  UV="$(command -v uv)"
  OLLAMA="$(command -v ollama)"
  [ -f "$ROOT/.env" ] || { echo ".env 가 없습니다."; exit 1; }
  # 다시 설치할 때는 우리가 만든 설정이므로 그대로 덮어쓴다.
  if [ ! -f "$PLIST" ] && pmset -g sched | grep -qi "repeating"; then
    echo "이미 반복 깨우기 설정이 있습니다. 덮어쓰지 않도록 멈춥니다:"
    pmset -g sched
    exit 1
  fi
  (cd "$ROOT" && "$UV" sync --locked)
  mkdir -p "$(dirname "$PLIST")"
  # 06:30 에 깨어나면 놓친 06:29 작업이 바로 실행된다.
  cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-is</string>
    <string>$UV</string><string>run</string><string>--no-sync</string>
    <string>--env-file</string><string>.env</string>
    <string>python</string><string>-m</string><string>econ_brief.trial</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$(dirname "$UV"):$(dirname "$OLLAMA"):/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>29</integer></dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST_END
  plutil -lint "$PLIST"
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  launchctl bootstrap "$DOMAIN" "$PLIST"
  echo "Mac 을 매일 06:30 에 깨우려면 관리자 암호가 필요합니다."
  sudo pmset repeat wakeorpoweron MTWRFSU 06:30:00
  echo "등록 완료. 로그: $LOG"
  ;;
uninstall)
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  sudo pmset repeat cancel
  echo "해제 완료"
  ;;
status)
  launchctl print "$DOMAIN/$LABEL" 2>/dev/null | grep -E "state|last exit|runs" || echo "등록되지 않음"
  pmset -g sched
  tail -20 "$LOG" 2>/dev/null || true
  ;;
*)
  echo "사용법: $0 install | uninstall | status"
  exit 1
  ;;
esac
