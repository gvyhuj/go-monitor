"""사이트 '목록에서 삭제'(hide): 같은 매체·같은 제목이 두 번 들어와(번호가 다름) 한 줄로 보이는 기사는 둘 다 숨겨야 함.
2026-12-09: 삭제 요청 2건이 같은 기사 한 건만 숨겨, 같은 줄로 보이던 다른 한 건이 그대로 남음."""
import logging

import pytest

from core import articles, db

NAME = "가나광학"


@pytest.fixture()
def tmpdb(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(articles, "company_name", lambda: NAME)
    db.init_db()


def test_hide_covers_duplicate_shown_as_one_line(tmpdb):
    import cloud_job
    t = f"제63회 무역의 날 충북 기념식 개최 {NAME}"
    # 시각이 같으면 묶음 번호(group_stories)는 나중에 들어온 쪽(s9…), 목록 대표(article_rows)는 번호가 앞선 쪽(s4…)
    with db.connect() as conn:
        for aid in ("s4bd01", "s9dup"):
            conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES (?, '000', '2026-12-09T18:04', "
                         "'충청일보', ?, '')", (aid, t))
    shown = [a for a in articles.article_rows("000") if a["title"] == t]
    assert [a["id"] for a in shown] == ["s4bd01"]
    cloud_job.apply_inbox({"type": "hide", "id": shown[0]["id"]}, logging.getLogger("t"))
    assert [a["id"] for a in articles.article_rows("000") if a["title"] == t] == []
