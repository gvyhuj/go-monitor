"""장중 외국인·기관 추정치(한투 추정가집계): 새 집계가 나올 무렵에만 묻고, 어제 값은 쓰지 않음 (2026-12-28)."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from core import db, feed, kis

DAY = "2026-10-29T"


def _row(slot, foreign, organ):
    return {"bsop_hour_gb": str(slot), "frgn_fake_ntby_qty": str(foreign), "orgn_fake_ntby_qty": str(organ), "sum_fake_ntby_qty": "0"}


@pytest.fixture()
def est(monkeypatch):
    state, asked = {}, []
    monkeypatch.setattr(feed, "get_state", lambda k: {"value": state[k]} if k in state else None)
    monkeypatch.setattr(feed, "set_state", state.__setitem__)
    est.rows = []

    def get(path, tr, params):
        asked.append(tr)
        if isinstance(est.rows, Exception):
            raise est.rows
        return {"output2": est.rows}
    monkeypatch.setattr(kis, "_get", get)

    def run(hhmm, rows=None):
        """그 시각에 한 번 돌림 → (물었는지, 저장된 값)"""
        if rows is not None:
            est.rows = rows
        n, now = len(asked), datetime.fromisoformat(DAY + hhmm)
        if feed.investor_est_due("000001", now):
            feed.sync_investor_est("000001", now)
        s = json.loads(state.get("investor_est:000001", "{}"))
        return len(asked) - n, s.get("slot"), s.get("foreign"), s.get("organ")
    return run


def test_asks_only_around_new_slots(est):
    assert est("09:20", [_row(5, 999, 999)])[0] == 0                  # 첫 집계 전
    assert est("09:31") == (1, None, None, None)                     # 아직 어제 다섯 번째 값 → 버림
    assert est("09:35")[0] == 0                                       # 10분 안에는 다시 묻지 않음
    assert est("09:42", [_row(1, -300, 0)]) == (1, 1, -300, None)    # 기관은 10시 집계부터
    assert est("09:55")[0] == 0                                       # 받은 뒤에는 다음 집계까지 묻지 않음
    assert est("11:21", [_row(1, -300, 0), _row(2, -300, 50), _row(3, 8000, -1200)]) == (1, 3, 8000, -1200)
    assert est("13:10")[0] == 0


def test_failure_keeps_value_and_waits(est):
    est("11:21", [_row(3, 8000, -1200)])
    with pytest.raises(kis.KisError):
        est("13:21", kis.KisError("500"))
    assert est("13:25", [_row(4, 9000, 0)]) == (0, 3, 8000, -1200)
    assert est("13:32") == (1, 4, 9000, 0)
