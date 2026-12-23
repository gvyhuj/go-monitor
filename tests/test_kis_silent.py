"""한투가 응답하지 않는 동안 계속 묻느라 한 실행이 10분 넘게 걸리던 문제 (2026-12-23: 분석 단계만 488초)."""
import pytest

from core import kis


@pytest.fixture
def clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(kis.time, "monotonic", lambda: t[0])
    monkeypatch.setattr(kis.time, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(kis, "_SILENT", [0, 0.0], raising=False)
    monkeypatch.setattr(kis, "_LAST", [0.0])
    return t


def _server(monkeypatch, clock, answer):
    asked = []

    def once(path, tr_id, params):
        asked.append(path)
        return answer(path)
    monkeypatch.setattr(kis, "_get_once", once)
    return asked


def test_silent_kis_is_not_asked_again_and_again(monkeypatch, clock):
    def silent(path):
        clock[0] += 10
        raise kis.KisError(f"{path}: URLError: <urlopen error timed out>")
    asked = _server(monkeypatch, clock, silent)
    start = clock[0]
    for _ in range(23):
        with pytest.raises(kis.KisError):
            kis._get("/x", "T", {})
    assert len(asked) == 4 and clock[0] - start < 60
    clock[0] += kis.SILENT_REST                 # 쉬고 나면 다시 물음
    asked = _server(monkeypatch, clock, lambda p: {"ok": 1})
    assert kis._get("/x", "T", {}) == {"ok": 1} and len(asked) == 1


def test_an_answer_resets_the_count(monkeypatch, clock):
    """응답이 온 오류(거절)나 정상 응답이 사이에 있으면 쉬지 않음."""
    def mixed(path):
        if path == "/ok":
            return {}
        raise kis.KisError(f"{path} 400: 거절" if path == "/no" else f"{path}: TimeoutError: timed out")
    asked = _server(monkeypatch, clock, mixed)
    for path in ("/x", "/ok", "/x", "/no", "/x", "/ok"):
        try:
            kis._get(path, "T", {})
        except kis.KisError:
            pass
    assert asked == ["/x", "/x", "/ok", "/x", "/x", "/no", "/x", "/x", "/ok"]
