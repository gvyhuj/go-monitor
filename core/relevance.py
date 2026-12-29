"""모으지 않는 기사: 막은 매체, 단순 언급·시황 기사, 회사 이름만 스쳐 지나가는 기사.

- 막은 매체(BLOCKED_OFFICES)는 받지도 않고, 이미 있던 기사도 지움.
- 분류가 단순 언급·시황·특징주(NOISE_CATEGORIES)인 기사도 받지 않고, 이미 있던 기사도 지움.
  (제목에 회사가 나온 주가 기사는 여러 종목 나열이 아니면 '언론 분석'이라 받음, articles.classify)
- 이름만 언급: 제목에 회사 이름이 없고 원문 전체에 이름이 2번 이하로만 나오는 기사.
  예) 방산주 시황 기사 끝 종목 나열, 부고·인사 기사의 가족 직함('○○ (회사) 이사'),
      증권사 IPO 기사의 지난 주관 실적 나열('…(회사) IPO를 이끌었다').
  요약(첫머리)에 이름이 있어도 원문을 열어 셈 (짧은 부고는 요약에 이름이 들어가도 회사 기사가 아님).
  원문을 못 열면 판단하지 않고 둠.
- 지운 기사는 dropped_articles에 남겨 다음 수집 때 다시 들어오지 않게 함.
"""
from __future__ import annotations

import html as _html
import re
import time as _time
from datetime import datetime

from .db import connect

BLOCKED_OFFICES = {"핀포인트뉴스": "pinpointnews.co.kr",       # 매체 이름: 주소
                   "Investing.com 한국어": "kr.investing.com",    # 다른 매체 기사를 다시 싣기만 함 (원문도 접속 차단)
                   "현대경제신문": "finomy.com",                  # 테마주 등락 나열 기사만 냄 ('○○ 관련주, '웃음꽃' 종목·종목…')
                   "블로그차트": "blogchart.co.kr",               # 블로그 검색어 순위 사이트, 기사가 아님 (사용자 요청)
                   "와이드경제": None}                            # 2026-12-12 사용자 요청 (주소를 몰라 이름으로만 막음)
# 원문을 열 수 없어(접속 차단) 자동 판단이 안 되는 기사 중 사용자가 지우라고 한 것 (제목 일부)
DROP_TITLES = ("스페이스X(SPCX) 보호예수 해제 충격파",
               "무역의 날 충북 기념식", "충북 수출 일등공신 한자리에")     # 2026-12-09 사이트에서 삭제해도 남아 사용자가 지우라고 함
# 2026-12-12 사용자가 지우라고 한 기사 (공개 저장소라 제목 대신 매체·날짜, 그중 기자명이 빈 기사만)
DROP_OFFICE_DAYS = (("매일경제TV", "2026-01-07"), ("kukinews.com", "2026-12-07"), ("광주매일신문", "2026-11-18"),
                    ("동아일보", "2026-09-18"), ("중앙일보", "2026-03-20"))
NOISE_CATEGORIES = ("단순 언급", "시황·특징주")
MAX_NAME_COUNT = 2         # 원문 전체에 이름이 이만큼 이하이면 '이름만 언급'
BATCH = 20                 # 실행 한 번에 여는 기사 수
RECHECK_KEY = "relevance:recheck_v2"     # v2: 요약에 이름이 있어도 원문 전체에서 셈


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def blocked(office: str | None, url: str | None) -> bool:
    o, u = _norm(office), (url or "").lower()
    return any(_norm(name) in o or (host and (host in u or host in o.lower())) for name, host in BLOCKED_OFFICES.items())   # 매체 이름이 주소로 남은 때도


def dropped_ids(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT id FROM dropped_articles")}


def drop(conn, row: dict, reason: str) -> None:
    conn.execute("INSERT OR REPLACE INTO dropped_articles(id, symbol, url, office, title, reason, dropped_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (row["id"], row.get("symbol"), row.get("url"), row.get("office"), row.get("title"), reason,
                  datetime.now().isoformat(timespec="minutes")))
    conn.execute("DELETE FROM articles WHERE id=?", (row["id"],))


