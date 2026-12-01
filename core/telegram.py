"""텔레그램 공개 채널 글 (시장 전반 흐름용): 공개 미리보기 t.me/s/<채널>에서 읽음. 로그인·열쇠 없음.

새 글은 실행마다 받고, 지난 글은 실행마다 몇 쪽씩 거슬러 올라가 채널 첫 글까지 채움.
글 본문과 파일 이름만 저장 (사진·PDF 내용은 원문 링크로).
"""
from __future__ import annotations

import html
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from .db import connect, get_state, set_state

CHANNELS = {"shStrategy": "신한 리서치 시황", "report_figure_by_offset": "리포트 갤러리"}
KST = timezone(timedelta(hours=9))
BACKFILL_PAGES = 20          # 실행마다 지난 글 쪽 수 (한 쪽 약 20개)


def _clean(x: str) -> str:
    x = re.sub(r"<br\s*/?>", "\n", x)
    x = html.unescape(re.sub(r"<[^>]+>", "", x))
    return "\n".join(ln.strip() for ln in x.splitlines()).strip()


def parse(page: str, channel: str) -> list[dict]:
    out = []
    for b in page.split('class="tgme_widget_message_wrap')[1:]:
        pid = re.search(r'data-post="[^"/]+/(\d+)"', b)
        t = re.search(r'<time datetime="([^"]+)"', b)
        if not pid or not t:
            continue
        text = "\n".join(_clean(x) for x in re.findall(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', b, re.S))
        files = [_clean(x) for x in re.findall(r'class="tgme_widget_message_document_title[^"]*"[^>]*>(.*?)</div>', b, re.S)]
        ts = datetime.fromisoformat(t.group(1)).astimezone(KST).strftime("%Y-%m-%dT%H:%M")
        out.append({"channel": channel, "id": int(pid.group(1)), "ts": ts, "text": text, "file": "\n".join(f for f in files if f),
                    "photo": "tgme_widget_message_photo" in b})
    return out


def fetch(channel: str, before: int | None = None) -> list[dict]:
    url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return parse(resp.read().decode("utf-8", errors="replace"), channel)


def _save(rows: list[dict]) -> int:
    with connect() as conn:
        n = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO telegram_posts(channel, id, ts, text, file, photo) VALUES (?,?,?,?,?,?)",
                         [(r["channel"], r["id"], r["ts"], r["text"], r["file"], int(r["photo"])) for r in rows
                          if r["text"] or r["file"]])          # 그림만 있는 글은 보여 줄 내용이 없어 뺌 (원문 링크로)
        return conn.total_changes - n


def sync(channel: str, backfill_pages: int = BACKFILL_PAGES, pause: float = 1.0) -> dict:
    """새 글(이미 받은 글이 나올 때까지)과 지난 글(이번 실행 몫만큼)을 받아 저장."""
    with connect() as conn:
        lo, hi = conn.execute("SELECT MIN(id), MAX(id) FROM telegram_posts WHERE channel=?", (channel,)).fetchone()
    added, before = 0, None
    while True:                                   # 새 글
        rows = fetch(channel, before)
        added += _save(rows)
        if not rows or hi is None or min(r["id"] for r in rows) <= hi:
            break
        before = min(r["id"] for r in rows)
        time.sleep(pause)
    if lo is None and rows:
        lo = min(r["id"] for r in rows)
    done_key = f"telegram:{channel}:backfilled"
    old = 0
    if lo and not get_state(done_key):            # 지난 글: 첫 글까지
        for _ in range(backfill_pages):
            time.sleep(pause)
            rows = [r for r in fetch(channel, lo) if r["id"] < lo]
            if not rows:
                set_state(done_key, datetime.now(KST).isoformat(timespec="minutes"))
                break
            old += _save(rows)
            lo = min(r["id"] for r in rows)
    return {"new": added, "old": old}


def months() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT substr(ts, 1, 7) AS month, COUNT(*) AS n FROM telegram_posts GROUP BY month ORDER BY month DESC")]


def month_posts(month: str) -> list[dict]:
    with connect() as conn:
        return [{**dict(r), "photo": bool(r["photo"]), "url": f"https://t.me/{r['channel']}/{r['id']}"} for r in conn.execute(
            "SELECT channel, id, ts, text, file, photo FROM telegram_posts WHERE ts LIKE ? ORDER BY ts DESC, id DESC",
            (month + "%",))]
