"""공시: DART 제목과 KIND 제목 맞추기, 시각 모르는 공시는 그날 하루로만 잼."""
from __future__ import annotations

from datetime import date

import pytest

from core import articles, db, kind


@pytest.fixture()
def tmpdb(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init_db()


def test_kind_times_match_dart_titles_with_different_tags(tmpdb, monkeypatch):
    with db.connect() as conn:
        for no, d, t in [("1", "2026-08-14", "반기보고서 (2026.06)"),
                         ("2", "2026-04-22", "[첨부추가]단일판매ㆍ공급계약체결"),
                         ("3", "2025-11-24", "[기재정정]주식등의대량보유상황보고서(일반)"),
                         ("4", "2025-11-05", "투자설명서")]:
            conn.execute("INSERT INTO disclosures(no, symbol, date, title, kind, pblntf) VALUES (?,?,?,?,?,?)",
                         (no, "X", d, t, "", "A"))
    monkeypatch.setattr(kind, "fetch", lambda code, since, until: [
        {"ts": "2026-08-14T14:25", "title": "반기보고서(일반법인) (2026.06)"},
        {"ts": "2026-04-22T14:10", "title": "단일판매ㆍ공급계약체결"},
        {"ts": "2025-11-24T16:35", "title": "[정정] 주식등의대량보유상황보고서(일반)"},
        {"ts": "2025-11-06T09:00", "title": "투자설명서"},                       # 날짜가 다르면 다른 공시
    ])
    assert kind.fill_times("X", date(2025, 1, 1), date(2026, 10, 1)) == 3
    with db.connect() as conn:
        ts = {r["no"]: r["ts"] for r in conn.execute("SELECT no, ts FROM disclosures")}
    assert ts == {"1": "2026-08-14T14:25", "2": "2026-04-22T14:10", "3": "2025-11-24T16:35", "4": None}


def test_exchange_notices_added_only_when_unmatched(tmpdb, monkeypatch):
    with db.connect() as conn:
        conn.execute("INSERT INTO disclosures(no, symbol, date, title, kind, pblntf) VALUES "
                     "('1', 'X', '2026-08-06', '단일판매ㆍ공급계약체결', '거래소공시', 'I')")
    monkeypatch.setattr(kind, "fetch", lambda code, since, until: [
        {"ts": "2026-08-06T11:11", "title": "단일판매ㆍ공급계약체결", "no": "20260806000100", "filer": "가나광학"},
        {"ts": "2026-10-14T20:00", "title": "[투자주의]소수계좌 거래집중 종목", "no": "20261014000546",
         "filer": "시장감시위원회"},
        {"ts": "2026-10-15T09:00", "title": "임의 회사 공시", "no": "20261015000001", "filer": "가나광학"},  # 회사 공시는 DART로만
    ])
    assert kind.fill_times("X", date(2026, 1, 1), date(2026, 10, 31)) == 1          # 끄면 시각만 채움
    kind.fill_times("X", date(2026, 1, 1), date(2026, 10, 31), add_exchange=True)
    kind.fill_times("X", date(2026, 1, 1), date(2026, 10, 31), add_exchange=True)    # 두 번 돌아도 한 건
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT no, ts, pblntf, filer FROM disclosures ORDER BY no")]
    assert rows == [{"no": "1", "ts": "2026-08-06T11:11", "pblntf": "I", "filer": None},
                    {"no": "K20261014000546", "ts": "2026-10-14T20:00", "pblntf": "K", "filer": "시장감시위원회"}]


def test_untimed_disclosure_uses_same_day_only(tmpdb, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(articles, "trading_days", lambda s: ["2025-11-14", "2025-11-17"])
    # 상장 전(그날 거래 없음): 다음 거래일로 넘기지 않음
    e = articles.effect("X", datetime(2025, 11, 11, 15, 30), 0, "공시", "", untimed=True)
    assert e["reaction_day"] is None
    # 거래일: 그날 하루, 14시 이후 2일 누적 규칙은 쓰지 않음
    e = articles.effect("X", datetime(2025, 11, 14, 15, 30), 0, "공시", "", untimed=True)
    assert e["reaction_day"] == "2025-11-14" and not e["late"] and e["minute"] is None


NOTICE = """<html><body><table><tr><td colspan="2">다음 종목은 지정하오니 투자에 유의하시기 바랍니다.</td></tr>
<tr><td><span>대상종목</span></td><td><span>가나광학(KR7000000000)</span></td></tr>
<tr><td><span>시장조치&nbsp;내용</span></td><td><span>3거래일간 30분 단위로
 단일가매매방식 적용</span></td></tr>
<tr><td><span>종료일</span></td><td><span>2027-01-04</span></td></tr>
<tr><td><span>투자유의사항</span></td><td><span>종료일의 다음 날 해제됩니다. <br xmlns:java="http://xml.apache.org/xalan/java"> <br xmlns:java="http://xml.apache.org/xalan/java">단, 20% 이상 높은 경우 연장</span></td></tr></table></body></html>"""


def test_single_price_notice_is_read_once_from_the_original(tmpdb, monkeypatch):
    import json
    with db.connect() as conn:
        for no, d, t in [("K1", "2026-12-28", "단기과열종목(3거래일 단일가매매) 지정"), ("K2", "2026-12-20", "(예고)단기과열종목 지정예고"),
                         ("K3", "2026-10-01", "단기과열종목(3거래일 단일가매매) 지정")]:
            conn.execute("INSERT INTO disclosures(no, symbol, date, title, pblntf) VALUES (?,'X',?,?,'K')", (no, d, t))
    asked = []

    def page(url):
        asked.append(url)
        if "method=search&" in url:
            return "<select id='mainDoc'><option value=''>본문선택</option><option value='777|Y'>지정</option></select>"
        if "docNo=777" in url:
            return "<script>parent.setPath('','https://kind.krx.co.kr/external/2026/12/28/000001/777/70725.htm','')</script>"
        return NOTICE
    monkeypatch.setattr(kind, "_page", page)
    assert kind.sync_single_notice("X", date(2026, 12, 29)) == 1
    assert asked[-1] == "https://kind.krx.co.kr/external/2026/12/28/000001/777/70725.htm"
    assert json.loads(db.get_state("single_notice")["value"]) == {"K1": {
        "종료일": ["2027-01-04"], "시장조치 내용": ["3거래일간 30분 단위로 단일가매매방식 적용"],
        "투자유의사항": ["종료일의 다음 날 해제됩니다.", "단, 20% 이상 높은 경우 연장"]}}
    assert kind.sync_single_notice("X", date(2026, 12, 30)) == 0 and len(asked) == 3      # 읽어 둔 것은 다시 묻지 않음
