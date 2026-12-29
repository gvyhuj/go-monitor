"""막은 매체·이름만 언급한 기사는 지우고 다시 모으지 않음 (예: 방산주 시황 기사 끝 종목 나열에만 이름이 나온 기사)."""
from __future__ import annotations

import pytest

from core import articles, db, relevance

NAME = "가나광학"

LIST_ONLY = ('<meta name="description" content="19일 방위산업 관련주가 약세를 나타내고 있다.">'
             "<p>한화에어로스페이스는 2.27% 올랐다.</p><p>부품·소재 관련주에서는 삼양컴텍, " + NAME + ", 제노코 등이 하락.</p>"
             "<p>케이앤에스아이앤씨, " + NAME + ", 휴니드 등이 5% 안팎 하락.</p>")
ABOUT = ('<meta property="og:description" content="' + NAME + '이 23일 47억 규모 공급계약을 맺었다고 밝혔다.">'
         "<p>본문</p>")


@pytest.fixture()
def tmpdb(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(articles, "company_name", lambda: NAME)
    db.init_db()


def _item(aid, title, office="이데일리", url="https://news.example.com/1", body=""):
    return {"id": aid, "ts": "2026-08-19T15:23", "office": office, "title": title, "body": body, "url": url}


def test_name_only_rule():
    assert relevance.name_only("방산주 희비 뚜렷", LIST_ONLY, NAME)
    assert relevance.name_only("방산주 희비 뚜렷", ABOUT, NAME)                     # 요약(첫머리)에만 이름 → 원문 횟수로 판단
    assert relevance.name_only("[부고] 홍길동 씨 별세", f'<meta property="og:description" content="… 홍철수({NAME} 이사) 장인상">'
                               f"<p>홍철수({NAME} 이사) 장인상=15일 …</p>", NAME)
    assert not relevance.name_only(f"{NAME}·센서뷰 급등", LIST_ONLY, NAME)          # 제목에 이름
    assert not relevance.name_only("방산주", "<p>" + (NAME + " ") * 3 + "</p>", NAME)  # 본문에 여러 번


def test_blocked_office_is_never_saved_and_old_rows_are_purged(tmpdb):
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES ('old', '000', '2026-08-19T15:23', "
                     "'핀포인트뉴스', 't', 'https://www.pinpointnews.co.kr/news/articleView.html?idxno=478691')")
    assert relevance.purge_blocked("000") == 1
    assert relevance.blocked("Investing.com 한국어", "https://news.google.com/rss/articles/x")
    assert relevance.blocked("", "https://kr.investing.com/news/stock-market-news/article-2070219")
    n = articles._save("000", [_item("a1", f"{NAME} 공급계약", office="핀포인트 뉴스"),
                               _item("a2", f"{NAME} 공급계약", url="https://www.pinpointnews.co.kr/x"),
                               _item("a3", f"{NAME} 공급계약")], "naver")
    assert n == 1
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM articles")] == ["a3"]


def test_name_only_article_is_dropped_and_not_collected_again(tmpdb):
    articles._save("000", [_item("x", "방산주 희비 뚜렷", url="https://news.example.com/list"),
                           _item("y", "방산 관련주 동향", url="https://news.example.com/about"),
                           _item("z", f"{NAME} 공급계약", url="https://news.example.com/title")], "naver")
    pages = {"https://news.example.com/list": LIST_ONLY, "https://news.example.com/about": ABOUT}
    opened = []
    fetch = lambda u: (opened.append(u), pages[u])[1]
    assert relevance.check("000", NAME, fetch=fetch) == 2
    assert "https://news.example.com/title" not in opened        # 제목에 이름이 있으면 열지 않음
    with db.connect() as conn:
        assert sorted(r[0] for r in conn.execute("SELECT id FROM articles")) == ["z"]
    assert articles._save("000", [_item("x", "방산주 희비 뚜렷", url="https://news.example.com/list")], "naver") == 0
    assert relevance.check("000", NAME, fetch=fetch) == 0          # 이미 살펴본 기사는 다시 열지 않음
    assert len(opened) == 2


def test_obituary_and_personnel_titles_are_noise():
    for t in ("[부고] 홍길동(전 시의원)씨 별세", "[인사] 산업통상부", "홍길동 모친상", "[게시판] 충북 소식"):
        assert articles.classify(t, f"… {NAME} 이사 …", NAME)[0] == "단순 언급"


def test_unreadable_page_keeps_article(tmpdb):
    articles._save("000", [_item("x", "방산주 희비 뚜렷")], "naver")
    def fail(u):
        raise OSError("timeout")
    assert relevance.check("000", NAME, fetch=fail) == 0
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1


def test_title_listed_for_removal_is_purged(tmpdb):
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES ('g1', '000', '2026-08-21T16:00', "
                     "'Investing.com 한국어', '[테마시황] 스페이스X(SPCX) 보호예수 해제 충격파…국내 우주항공산업 테마까지 덮쳤다', 'https://kr.investing.com/x')")
    assert relevance.purge_blocked("000") == 1
    assert articles._save("000", [_item("g1", "[테마시황] 스페이스X(SPCX) 보호예수 해제 충격파…")], "google") == 0


def test_noise_category_is_never_saved_and_old_rows_are_purged(tmpdb):
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url, category) VALUES ('m1', '000', '2026-08-19T15:23', "
                     "'이데일리', '특징주 모음', 'https://news.example.com/m1', '시황·특징주')")
    assert relevance.purge_blocked("000") == 1
    n = articles._save("000", [_item("s1", f"[특징주] {NAME}·다라전자, 상한가"), _item("s2", "오늘의 특징주 모음"),
                               _item("s3", f"{NAME} 공급계약")], "naver")
    assert n == 1
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM articles")] == ["s3"]
    assert articles._save("000", [_item("s2", "오늘의 특징주 모음")], "naver") == 0


