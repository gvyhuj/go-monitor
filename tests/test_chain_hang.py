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
