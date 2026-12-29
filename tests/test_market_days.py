"""거래소 휴장일: 한투에서 하루 한 번 받아 쌓음 (임시 공휴일에도 단일가매매 종료일이 맞게)."""
import json
from datetime import date, datetime

import pytest

import monitor
from core import db, feed, kis


@pytest.fixture()
def tmpdb(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init_db()


def test_market_days_are_merged(tmpdb, monkeypatch):
    rows = [{"bass_dt": "20270104", "opnd_yn": "Y"}, {"bass_dt": "20270105", "opnd_yn": "N"}]
    monkeypatch.setattr(kis, "_get", lambda path, tr, params: {"output": rows})
    db.set_state("market_days", json.dumps({"2026-11-01": False, "2026-12-31": False, "2027-01-05": True}))
    feed.sync_market_days(date(2027, 1, 4))
    assert json.loads(db.get_state("market_days")["value"]) == {      # 한 달 지난 것은 지우고, 새로 생긴 휴장일은 덮어씀
        "2026-12-31": False, "2027-01-04": True, "2027-01-05": False}
    monkeypatch.setattr(kis, "_get", lambda *a: {})
    with pytest.raises(kis.KisError):
        feed.sync_market_days(date(2027, 1, 5))
    assert "2027-01-05" in db.get_state("market_days")["value"]       # 못 받아도 받아 둔 것은 그대로


def test_asked_once_a_day_even_if_it_fails(tmpdb, monkeypatch):
    asked = []
    monkeypatch.setattr(kis, "enabled", lambda: True)
    monkeypatch.setattr(feed, "is_market_window", lambda now: False)

    def fail(day):
        asked.append(day)
        raise kis.KisError("500")
    monkeypatch.setattr(feed, "sync_market_days", fail)
    c = monitor.Collector("X", monitor.logging.getLogger("t"))
    c.daily_synced_on = date(2027, 1, 4)
    for h in (0, 6, 7, 8, 23):
        now = datetime(2027, 1, 4, h, 30)
        c.last_news_at = c.last_investor_at = now
        c.eod_theme_on = c.eod_daily_on = c.eod_traders_on = c.overseas_on = now.date()
        c.collect_context(now)
    assert asked == [date(2027, 1, 4)]