def test_theme_roundup_titles_and_office_are_dropped(tmpdb):
    t = "우주항공산업 관련주, '덩실덩실' 이노스페이스·센서뷰·" + NAME + "·나라스페이스테크놀로지.. '눈물' K삼양·퍼스텍"
    assert articles.classify(t, "", NAME)[0] == "단순 언급"
    assert relevance.blocked("현대경제신문", "https://www.finomy.com/news/articleView.html?idxno=1")
    assert articles._save("000", [_item("h1", f"{NAME} 공급계약", office="현대경제신문")], "naver") == 0


def test_blogchart_is_blocked(tmpdb):
    # 블로그 검색 순위 사이트(검색어 '회사 이름 매출' 등)가 외부 기사로 들어옴 → 사용자가 수집에서 완전히 빼라고 함
    url = "https://www.blogchart.co.kr/trend/x-sales"
    assert relevance.blocked("", url)
    assert relevance.blocked("blogchart.co.kr", "https://news.google.com/rss/articles/x")    # 매체 이름이 주소로 남은 때
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES ('bc', '000', '2026-12-08T10:00', "
                     f"'blogchart.co.kr', 't', '{url}')")
    assert relevance.purge_blocked("000") == 1
    assert articles._save("000", [_item("b1", f"{NAME} 매출", url=url)], "naver") == 0


def test_user_dropped_titles_2026_12_09(tmpdb):
    # 사이트에서 삭제해도 남은 두 기사 (사용자가 지워 달라고 함): 다른 매체·다른 번호로 다시 들어와도 지움
    titles = ["제63회 무역의 날 충북 기념식 개최", "충북 수출 일등공신 한자리에…71개사 '수출의 탑'"]
    with db.connect() as conn:
        for i, (t, o) in enumerate(zip(titles, ["충청일보", "동양일보"])):
            conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES (?, '000', '2026-12-09T18:04', ?, ?, '')",
                         (f"d{i}", o, t))
    assert relevance.purge_blocked("000") == 2
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0


def test_wide_economy_is_blocked(tmpdb):
    # 2026-12-12 사용자: 와이드경제 기사는 모두 지우고 앞으로 모으지 않음 (주소를 몰라 매체 이름으로 막음)
    assert relevance.blocked("와이드경제", "https://news.example.com/1")
    assert not relevance.blocked("이데일리", "https://news.example.com/1")      # 주소 없이 막은 매체가 다른 매체를 막지 않음
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES ('w', '000', '2026-07-01T10:00', '와이드경제', 't', '')")
    assert relevance.purge_blocked("000") == 1
    assert articles._save("000", [_item("w2", f"{NAME} 공급계약", office="와이드경제")], "naver") == 0


