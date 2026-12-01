"""텔레그램 공개 채널 글 (시장 전반 흐름용): 공개 미리보기 t.me/s/<채널>에서 읽음. 로그인·열쇠 없음.

처음 받은 날(오늘)의 글부터 쌓고, 그 뒤로는 실행마다 새 글만 받음 (지난 글은 받지 않음).
글 본문과 파일 이름만 저장 (사진·PDF 내용은 원문 링크로).
"""
from __future__ import annotations

import html
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from .db import connect

CHANNELS = {"hedgecat0301": "키움 전략·시황 한지영", "report_figure_by_offset": "리포트 갤러리"}
KST = timezone(timedelta(hours=9))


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


def sync(channel: str, pause: float = 1.0) -> int:
    """새 글을 이미 받은 글이 나올 때까지 받아 저장. 처음에는 오늘(한국 시각) 글부터."""
    with connect() as conn:
        hi = conn.execute("SELECT MAX(id) FROM telegram_posts WHERE channel=?", (channel,)).fetchone()[0]
    today = datetime.now(KST).date().isoformat()
    added, before = 0, None
    while True:
        rows = fetch(channel, before)
        if hi is None:
            rows = [r for r in rows if r["ts"][:10] >= today]
        added += _save(rows)
        if not rows or hi is None or min(r["id"] for r in rows) <= hi:
            break
        before = min(r["id"] for r in rows)
        time.sleep(pause)
    return added


def _in() -> str:
    """지금 받는 채널만 보여 줌 (예전에 받던 채널 글은 기록에만 남음)"""
    return ", ".join("?" * len(CHANNELS))


def months() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT substr(ts, 1, 7) AS month, COUNT(*) AS n FROM telegram_posts WHERE channel IN ({_in()}) "
            "GROUP BY month ORDER BY month DESC", list(CHANNELS))]


def month_posts(month: str) -> list[dict]:
    with connect() as conn:
        return [{**dict(r), "photo": bool(r["photo"]), "url": f"https://t.me/{r['channel']}/{r['id']}"} for r in conn.execute(
            f"SELECT channel, id, ts, text, file, photo FROM telegram_posts WHERE ts LIKE ? AND channel IN ({_in()}) "
            "ORDER BY ts DESC, id DESC", (month + "%", *CHANNELS))]
