"""공개 1시간 뒤 변화(hour): 종목·KOSDAQ을 빼지 않고 따로, 늦은 기사는 마감까지, 평소 폭은 앞선 30거래일의 중앙값."""
from datetime import date, datetime, timedelta

import pytest

from core import db, observatory, yahoo


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init_db()
    with db.connect() as c:
        yield c


def fill(conn, days, last=0.0):
    """평소에는 1시간에 1%씩 오르고(09:00 = 100), 마지막 날만 분마다 last만큼 더."""
    d, n = date(2026, 6, 1), 0
    while n < days:
        if d.weekday() < 5:
            n += 1
            for sym, base, step in (("X", 100, 1 / 60 + (last if n == days else 0)), (yahoo.INDEX, 1000, 1 / 12)):
                rows = [(sym, (datetime(d.year, d.month, d.day, 9) + timedelta(minutes=m)).isoformat(timespec="minutes"), base + step * m) for m in range(391)]
                conn.executemany("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES(?,?,0,0,0,?,1,'naver')", rows)
                conn.execute("INSERT INTO daily_bars(symbol,date,close) VALUES(?,?,?)", (sym, d.isoformat(), rows[-1][2]))
        d += timedelta(days=1)
    return (d - timedelta(days=1)).isoformat()


def hour(conn, ts):
    rows = [{"id": "a1", "title": "가나광학 소식", "ts": ts, "kind": "ext", "steps": {}}]
    observatory.build(conn, "X", rows)
    observatory.add_hour(conn, "X", rows)
    return rows[0]["hour"]


def test_stock_and_market_are_kept_apart(conn):
    day = fill(conn, 40, last=0.05)
    h = hour(conn, f"{day}T10:00")
    at = lambda m: 100 + (1 / 60 + 0.05) * m
    assert h["own"] == pytest.approx(at(120) / at(59) - 1)          # 공개 직전 가격 → 1시간 뒤
    assert h["kq"] == pytest.approx((1000 + 10) / (1000 + 59 / 12) - 1)
    assert h["until"] is None
    assert h["usual"] == pytest.approx(102 / 101 - 1, abs=1e-4)      # 큰 움직임이 있던 그날은 평소에 넣지 않음


def test_after_1430_is_measured_to_the_close(conn):
    day = fill(conn, 40)
    h = hour(conn, f"{day}T14:50")
    assert h["until"] == "close"
    assert h["own"] == pytest.approx((100 + 390 / 60) / (100 + 349 / 60) - 1)
    assert h["usual"] == pytest.approx((100 + 390 / 60) / (100 + 350 / 60) - 1)


def test_before_open_uses_previous_close_to_ten(conn):
    day = fill(conn, 40)
    h = hour(conn, f"{day}T08:10")
    assert h["until"] == "open"
    assert h["own"] == pytest.approx(101 / 106.5 - 1)
    assert h["usual"] == pytest.approx(1 - 101 / 106.5)


def test_few_days_have_no_usual(conn):
    day = fill(conn, 5)
    h = hour(conn, f"{day}T10:00")
    assert h["own"] is not None and h["usual"] is None


def test_not_yet_one_hour(conn):
    day = fill(conn, 40)
    conn.execute("DELETE FROM minute_bars WHERE ts > ?", (f"{day}T10:20",))
    assert hour(conn, f"{day}T10:00")["own"] is None


def test_market_is_kept_when_the_stock_did_not_trade_in_the_last_minute(conn):
    day = fill(conn, 40)
    conn.execute("DELETE FROM minute_bars WHERE symbol='X' AND ts=?", (f"{day}T09:59",))
    assert hour(conn, f"{day}T10:00")["kq"] == pytest.approx((1000 + 10) / (1000 + 59 / 12) - 1)
    conn.execute("DELETE FROM minute_bars WHERE symbol='X' AND ts=?", (f"{day}T14:49",))
    assert hour(conn, f"{day}T14:50")["kq"] == pytest.approx((1000 + 390 / 12) / (1000 + 349 / 12) - 1)


def test_nine_sharp_is_measured_from_the_previous_close(conn):
    day = fill(conn, 40)
    h = hour(conn, f"{day}T09:00")          # 09:00 정각에는 '공개 직전 가격'이 없어 장 시작 전 기사처럼 잼
    assert h == hour(conn, f"{day}T08:10") and h["until"] == "open" and h["own"] is not None
