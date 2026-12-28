"""백업 복원 시험: 새 기사가 없는 것(정상)과 기사 수집이 멈춘 것(고장)을 구분."""
from __future__ import annotations

from datetime import datetime

import pytest

import check_backup
from core import articles, collect_status, db, naver, sitebuild

NOW = datetime(2026, 12, 21, 16, 50)


@pytest.fixture
def backup(tmp_path, monkeypatch):
    """마지막 기사가 11일 전인 기록을 암호화된 백업으로 만듦 (시세는 오늘까지 있음)."""
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "monitor.db")
    db.init_db()
    with db.connect() as conn:
        conn.execute("INSERT INTO daily_bars(symbol,date,open,high,low,close,volume) VALUES ('X','2026-12-21',1,1,1,1,1)")
        conn.execute("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume) VALUES ('X','2026-12-21T15:30',1,1,1,1,1)")
        conn.execute("INSERT INTO articles(id,symbol,ts,title,category,first_seen) "
                     "VALUES ('a','X','2026-12-10T18:46','가나광학 소식','언론 분석','2026-12-10T18:50')")

    def make():
        sitebuild.backup_db(tmp_path / "monitor.db", tmp_path / "bk", "key")
        return check_backup.check(tmp_path / "bk" / "monitor.db.enc", "key", NOW.date())
    return make


def test_no_new_articles_is_not_a_problem(backup):
    collect_status.mark("이 종목 기사", True, at="2026-12-21T16:40:00")
    assert backup() == []


def test_stopped_article_collection_is_a_problem(backup):
    collect_status.mark("이 종목 기사", True, at="2026-12-19T09:00:00")
    collect_status.mark("이 종목 기사", False, "접속 실패", at="2026-12-21T16:40:00")
    problems = backup()
    assert len(problems) == 1 and "기사 수집" in problems[0] and "2026-12-19" in problems[0]


def test_missing_collection_record_is_a_problem(backup):
    problems = backup()
    assert len(problems) == 1 and "기사 수집" in problems[0]


def test_empty_news_list_counts_as_failure(backup, monkeypatch):
    """네이버가 오류 없이 빈 목록을 주면(형식 변경 등) 수집 성공으로 치지 않음."""
    monkeypatch.setattr(naver, "_json", lambda *a, **k: [])
    with pytest.raises(naver.DataSourceError):
        articles.sync_articles("X")
