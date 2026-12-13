"""날이 바뀔 때(0시) 투자자별 순매수는 지난 거래일 값이 비었을 때만 물음.

평일엔 15:40부터 한 시간마다 받아 지난 거래일 확정분이 이미 있음. 0시 한 번 묻는 조회가 한투 500으로
실패하자 마지막 성공이 하루 전이라 바로 '수집 실패' 알림이 감 (2026-12-14 00:01 #282, 10/25 00:06 #38)."""
from __future__ import annotations

import logging
from datetime import datetime

import pytest

import monitor
from core import feed, macro


@pytest.fixture()
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(monitor.Collector, "_safe", lambda self, what, fn, *a, **k: seen.append(what))
    monkeypatch.setattr(monitor.Collector, "peer_trader_codes", lambda self: [])
    monkeypatch.setattr(macro, "basket_universe", lambda: ["x"])
    monkeypatch.setattr(macro, "themes_age_days", lambda code: 0)
    monkeypatch.setattr(feed, "is_market_window", lambda now: False)
    return seen


@pytest.mark.parametrize("now, stale, asked", [
    (datetime(2026, 12, 14, 0, 1), False, False),     # 월 0시, 금요일 값 있음 → 묻지 않음
    (datetime(2026, 10, 25, 0, 6), False, False),     # 일 0시도 같음
    (datetime(2026, 12, 14, 0, 1), True, True),       # 지난 거래일 값이 비었으면 물음
])
def test_midnight_investor_only_when_missing(calls, monkeypatch, now, stale, asked):
    monkeypatch.setattr(feed, "investor_stale", lambda code, today: stale)
    monitor.Collector("000001", logging.getLogger("t")).collect_context(now)
    assert ("투자자별 순매수" in calls) == asked
