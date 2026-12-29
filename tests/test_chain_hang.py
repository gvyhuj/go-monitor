"""이어달리기(chain): 대기 뒤 gh 호출이 응답 없이 멈추면 작업 20분 제한에 걸려 다음 실행이 예약되지 않음
(2026-12-04 04:03 KST 멈춤 → 09:16까지 실행 없음). gh 호출이 멈춰도 끊고 다시 시도해 예약해야 함."""
import os
import subprocess
import textwrap
from pathlib import Path

# run list는 응답 없이 멈추고, workflow run은 첫 번째만 멈춘 뒤 두 번째에 성공
FAKE_GH = """#!/bin/bash
case "$*" in
  *"run list"*) exec /bin/sleep 100 ;;
  *"workflow run"*)
    if [ ! -e "$CALLS.first" ]; then touch "$CALLS.first"; exec /bin/sleep 100; fi
    echo "$*" >> "$CALLS" ;;
esac
"""


def test_hung_gh_still_schedules_next_run(tmp_path):
    text = Path(".github/workflows/monitor.yml").read_text(encoding="utf-8")
    block = text.split("      - name: 다음 실행 예약\n", 1)[1].split("        run: |\n", 1)[1]
    script = textwrap.dedent(block).replace("timeout 60 ", "timeout 1 ")     # 시험에서는 1초 만에 끊음
    for name, body in {"gh": FAKE_GH, "sleep": "#!/bin/bash\n"}.items():     # 대기(sleep)는 건너뜀
        f = tmp_path / name
        f.write_text(body)
        f.chmod(0o755)
    calls = tmp_path / "calls"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CALLS": str(calls),
           "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1"}
    r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "workflow run monitor.yml" in calls.read_text()


# run list는 실제 jq로 --jq 식을 적용해 돌려줌 (RUNS에 든 실행 목록). 예약할 때마다 새 실행(100, 101, …)이 생기고,
# NO_JOBS에 든 실행은 작업이 만들어지지 않음 (GitHub에서 굳은 실행)
FAKE_GH_JQ = """#!/bin/bash
case "$*" in
  *"/jobs"*) id=${2%/jobs}; id=${id##*/}; case " $NO_JOBS " in *" $id "*) echo 0 ;; *) echo 1 ;; esac ;;
  *"run list"*)
    n=$(grep -c "workflow run monitor.yml" "$CALLS" 2>/dev/null)
    while [ $# -gt 0 ]; do [ "$1" = "--jq" ] && { echo "$RUNS" | jq --argjson n "${n:-0}" \
      '. + [range($n) | {databaseId: (100 + .), status: "queued", createdAt: (now | todate)}]' | jq "$2"; exit; }; shift; done ;;
  *"workflow run"*) echo "$*" >> "$CALLS" ;;
esac
"""


def _chain(tmp_path, runs, no_jobs=""):
    from datetime import datetime, timedelta, timezone
    text = Path(".github/workflows/monitor.yml").read_text(encoding="utf-8")
    script = textwrap.dedent(text.split("      - name: 다음 실행 예약\n", 1)[1].split("        run: |\n", 1)[1])
    for name, body in {"gh": FAKE_GH_JQ, "sleep": "#!/bin/bash\n"}.items():
        f = tmp_path / name
        f.write_text(body)
        f.chmod(0o755)
    ago = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
    import json
    data = json.dumps([{"databaseId": i, "status": s, "createdAt": ago(m)} for i, s, m in runs])
    calls = tmp_path / "calls"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CALLS": str(calls),
           "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1", "RUNS": data, "NO_JOBS": no_jobs}
    r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    return calls.read_text() if calls.exists() else ""


def test_stuck_queued_run_does_not_block_next_run(tmp_path):
    # 2026-12-08: 19:24 UTC에 예약한 실행이 GitHub에서 '대기 중'으로 굳어(작업이 안 만들어짐) 다음 실행들이
    # "다른 실행이 이미 대기 중"이라며 예약하지 않아 05:55 KST부터 감시가 멈춤 → 오래된 대기 실행은 무시
    assert "workflow run monitor.yml" in _chain(tmp_path, [(1, "in_progress", 15), (2, "queued", 300)], "2")


def test_recent_queued_run_still_prevents_double_schedule(tmp_path):
    assert "workflow run monitor.yml" not in _chain(tmp_path, [(1, "in_progress", 15), (2, "queued", 5)])


def test_chain_starts_stall_timer(tmp_path):
    # 12/08: 'workflow_run'으로는 GitHub 기본 토큰이 예약한 실행이 끝나도 타이머가 안 생김 → 이어달리기가 타이머를 직접 시작
    assert "workflow run stall-timer.yml" in _chain(tmp_path, [(1, "in_progress", 1), (2, "queued", 1)])


def test_recovery_run_ignores_previous_stalled_queue(tmp_path):
    assert "workflow run monitor.yml" in _chain(tmp_path, [(1, "in_progress", 3), (2, "queued", 32)], "2")


def test_run_without_jobs_is_replaced_right_away(tmp_path):
    # 2026-12-29 09:46·10:31: 방금 예약한 실행에 작업이 안 만들어져 8분 뒤 멈춤 감시가 살릴 때까지 갱신이 멈춤 → 바로 하나 더 예약
    calls = _chain(tmp_path, [(1, "in_progress", 3)], "100")
    assert calls.count("workflow run monitor.yml") == 2


def test_healthy_next_run_is_scheduled_once(tmp_path):
    assert _chain(tmp_path, [(1, "in_progress", 3)]).count("workflow run monitor.yml") == 1


def test_recent_run_without_jobs_does_not_block_next_run(tmp_path):
    # 굳은 실행 대신 시작한 실행이 끝날 때(3분쯤 뒤) 굳은 실행을 '대기 중'으로 세어 이어달리기가 끊기지 않게
    assert "workflow run monitor.yml" in _chain(tmp_path, [(1, "in_progress", 3), (2, "queued", 4)], "2")