def restore_noise(name: str) -> int:
    """단순 언급·시황으로 버렸지만 지금 규칙으로는 받는 기사를 버린 목록에서 뺌 (다음 수집 때 다시 들어옴). 뺀 개수."""
    from .articles import classify
    with connect() as conn:
        ids = [(r[0],) for r in conn.execute("SELECT id, title, office FROM dropped_articles WHERE reason='noise'")
               if classify(r[1], "", name, r[2] or "")[0] not in NOISE_CATEGORIES]
        conn.executemany("DELETE FROM dropped_articles WHERE id=?", ids)
    return len(ids)


def purge_blocked(symbol: str, log=None) -> int:
    """막은 매체 기사, 지우라고 한 기사(와 같은 날 같은 내용 기사), 단순 언급·시황 기사를 지움. 지운 개수.
    log에는 지우라고 한 기사의 매체·날짜·건수만 남김 (실행 기록이 공개)."""
    n = 0
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, symbol, ts, url, office, title, category, reporter, story "
                                              "FROM articles WHERE symbol=?", (symbol,))]
        asked = {}                                  # (묶음, 날짜) → 지우라고 한 (매체, 날짜)
        for r in rows:
            for o, d in DROP_OFFICE_DAYS:
                if not r["reporter"] and _norm(o) == _norm(r["office"]) and (r["ts"] or "")[:10] == d:
                    asked[(r["story"] or r["id"], d)] = (o, d)
        hits = {}
        for r in rows:
            key = asked.get((r["story"] or r["id"], (r["ts"] or "")[:10]))
            if blocked(r["office"], r["url"]) or any(t in (r["title"] or "") for t in DROP_TITLES) or key:
                drop(conn, r, "blocked")
                n += 1
                if key:
                    h = hits.setdefault(key, [0, 0])
                    h[0 if not r["reporter"] and _norm(key[0]) == _norm(r["office"]) else 1] += 1
            elif r["category"] in NOISE_CATEGORIES:
                drop(conn, r, "noise")
                n += 1
    for (o, d), (a, same) in hits.items():
        if log:
            log(f"사용자가 지우라고 한 기사: {o} {d} {a}건 · 같은 날 같은 내용 {same}건")
    return n


def name_only(title: str, page: str, name: str) -> bool:
    """원문 HTML 기준: 제목에 이름이 없고 본문 전체에 2번 이하."""
    if name in (title or ""):
        return False
    text = _html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)))
    return text.count(name) <= MAX_NAME_COUNT


def check(symbol: str, name: str, limit: int = BATCH, fetch=None, log=None) -> int:
    """아직 살펴보지 않은 기사 중 제목·첫머리에 이름이 없는 것을 열어 '이름만 언급'이면 지움. 지운 개수."""
    from .reporters import fetchable
    if fetch is None:
        from .naver import http_get
        fetch = lambda u: http_get(u, timeout=8, retries=0).decode("utf-8", "ignore")
    now = datetime.now().isoformat(timespec="minutes")
    from .db import get_state, set_state
    if not get_state(RECHECK_KEY):      # 규칙이 바뀌면 한 번: 제목에 이름이 없는 기사를 모두 다시 살펴봄
        with connect() as conn:
            conn.execute("UPDATE articles SET mention_checked_at=NULL WHERE symbol=? AND instr(title, ?)=0", (symbol, name))
        set_state(RECHECK_KEY, now)
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, symbol, url, office, title, body FROM articles WHERE symbol=? AND mention_checked_at IS NULL "
            "ORDER BY ts DESC", (symbol,))]
    n, opened = 0, 0
    for r in rows:
        if name in (r["title"] or ""):
            verdict = False
        elif not fetchable(r["url"]):
            if "news.google.com" in (r["url"] or ""):
                continue            # 원래 주소로 바뀐 뒤에 봄
            verdict = False
        else:
            if opened >= limit:
                continue
            opened += 1
            try:
                verdict = name_only(r["title"], fetch(r["url"]), name)
            except Exception as e:      # noqa: BLE001 - 못 열면 그대로 둠
                if log:
                    log(f"기사 원문 열기 실패: {e}")
                verdict = False
            _time.sleep(0.3)
        with connect() as conn:
            if verdict:
                drop(conn, r, "name_only")
                n += 1
            else:
                conn.execute("UPDATE articles SET mention_checked_at=? WHERE id=?", (now, r["id"]))
    return n