def test_user_dropped_office_day_2026_12_12(tmpdb):
    # 사용자가 지우라고 한 기사: 공개 저장소에 제목을 남기지 않게 매체·날짜로 찾음
    with db.connect() as conn:
        for aid, office, ts in (("m1", "매일경제TV", "2026-01-07T09:00"), ("m2", "매일경제TV", "2026-01-08T09:00"),
                                ("m3", "이데일리", "2026-01-07T09:00")):
            conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url) VALUES (?, '000', ?, ?, 't', '')", (aid, ts, office))
    assert relevance.purge_blocked("000") == 1
    with db.connect() as conn:
        assert {r[0] for r in conn.execute("SELECT id FROM articles")} == {"m2", "m3"}


def test_dropped_office_day_only_blank_reporter(tmpdb, monkeypatch):
    # 매체·날짜로 지울 때 기자명이 있는 같은 날 같은 매체 기사는 남김 (사용자가 지우라고 한 기사는 기자명이 빈 기사)
    monkeypatch.setattr(relevance, "DROP_OFFICE_DAYS", (("중앙일보", "2026-03-20"),))
    with db.connect() as conn:
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url, reporter) VALUES ('j1', '000', '2026-03-20T05:30', '중앙일보', 't', '', NULL)")
        conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url, reporter) VALUES ('j2', '000', '2026-03-20T09:00', '중앙일보', 't', '', '가기자')")
    assert relevance.purge_blocked("000") == 1
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM articles")] == ["j2"]


def test_dropped_office_day_takes_same_story_same_day(tmpdb, monkeypatch):
    # 사용자: 지우라고 한 기사와 같은 날 같은 내용(같은 묶음)인 기사도 모두 지움. 다른 날 것은 남김
    monkeypatch.setattr(relevance, "DROP_OFFICE_DAYS", (("중앙일보", "2026-03-20"),))
    rows = [("j1", "2026-03-20T05:30", "중앙일보", None, "s1"), ("j3", "2026-03-20T08:00", "이데일리", "가기자", "s1"),
            ("j4", "2026-03-21T08:00", "뉴스1", None, "s1"), ("j2", "2026-03-20T09:00", "중앙일보", "나기자", "j2")]
    with db.connect() as conn:
        for aid, ts, office, rep, story in rows:
            conn.execute("INSERT INTO articles(id, symbol, ts, office, title, url, reporter, story) VALUES (?, '000', ?, ?, 't', '', ?, ?)",
                         (aid, ts, office, rep, story))
    seen = []
    assert relevance.purge_blocked("000", log=seen.append) == 2
    with db.connect() as conn:
        assert sorted(r[0] for r in conn.execute("SELECT id FROM articles")) == ["j2", "j4"]
    assert seen == ["사용자가 지우라고 한 기사: 중앙일보 2026-03-20 1건 · 같은 날 같은 내용 1건"]


def test_price_article_about_the_company_is_kept(tmpdb):
    """제목에 회사가 나온 주가 기사는 특징주·상한가류도 받고, 여러 종목 나열과 회사가 없는 시황은 계속 버림."""
    keep = [f"{NAME}, 이달 주가 40% 급등…수출 기대감", f"{NAME} 주가, 수주 소식에 6% 상승", f"[특징주] {NAME}, 수출 기대에 급등",
            f"다라전자에 부품 공급 계약한 {NAME}, 주가 껑충", f"{NAME} 강세"]
    toss = [f"{NAME}·다라전자 주가 급등", f"[특징주] 다라전자·{NAME} 강세", "우주항공주 급등"]
    for t in keep:
        assert articles.classify(t, "", NAME)[0] == "언론 분석", t
    for t in toss:
        assert articles.classify(t, "", NAME)[0] == "시황·특징주", t
    assert articles._save("000", [_item(f"k{i}", t) for i, t in enumerate(keep + toss)], "google") == len(keep)


def test_restore_noise_lets_only_now_allowed_articles_back(tmpdb):
    kept, tossed = _item("r1", f"{NAME}, 이달 주가 40% 급등"), _item("r2", f"[특징주] {NAME}·다라전자 급등")
    with db.connect() as conn:
        relevance.drop(conn, kept, "noise")
        relevance.drop(conn, tossed, "noise")
        relevance.drop(conn, _item("r3", f"{NAME}, 지난달 주가 급락"), "blocked")
    assert articles._save("000", [kept], "google") == 0
    assert relevance.restore_noise(NAME) == 1
    assert articles._save("000", [kept, tossed], "google") == 1
    with db.connect() as conn:
        assert relevance.dropped_ids(conn) == {"r2", "r3"}
