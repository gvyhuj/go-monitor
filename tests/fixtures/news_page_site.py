"""Build a synthetic encrypted static site for tests/news_page_check.cjs.

Only fixture rows are used (검증용 가상 시세); nothing here is production data and the output must never be deployed.
Usage: python tests/fixtures/news_page_site.py OUT_DIR
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["GO_PRIVATE_CONFIG"] = json.dumps({"symbol": "000001", "display_name": "검증 종목"})

from core import db, sitebuild, yahoo  # noqa: E402

PASSWORD = "public-site-password"
SALT = b"0123456789abcdef"
SYMBOL = "000001"
# (id, KST time, office, title, category, +30분 move). '회사 발표' = 자사 보도자료 탭
ARTICLES = [
    ("2001", "2026-10-22T10:05", "검증일보", "광학미러 공급 계약 체결", "회사 발표", -0.012),
    ("2002", "2026-10-20T09:40", "검증경제", "3분기 실적 설명회 개최", "회사 발표", 0.024),
    ("2003", "2026-10-15T13:10", "검증신문", "반도체 장비용 렌즈 수주", "회사 발표", 0.006),
    ("2004", "2026-10-21T11:20", "검증매체", "우주항공 부품주 동향", "언론 분석", 0.004),
]


def trading_days(start: date, end: date) -> list[str]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def main(out: Path) -> None:
    work = Path(tempfile.mkdtemp(prefix="go-news-"))
    db.DATA_DIR, db.DB_PATH = work, work / "monitor.db"
    db.init_db()
    moves = {a[1][:10]: a for a in ARTICLES}
    with db.connect() as conn:
        price, index = 10000.0, 800.0
        for i, day in enumerate(trading_days(date(2026, 9, 21), date(2026, 10, 28))):
            article = moves.get(day)
            if article:
                start = datetime.fromisoformat(day + "T09:00")
                published = datetime.fromisoformat(article[1])
                at = int((published - start).total_seconds() // 60)
                base = price
                for m in range(0, 391):
                    stamp = (start + timedelta(minutes=m)).isoformat(timespec="minutes")
                    own = base * (1 + (article[5] * min(max(m - at, 0), 60) / 30 if m > at else 0.0005 * ((m % 7) - 3) / 3))
                    kq = index * (1 + 0.00002 * m)
                    for symbol, value in ((SYMBOL, own), (yahoo.INDEX, kq)):
                        conn.execute("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES(?,?,?,?,?,?,1,'naver')",
                                     (symbol, stamp, value, value, value, value))
                price, index = own, kq
            else:
                price *= 1 + 0.004 * ((i % 5) - 2) / 2
                index *= 1 + 0.001 * ((i % 3) - 1)
            for symbol, value in ((SYMBOL, price), (yahoo.INDEX, index)):
                conn.execute("INSERT INTO daily_bars(symbol,date,open,high,low,close,volume,value) VALUES(?,?,?,?,?,?,1,?)",
                             (symbol, day, value, value, value, value, 39_170_000_000 if symbol == SYMBOL else None))
        # 10/23 투자자별 매수량·매도량과 증권사 창구 (일별 표에서 날짜를 누르면 펼쳐지는 칸)
        conn.execute("INSERT INTO investor_daily(symbol,bizdate,foreign_net,organ_net,individual_net,detail) VALUES(?,'20261023',63931,5322,-68601,?)",
                     (SYMBOL, json.dumps({"frgn": [98420, 34489, 2518, 882], "orgn": [9870, 4548, 252, 116], "fund": [9870, 4548, 252, 116],
                                          "prsn": [131217, 199818, 3357, 5111]})))
        for d, k, v in (("2026-10-22", "credit", [335500, 2.17]), ("2026-10-22", "hold", [4.0]), ("2026-10-23", "short", [8182, 3.4, 25533]),
                        ("2026-10-23", "credit", [331300, 2.14]), ("2026-10-23", "program", [45725, 37989]), ("2026-10-23", "hold", [4.35])):
            conn.execute("INSERT INTO day_extra(symbol,date,kind,data) VALUES(?,?,?,?)", (SYMBOL, d, k, json.dumps(v)))
        for name, buy, sell in (("가나증권", 61204, 44317), ("다라증권", 38115, 58902)):
            conn.execute("INSERT INTO trader_daily(symbol,date,source,name,buy,sell,buy_top5,sell_top5) VALUES(?,'2026-10-23','한투',?,?,?,1,1)", (SYMBOL, name, buy, sell))
        if os.environ.get("GO_FIXTURE_LIVE_DAY"):     # 장중: 오늘(10/29) 1분봉은 있고 일봉은 아직 없음
            for m in range(int(os.environ.get("GO_FIXTURE_LIVE_MINUTES", "31"))):
                stamp = (datetime(2026, 10, 29, 9, 0) + timedelta(minutes=m)).isoformat(timespec="minutes")
                for symbol, value in ((SYMBOL, price * (1 + 0.001 * m)), (yahoo.INDEX, index)):
                    conn.execute("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES(?,?,?,?,?,?,?,'kis')",
                                 (symbol, stamp, value, value, value, value, 0 if os.environ.get("GO_FIXTURE_LIVE_CALL") else 2))
        for aid, ts, office, title, category, _ in ARTICLES:
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (aid, SYMBOL, ts, office, title, f"https://example.org/{aid}", category, "제목", aid, ts))
        conn.execute("UPDATE articles SET reporter='홍길동' WHERE id='2002'")     # 나머지는 기자명 없음
        # 8개 기사에 동일 URL 두 건이 중복 수집되어도 8개만 표시·집계.
        for i in range(9):
            aid, ts = f"210{i}", f"2026-10-22T10:{6 + i:02d}"
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (aid, SYMBOL, ts, f"검증매체{i % 7}", "광학미러 공급 계약 체결", f"https://example.org/210{i % 7}", "회사 발표", "제목", "2001", ts))
        # 10/22 장중 급락 구간 (소식 시간표에 함께 나옴)
        conn.execute("INSERT INTO events(symbol,start_ts,last_ts,event_type,direction,peak_return_5m,peak_ts,status,tier,detection_rule) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (SYMBOL, "2026-10-22T10:20", "2026-10-22T10:50", "price", "down", -0.021, "2026-10-22T10:50", "closed", "이벤트", "시험"))
        if os.environ.get("GO_FIXTURE_LIVE_DAY"):     # 오늘: 가까이 붙은 세 하락 구간 (폰 차트에서 글자가 겹치던 모양)
            conn.executemany("INSERT INTO events(symbol,start_ts,last_ts,event_type,direction,peak_return_5m,peak_ts,status,tier,detection_rule) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             [(SYMBOL, f"2026-10-29T{a}", f"2026-10-29T{b}", "price", "down", r, f"2026-10-29T{b}", "closed", "관찰", "시험")
                              for a, b, r in (("09:00", "09:01", -0.031), ("09:01", "09:03", -0.032), ("09:03", "09:05", -0.033))])
        if os.environ.get("GO_FIXTURE_LIVE_UP"):      # 이미 기록된 상승이 더 오르는 중인 모양
            conn.execute("INSERT INTO events(symbol,start_ts,last_ts,event_type,direction,peak_return_5m,peak_ts,status,tier,detection_rule) "
                         "VALUES(?,?,?,'intraday','up',0.05,?,'open','관찰','시험')", (SYMBOL, "2026-10-29T09:01", "2026-10-29T09:30", "2026-10-29T09:30"))
        if os.environ.get("GO_FIXTURE_LIVE_DAY"):     # 오늘 09:25 기사: 1시간 뒤 값은 아직 없음
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("2901", SYMBOL, "2026-10-29T09:25", "검증통신", "오늘 나온 기사", "https://example.org/2901", "회사 발표", "제목", "2901", "2026-10-29T09:26"))
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("2902", SYMBOL, "2026-10-29T07:10", "검증통신", "장 시작 전 기사", "https://example.org/2902", "회사 발표", "제목", "2902", "2026-10-29T07:11"))
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("2903", SYMBOL, "2024-04-05T10:00", "검증통신", "주가 기록이 없던 때 기사", "https://example.org/2903", "회사 발표", "제목", "2903", "2024-04-05T10:01"))
        # 2003 기사보다 8분 먼저 접수된 같은 내용의 공시 → 기사 화면에 '선행 공시'
        conn.execute("INSERT INTO disclosures(no,symbol,date,ts,title,kind,pblntf,filer) VALUES (?,?,?,?,?,?,?,?)",
                     ("20261015000901", SYMBOL, "2026-10-15", "2026-10-15T13:02", "단일판매ㆍ공급계약체결", "공급계약", "I", "검증 종목"))
        if os.environ.get("GO_FIXTURE_SINGLE"):       # 거래소 단기과열 안내: 예고 → 지정 → 연장, 연말 휴장이 낀 지정
            conn.executemany("INSERT INTO disclosures(no,symbol,date,ts,title,kind,pblntf,filer) VALUES (?,?,?,?,?,'거래소 조치','K','코스닥시장본부')",
                             [(f"K{d.replace('-', '')}000001", SYMBOL, d, f"{d}T20:00", f"단기과열종목(3거래일 단일가매매) {t}")
                              for d, t in (("2026-10-26", "지정예고"), ("2026-10-28", "지정"), ("2026-11-02", "지정 연장"), ("2026-12-28", "지정"))])
        # 같은 주제 기사(충북TP)가 예전 기록에 따로 남은 경우 → 유사 사건에는 한 줄만
        for aid, ts in (("2005", "2026-10-16T10:00"), ("2006", "2026-10-19T10:30")):
            conn.execute("INSERT INTO articles(id,symbol,ts,office,title,url,category,mention,story,first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (aid, SYMBOL, ts, "검증지역", "충북TP 우주항공 기업 지원사업 선정", f"https://example.org/{aid}", "언론 분석", "제목", aid, ts))
        # 네이버 테마 (이 종목이 속한 테마 2개, 10/27~10/28 기록)
        conn.executemany("INSERT INTO stock_themes(code, theme_no, theme_name, reason, updated_at) VALUES (?,?,?,?,?)",
                         [(SYMBOL, 7, "우주항공산업(누리호/인공위성 등)", "위성용 광학계 공급", "2026-10-20T09:00"),
                          (SYMBOL, 9, "방위산업/전쟁 및 테러", "적외선 광학계", "2026-10-20T09:00")])
        for day, a, b in (("2026-10-27", 1.25, -0.5), ("2026-10-28", -2.4, 0.8)):
            for no, name, rate in ((7, "우주항공산업(누리호/인공위성 등)", a), (9, "방위산업/전쟁 및 테러", b)):
                conn.execute("INSERT INTO theme_daily(date, theme_no, name, change_rate, rank, n_themes, rise, total, leaders, mine, updated_at) "
                             "VALUES (?,?,?,?,1,250,3,20,?,1,?)", (day, no, name, rate, json.dumps({
                                 "up": [{"name": "검증위성", "change": 0.031}], "down": [{"name": "검증방산", "change": -0.042}],
                                 "fall": 15, "me": {"chg": 0.6}}, ensure_ascii=False), day + "T15:30"))
        conn.execute("CREATE TABLE IF NOT EXISTS news_event_records (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        conn.execute("INSERT INTO news_event_records VALUES (?,?)", ("ne-0000000000a1", json.dumps({
            "event_id": "ne-0000000000a1", "title": "충북TP 우주항공 기업 지원사업 선정", "event_kind": "external_article",
            "business_tags": ["우주항공"], "publisher": "미확인", "partner": "", "first_public_at": "2026-10-09T10:00",
            "time_source": "naver", "time_status": "estimated", "followup_candidate": False,
            "observation": {"status": "unavailable", "intraday": None, "windows": {}}, "notes": [],
            "members": [{"id": "2099", "title": "충북TP 우주항공 기업 지원사업 선정", "kind": "ext"}]}, ensure_ascii=False)))
    # 지난 날 애프터마켓 마지막 가격 (feed.after_history가 네이버 종가로 채우는 값)
    db.set_state(f"after_days:{SYMBOL}", json.dumps({"2026-10-27": {"price": 12345, "volume": 5}}))
    # 실시간 중계 (주소·들어가는 값은 암호화된 상태 자료에만)
    db.set_state(f"investor_est:{SYMBOL}", json.dumps({"date": "2026-10-29", "slot": 3, "foreign": 8000, "organ": -1200}))
    if os.environ.get("GO_FIXTURE_LIVE_CALL"):       # 30분 단일가 매매: 1분봉은 전부 빈 봉(거래량 0), 정확한 값은 현재가에만
        end = os.environ["GO_FIXTURE_LIVE_CALL"] == "close"
        db.set_state(f"quote:{SYMBOL}", json.dumps({"price": 10000, "change": -200, "change_pct": -1.96, "open": 10100, "high": 10150, "low": 9900,
                     "volume": 121575, "value_text": "17.70억", "market_status": "CLOSE" if end else "OPEN",
                     "traded_at": f"2026-10-29T{'15:30' if end else '09:41'}:00", "fetched_at": f"2026-10-29T{'15:40' if end else '09:41'}:05"}))
    if os.environ.get("GO_FIXTURE_SINGLE"):          # 10/30이 임시 공휴일이 됨 (코드의 휴장일 목록에는 없는 날)
        db.set_state("single_notice", json.dumps({"K20261028000001": {"종료일": ["2026-11-02"], "시장조치 내용": ["원문에서 읽은 <시장조치>"],
                                                                      "투자유의사항": ["첫째 유의사항", "둘째 유의사항"]}}))
        db.set_state("market_days", json.dumps({"2026-10-29": True, "2026-10-30": os.environ["GO_FIXTURE_SINGLE"] != "holiday"}))
    db.set_state("relay:info", json.dumps({"url": "https://go-relay.test.workers.dev", "auth": "RELAY-AUTH", "ns": "ns", "fp": "x"}))
    items = sitebuild.refresh_items(datetime(2026, 10, 28, 18, 0))
    sitebuild.build(out, PASSWORD, SALT, items)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
