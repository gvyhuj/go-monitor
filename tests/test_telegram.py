from __future__ import annotations

import pytest

from core import db, telegram


def page(*posts):
    """t.me/s 미리보기 모양의 가상 페이지. posts: (id, UTC 시각, 글, 파일 이름)"""
    out = ""
    for pid, ts, text, file in posts:
        out += f'<div class="tgme_widget_message_wrap"><div data-post="ch/{pid}">'
        if text:
            out += f'<div class="tgme_widget_message_text js-message_text" dir="auto">{text}</div>'
        if file:
            out += f'<div class="tgme_widget_message_document_title accent_color" dir="auto">{file}</div>'
        if not text and not file:
            out += '<a class="tgme_widget_message_photo_wrap"><i class="tgme_widget_message_photo"></i></a>'
        out += f'<time datetime="{ts}"></time></div></div>'
    return out


def test_parse_text_file_and_kst():
    rows = telegram.parse(page((7, "2026-12-01T08:12:00+00:00", "마감 시황<br/>『제목』 &amp; 본문", ""),
                               (8, "2026-12-01T03:20:00+00:00", "", "증권사_이름_제목.pdf")), "ch")
    assert rows[0]["id"] == 7 and rows[0]["ts"] == "2026-12-01T17:12"      # UTC → 한국 시각
    assert rows[0]["text"] == "마감 시황\n『제목』 & 본문"
    assert rows[1]["file"] == "증권사_이름_제목.pdf" and rows[1]["text"] == ""


@pytest.fixture()
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "monitor.db")
    db.init_db()


def test_sync_starts_today_then_only_new(database, monkeypatch):
    # 채널 글 1~10, 한 쪽에 3개씩. 8~10이 오늘 글, 9는 그림만 (저장 안 함)
    class Day(telegram.datetime):
        @classmethod
        def now(cls, tz=None):
            return telegram.datetime(2026, 12, 1, 18, 0, tzinfo=tz)
    monkeypatch.setattr(telegram, "datetime", Day)
    posts = {i: (i, f"2026-11-{20 + i:02d}T01:00:00+00:00" if i < 8 else "2026-12-01T01:00:00+00:00",
                 "" if i == 9 else f"글 {i}", "") for i in range(1, 11)}
    calls = []

    def fake_fetch(ch, before=None):
        calls.append(before)
        top = (before or max(posts) + 1) - 1
        return telegram.parse(page(*[posts[i] for i in range(max(1, top - 2), top + 1)]), ch)
    monkeypatch.setattr(telegram, "fetch", fake_fetch)
    monkeypatch.setattr(telegram, "CHANNELS", {"ch": "시험 채널"})
    assert telegram.sync("ch", pause=0) == 2                       # 오늘 글 8·10만 (지난 글은 받지 않음)
    assert calls == [None]
    for i in range(11, 16):                                        # 다음 실행 전까지 새 글 5개
        posts[i] = (i, "2026-12-01T05:00:00+00:00", f"글 {i}", "")
    calls.clear()
    assert telegram.sync("ch", pause=0) == 5                       # 이미 받은 글(10)이 나올 때까지 쪽을 넘김
    assert calls == [None, 13]
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM telegram_posts ORDER BY id")] == [8, 10, 11, 12, 13, 14, 15]
    assert telegram.months() == [{"month": "2026-12", "n": 7}]


def test_only_current_channels_shown(database, monkeypatch):
    monkeypatch.setattr(telegram, "CHANNELS", {"new": "새 채널"})
    with db.connect() as conn:
        conn.executemany("INSERT INTO telegram_posts(channel, id, ts, text, file, photo) VALUES (?,?,?,?,?,?)",
                         [("new", 1, "2026-12-01T09:00", "새 글", "", 0), ("old", 1, "2026-12-01T08:00", "예전 채널 글", "", 0)])
    assert telegram.months() == [{"month": "2026-12", "n": 1}]
    assert [p["channel"] for p in telegram.month_posts("2026-12")] == ["new"]
