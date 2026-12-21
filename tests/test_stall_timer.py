"""멈춤 감시 타이머: '주가 감시'가 끝날 때마다 30분 타이머를 새로 감고, 30분 동안 다음 실행이 끝나지 않았는데
실행 중인 것도 없으면 다시 시작하고 알림 이슈를 남김 (2026-12-04, 12-08 이어달리기가 끊겨 몇 시간 멈춤)."""
import json
import os
import subprocess
import textwrap
from pathlib import Path

# run list는 실제 jq로 --jq 식을 적용, workflow run·api 호출은 기록
FAKE_GH = """#!/bin/bash
echo "$*" >> "$CALLS"
case "$*" in
  *"run list"*) while [ $# -gt 0 ]; do [ "$1" = "--jq" ] && { echo "$RUNS" | jq "$2"; exit; }; shift; done ;;
  *"issues"*) echo 7 ;;
esac
"""


def _timer(tmp_path, statuses, minutes=30):
    text = Path(".github/workflows/stall-timer.yml").read_text(encoding="utf-8")      # 자동 검사 환경에는 yaml 모듈이 없어 글자로 잘라 냄
    script = textwrap.dedent(text.split("        run: |\n", 1)[1])
    for name, body in {"gh": FAKE_GH, "sleep": '#!/bin/bash\necho "sleep $1" >> "$CALLS"\n'}.items():     # 30분 대기는 건너뜀
        f = tmp_path / name
        f.write_text(body)
        f.chmod(0o755)
    calls = tmp_path / "calls"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CALLS": str(calls), "GITHUB_REPOSITORY": "o/r",
           "WAIT_MINUTES": str(minutes), "OWNER": "o", "RUNS": json.dumps([{"status": s} for s in statuses])}
    r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    return calls.read_text()


def test_stalled_chain_is_restarted_and_alerted(tmp_path):
    for statuses in ([], ["queued"]):          # 12/04: 예약이 빠져 아무 실행도 없음 / 12/08: '대기 중'으로 굳은 실행만 있음
        calls = _timer(tmp_path, statuses)
        assert "workflow run monitor.yml" in calls and "--ref main" in calls
        assert "repos/o/r/issues -f title=" in calls and "issues/7 -X PATCH -f state=closed" in calls
        (tmp_path / "calls").unlink()


def test_running_monitor_is_left_alone(tmp_path):
    calls = _timer(tmp_path, ["in_progress", "queued"])
    assert "workflow run" not in calls and "issues" not in calls


def test_market_timer_restarts_after_shorter_wait(tmp_path):
    calls = _timer(tmp_path, ["queued"], minutes=8)
    assert "sleep 480" in calls and "workflow run monitor.yml" in calls
