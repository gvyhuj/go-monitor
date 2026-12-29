"""시세 수집 → DB 저장.

감시 엔진(monitor.py)이 주기적으로 호출합니다.
- 장중: 당일 1분봉(이 종목, KOSDAQ)과 현재가를 20초마다 갱신
- 장 마감 후 1회: 당일 데이터 최종 반영
- 시작 시 1회: 최근 약 7거래일 과거 분봉 보충 (빠진 구간 보완)
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone

import json as _json_mod

from . import daum, naver
from .db import connect, get_state, set_state

KST = timezone(timedelta(hours=9))
KOSDAQ = "KOSDAQ"


def kst_now() -> datetime:
    """PC 시간대 설정과 관계없이 한국 시간 (tz 정보 없는 datetime)."""
    return datetime.now(KST).replace(tzinfo=None)


def is_weekday(d: date) -> bool:
    return d.weekday() < 5


def is_market_window(now: datetime) -> bool:
    """정규장 + 앞뒤 여유 (08:59 ~ 15:36)."""
    return is_weekday(now.date()) and time(8, 59) <= now.time() <= time(15, 36)


def _upsert(symbol: str, bars: list[naver.Bar], source: str, replace: bool) -> int:
    if not bars:
        return 0
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            f"""{verb} INTO minute_bars
                (symbol, ts, open, high, low, close, volume, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(symbol, b.ts, b.open, b.high, b.low, b.close, b.volume, source) for b in bars],
        )
        return conn.total_changes - before


def completed_only(bars: list[naver.Bar], now: datetime) -> list[naver.Bar]:
    """아직 진행 중인 현재 1분봉은 제외 (거래량이 덜 집계된 상태라서)."""
    cur_minute = now.replace(second=0, microsecond=0).isoformat(timespec="minutes")
    return [b for b in bars if b.ts < cur_minute]


def _kis_bars(rows) -> list[naver.Bar]:
    return [naver.Bar(ts=r["ts"], open=r["open"] or r["close"], high=r["high"] or r["close"], low=r["low"] or r["close"],
                      close=r["close"], volume=int(r["volume"] or 0)) for r in rows if r.get("close")]


def sync_today(code: str, is_index: bool = False, now: datetime | None = None) -> int:
    now = now or kst_now()
    symbol = KOSDAQ if is_index else code
    from . import kis
    if kis.enabled():                    # 한국투자증권 (열쇠가 있으면 시세는 모두 한투)
        n = now.replace(tzinfo=None)
        if is_index:
            rows = kis.index_bars()
        else:
            with connect() as conn:
                since = conn.execute("SELECT MAX(ts) FROM minute_bars WHERE symbol=? AND source='kis' AND ts >= ?",
                                     (symbol, n.date().isoformat())).fetchone()[0]
            rows = kis.today_bars(code, n, since)
        return _upsert(symbol, completed_only(_kis_bars(rows), now), "kis", replace=True)
    bars = completed_only(naver.fetch_today_minutes(code, is_index=is_index), now)
    return _upsert(symbol, bars, "naver_today", replace=True)


def sync_history(code: str, days: int = 14, now: datetime | None = None) -> int:
    """과거 분봉 보충. 이미 있는 분봉(당일 분봉 OHLC 등)은 덮어쓰지 않음. 한투를 쓰면 지난 분봉은 kis_backfill이 채움."""
    from . import kis
    if kis.enabled():
        return 0
    now = now or kst_now()
    bars = naver.fetch_history_minutes(code, now.date() - timedelta(days=days), now.date())
    return _upsert(code, completed_only(bars, now), "naver_history", replace=False)


def verified_regular_close(code: str, day: str) -> dict | None:
    st = get_state(f"regular_close:{code}:{day}")
    try:
        data = json.loads(st["value"]) if st else None
        if data and data.get("source") == "kis_regular_minute" and data.get("asof") == day + "T15:30" \
                and data.get("date") == day and data.get("close", 0) > 0 \
                and data.get("confirmed_at", "") >= day + "T15:30:00":
            return data
    except (ValueError, TypeError):
        pass
    return None


def _confirm_closing_minute(code: str, now: datetime):
    """조회 시각과 무관하게 한투가 15:30으로 명시한 실제 봉으로 마감값을 확인한다."""
    from . import kis
    day = now.date().isoformat()
    rows = kis.index_minutes() if code == KOSDAQ else kis.minutes(code, "153000")
    rows = [r for r in rows if r["ts"][:10] == day and "09:00" <= r["ts"][11:] <= "15:30"]
    point = next((r for r in rows if r["ts"] == day + "T15:30" and (r.get("close") or 0) > 0), None)
    if not point:
        return
    # 첫 마감 수집의 0거래량 임시 봉도 실제 API 분봉으로 보완. 현재가로 봉을 만들지 않는다.
    _upsert(code, _kis_bars(rows), "kis", replace=True)
    with connect() as conn:
        daily = conn.execute("SELECT date,open,high,low,close,volume,base FROM daily_bars WHERE symbol=? AND date=?", (code, day)).fetchone()
        prev = conn.execute("SELECT close FROM daily_bars WHERE symbol=? AND date<? ORDER BY date DESC LIMIT 1", (code, day)).fetchone()
        if not daily:
            return
        final = dict(daily)
        final.update(close=point["close"], source="kis_regular_minute", asof=point["ts"],
                     confirmed_at=now.isoformat(timespec="seconds"))
        final["base"] = final["base"] or (prev[0] if prev else None)
        conn.execute("UPDATE daily_bars SET close=? WHERE symbol=? AND date=?", (point["close"], code, day))
    set_state(f"regular_close:{code}:{day}", json.dumps(final))


def _apply_regular_close(out: dict, code: str, day: str):
    final = verified_regular_close(code, day)
    if not final:
        out.pop("regular_close", None)
        out["regular_close_pending"] = True
        return
    base = final.get("base") or (out["price"] - out["change"] if out.get("change") is not None else None)
    out.pop("regular_close_pending", None)
    out.update(price=final["close"], open=final["open"], high=final["high"], low=final["low"], volume=final["volume"],
               regular_close=final, traded_at=day + "T15:30:00")
    out["change"] = final["close"] - base if base else None
    out["change_pct"] = (final["close"] / base - 1) * 100 if base else None


def _ensure_regular_closes(code: str, now: datetime):
    """마감 직후 수정될 수 있는 일봉을 10분 간격으로 재확인. 18:30 이후 최종 확인 뒤에는 유지."""
    from . import macro
    if now.strftime("%H:%M") < "15:31":
        return
    day = now.date().isoformat()
    def needs_refresh(c):
        final = verified_regular_close(c, day)
        if not final:
            return True
        checked = datetime.fromisoformat(final["confirmed_at"])
        if now.strftime("%H:%M") <= "18:30":
            return now - checked >= timedelta(minutes=10)
        return checked < now.replace(hour=18, minute=30, second=0, microsecond=0)
    missing = [c for c in (code, KOSDAQ) if needs_refresh(c)]
    key = f"regular_close_check:{code}:{day}:minute_v1"
    old = get_state(key)
    if missing and (not old or now - datetime.fromisoformat(old["value"]) >= timedelta(minutes=10)):
        set_state(key, now.isoformat(timespec="seconds"))
        for c in missing:
            macro._sync_daily_kis(c, days=1)  # 전체 과거 일봉 대신 해당 날짜 주변만, 종목당 1건 조회
            try:
                _confirm_closing_minute(c, now)
            except naver.DataSourceError:
                pass  # 기존 확인값 유지, 실패 재시도도 10분 간격
    # 현재가 재조회 간격이 아직 안 되었더라도 기존 화면용 값은 확인된 마감값으로 즉시 정규화.
    for c in (code, KOSDAQ):
        saved = get_state(f"quote:{c}")
        quote = json.loads(saved["value"]) if saved else None
        final = verified_regular_close(c, day)
        if quote and quote.get("after") and quote["after"].get("source") != "kis":
            quote.pop("after")
            set_state(f"quote:{c}", json.dumps(quote))
        if quote and not final and str(quote.get("traded_at", ""))[:10] == day:
            quote.pop("regular_close", None)
            quote.update(regular_close_pending=True, market_status="CLOSE")
            set_state(f"quote:{c}", json.dumps(quote))
        if quote and final and str(quote.get("traded_at", ""))[:10] == day and quote.get("regular_close") != final:
            _apply_regular_close(quote, c, day)
            quote.pop("regular_close_pending", None)
            quote["market_status"] = "CLOSE"
            set_state(f"quote:{c}", json.dumps(quote))


def _kis_quotes(code: str):
    """장중은 한투 현재가, 마감 후 기록은 시각을 확인한 15:30 분봉.
    현재가 조회 시각을 15:30 확정 종가의 근거로 사용하지 않는다.
    """
    from . import kis
    now = kst_now().replace(tzinfo=None)
    q = kis.quote(code)
    with connect() as conn:
        last_day = conn.execute("SELECT MAX(substr(ts,1,10)) FROM minute_bars WHERE symbol=?", (code,)).fetchone()[0]
    hm = now.strftime("%H:%M")
    is_today = last_day == now.date().isoformat()
    if is_today and hm >= "15:30":
        _ensure_regular_closes(code, now)
    open_ = is_today and "09:00" <= hm < "15:30"
    at = f"{now.date().isoformat()}T{hm}:00" if open_ else f"{last_day or now.date().isoformat()}T15:30:00"
    out = {"name": None, "price": q["price"], "change": q["change"], "change_pct": q["rate"], "open": q["open"],
           "high": q["high"], "low": q["low"], "volume": q["volume"],
           "value_text": f"{q['value'] / 1e8:.2f}억" if q.get("value") else None,
           "market_cap": q["market_cap_100m"] * 1e8 if q.get("market_cap_100m") else None,
           "market_status": "OPEN" if open_ else "CLOSE", "traded_at": at, "fetched_at": now.isoformat(timespec="seconds")}
    if not open_:
        out["latest_quote"] = {"price": q["price"], "date": now.date().isoformat(),
                               "queried_at": now.isoformat(timespec="seconds"), "source": "kis_current"}
        _apply_regular_close(out, code, at[:10])
    after = _kis_after(code, now, is_today, out.get("regular_close"), q)
    status = get_state(f"after_status:{code}")
    if status:
        out["overtime_status"] = json.loads(status["value"])
    if after and after["date"] == (last_day or "")[:10]:
        out["after"] = after
    set_state(f"quote:{code}", json.dumps(out, ensure_ascii=False))
    set_state(f"fund:{code}", json.dumps({"info": {"per": q.get("per"), "pbr": q.get("pbr")},
                                          "fetched_at": now.isoformat(timespec="minutes")}, ensure_ascii=False))
    try:                                   # KOSDAQ 지수 현재가는 보조 정보: 실패해도 이 종목 현재가는 그대로 (다음 실행에 다시)
        k = kis.index_quote()
    except kis.KisError:
        return
    index = {"price": k["price"], "change": k["change"], "change_pct": k["rate"],
             "market_status": out["market_status"], "traded_at": at, "fetched_at": out["fetched_at"]}
    if not open_:
        _apply_regular_close(index, KOSDAQ, at[:10])
    set_state(f"quote:{KOSDAQ}", json.dumps(index, ensure_ascii=False))


def _kis_after(code: str, now: datetime, is_today: bool, regular: dict | None, q: dict | None) -> dict | None:
    """그날 거래소 애프터마켓(16:00~20:00) 가격. 2026-09-14부터 시간외 단일가가 폐지되고 애프터마켓이 생겨,
    장 마감 뒤 한투 현재가(q, 정기 수집에서 이미 받는 값)가 애프터마켓 마지막 거래가임 (2026-11-05 실측: 종가 9,140 → 9,190).
    현재가가 종가와 다르거나 누적 거래량이 정규장 거래량보다 늘었으면 거래가 있었던 것으로 보고 남김 (20:10 뒤엔 마지막 값).
    rate·change는 정규장 종가 대비."""
    st = get_state(f"after:{code}")
    try:
        saved = json.loads(st["value"]) if st and st.get("value") else None
    except ValueError:
        saved = None
    if saved and saved.get("source") != "kis":
        saved = None
        set_state(f"after:{code}", "null")  # 이전 네이버 보완값은 장 종료 후에도 재사용하지 않음
    close = (regular or {}).get("close")
    hm = now.strftime("%H:%M")
    if is_today and "16:00" <= hm <= "20:10":
        status = {"date": now.date().isoformat(), "queried_at": now.isoformat(timespec="seconds"), "state": "unavailable"}
        price, volume = (q or {}).get("price") or 0, (q or {}).get("volume") or 0
        regular_volume = (regular or {}).get("volume")
        if not q:
            status["state"] = "error"
        elif price > 0 and close and (price != close or (regular_volume and volume > regular_volume)):
            saved = {"date": now.date().isoformat(), "price": price, "volume": volume, "source": "kis", "session": "krx_after",
                     "at": min(hm, "20:00"), "queried_at": now.isoformat(timespec="minutes")}
            set_state(f"after:{code}", json.dumps(saved))
            _keep_after_day(code, saved["date"], {"price": price, "volume": volume, "source": "kis", "at": saved["at"]})
            status["state"] = "ok"
        set_state(f"after_status:{code}", json.dumps(status))
    if saved and saved.get("date") == now.date().isoformat() and close:
        saved = {**saved, "change": saved["price"] - close, "rate": saved["price"] / close - 1}
    return saved


AFTER_FROM = "2026-09-14"      # 거래소 애프터마켓(16:00~20:00) 시작일 (시간외 단일가 폐지)


def _keep_after_day(code: str, day: str, rec: dict):
    st = get_state(f"after_days:{code}")
    hist = json.loads(st["value"]) if st and st.get("value") else {}
    hist[day] = rec
    set_state(f"after_days:{code}", json.dumps(hist))


def after_history(code: str) -> int:
    """지난 날 애프터마켓 마지막 가격 {날짜: {price, volume}} (after_days:{code}). 그날 한투로 받은 값은 _kis_after가 남기고,
    한투 기록이 없는 날만 여기서 채움. 네이버 일별 종가는 애프터마켓 마지막 체결까지 포함하므로
    한투 정규장 종가와 다른 날만 남김 (2026-11-05·06 실측: 네이버 9,190·8,770 = 한투로 확인한 애프터마켓 값).
    처음 한 번 + 평일 20:11 뒤 하루 한 번 네이버에 한 번만 물음 (한투는 부르지 않음)."""
    from . import macro
    now = kst_now()
    day, hm = now.date().isoformat(), now.strftime("%H:%M")
    st = get_state(f"after_days_checked:{code}")
    if st and st.get("value") and (st["value"] >= day or now.weekday() > 4 or hm < "20:11"):
        return 0
    try:
        rows = macro.fetch_naver_prices(code, 1)
    except naver.DataSourceError:
        return 0
    with connect() as conn:
        reg = dict(conn.execute("SELECT date, close FROM daily_bars WHERE symbol=? AND date>=?", (code, AFTER_FROM)).fetchall())
    old = get_state(f"after_days:{code}")
    hist = json.loads(old["value"]) if old and old.get("value") else {}
    for r in rows:
        d = r["date"]
        if d < AFTER_FROM or d not in reg or (d == day and hm < "20:11") or (hist.get(d) or {}).get("source") == "kis":
            continue        # 오늘은 애프터마켓이 끝난 뒤에만, 그날 한투로 직접 받은 값은 그대로
        if r["close"] != reg[d]:
            hist[d] = {"price": r["close"], "volume": r["volume"]}
        else:
            hist.pop(d, None)
    set_state(f"after_days:{code}", json.dumps(hist))
    set_state(f"after_days_checked:{code}", day)
    return len(hist)


def update_quotes(code: str):
    from . import kis
    if kis.enabled():
        return _kis_quotes(code)
    q = naver.fetch_quote(code)
    set_state(f"quote:{code}", json.dumps(q, ensure_ascii=False))
    try:                                   # 주가 기록 오른쪽 '주요 숫자' 칸용 네이버 숫자 (10분에 한 번)
        st = get_state(f"naver_snapshot:{code}")
        old = json.loads(st["value"]) if st and st.get("value") else {}
        if not old.get("fetched_at") or kst_now().replace(tzinfo=None) - datetime.fromisoformat(old["fetched_at"]) >= timedelta(minutes=10):
            snap = naver.fetch_snapshot(code)
            snap["fetched_at"] = kst_now().replace(tzinfo=None).isoformat(timespec="minutes")
            set_state(f"naver_snapshot:{code}", json.dumps(snap, ensure_ascii=False))
    except (naver.DataSourceError, ValueError, TypeError):
        pass
    try:
        k = naver.fetch_quote(KOSDAQ, is_index=True)
        set_state(f"quote:{KOSDAQ}", json.dumps(k, ensure_ascii=False))
    except naver.DataSourceError:
        pass  # 지수 현재가는 보조 정보


def purge_old_bars(keep_days: int):
    """오래된 분봉 정리. 이상변동 전후 구간은 이벤트 분석용으로 남김. keep_days가 0 이하면 지우지 않음(영구 보관)."""
    if keep_days <= 0:
        return
    cutoff = (kst_now() - timedelta(days=keep_days)).isoformat(timespec="minutes")
    with connect() as conn:
        conn.execute(
            """
            DELETE FROM minute_bars
            WHERE ts < ?
              AND NOT EXISTS (
                SELECT 1 FROM events e
                WHERE datetime(minute_bars.ts) BETWEEN datetime(e.start_ts, '-60 minutes')
                                                   AND datetime(e.last_ts, '+130 minutes')
              )
              AND NOT EXISTS (
                SELECT 1 FROM pr_events p
                WHERE datetime(minute_bars.ts) BETWEEN datetime(p.published_ts, '-60 minutes')
                                                   AND datetime(p.published_ts, '+130 minutes')
              )
            """,
            (cutoff,),
        )


def record_ok(note: str = ""):
    set_state("data_status", "ok" + (f": {note}" if note else ""))
    set_state("data_last_ok", kst_now().isoformat(timespec="seconds"))


def record_error(err: Exception):
    set_state("data_status", f"error: {err}")


# ------------------------------------------------------------------ 원인 분석용 수집

def fetch_traders(code: str) -> dict:
    """거래원(증권사 창구) 그날 누적: 한투 열쇠가 있으면 한투, 없으면 네이버 (로컬 실행용)."""
    from . import kis
    return kis.members(code) if kis.enabled() else naver.fetch_trader_info(code)


def snapshot_traders(code: str, now: datetime | None = None) -> int:
    """거래원(증권사 창구) 당일 누적 수량을 1분 단위로 저장. 한투는 상위 5위 밖 쪽 수량을 주지 않아 NULL(모름)."""
    now = now or kst_now()
    info = fetch_traders(code)
    today = now.strftime("%Y%m%d")
    rows = [t for t in info["traders"] if (t.get("bizdate") or today) == today]
    if not rows:
        return 0
    ts = now.replace(second=0, microsecond=0).isoformat(timespec="minutes")
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO trader_snapshots(symbol, ts, trader_no, name, buy, sell, is_foreign, "
            "buy_top5, sell_top5) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(code, ts, t["trader_no"], t["name"], t["buy"], t["sell"], int(t["foreign"]),
              int(t["buy_top5"]), int(t["sell_top5"])) for t in rows],
        )
        if info.get("foreign_buy") is not None or info.get("foreign_sell") is not None:
            conn.execute("INSERT OR REPLACE INTO broker_foreign_snapshots(symbol, ts, buy, sell) VALUES (?, ?, ?, ?)",
                         (code, ts, info.get("foreign_buy"), info.get("foreign_sell")))
    return len(rows)


EST_SLOTS = (time(9, 30), time(10, 0), time(11, 20), time(13, 20), time(14, 30))      # 추정가집계가 나오는 시각


def _investor_est(code: str, now: datetime) -> dict:
    s = get_state(f"investor_est:{code}")
    est = json.loads(s["value"]) if s and s.get("value") else {}
    return est if est.get("date") == now.date().isoformat() else {"date": now.date().isoformat()}


def investor_est_due(code: str, now: datetime) -> bool:
    """새 집계가 나왔을 시각인데 아직 못 받았으면 물음. 늦게 나오면 10분마다 다시 (한투 호출을 하루 몇 번으로)."""
    est = _investor_est(code, now)
    return est.get("slot", 0) < sum(t <= now.time() for t in EST_SLOTS) and (
        not est.get("tried") or now - datetime.fromisoformat(est["tried"]) >= timedelta(minutes=10))


def sync_investor_est(code: str, now: datetime) -> int:
    """장중 외국인·기관 추정 순매수 (거래소 확정치는 장 마감 뒤에만 나옴). 받은 집계 차례를 돌려줌."""
    from . import kis
    key, est = f"investor_est:{code}", _investor_est(code, now)
    est["tried"] = now.isoformat()
    set_state(key, json.dumps(est))
    got = kis.investor_estimate(code)
    # 응답에 날짜가 없어, 아직 나올 때가 아닌 차례면 어제 값 → 버림
    if got and est.get("slot", 0) < got["slot"] <= sum(t <= now.time() for t in EST_SLOTS):
        set_state(key, json.dumps({**est, **got}))
        return got["slot"]
    return 0


def save_trader_daily(code: str, info: dict, date: str):
    now = kst_now().isoformat(timespec="minutes")
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO trader_daily(symbol, date, source, name, buy, sell, is_foreign, buy_top5, "
            "sell_top5, captured_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(code, date, info["source"], t["name"], t["buy"], t["sell"], int(t["foreign"]),
              int(t["buy_top5"]), int(t["sell_top5"]), now) for t in info["traders"]],
        )


def _norm(name: str) -> str:
    return (name or "").replace(" ", "").replace("증권", "").replace("투자", "")


def crosscheck_traders(code: str, now: datetime | None = None) -> dict:
    """네이버와 다음 금융 거래원을 거의 같은 시각에 받아 비교.

    두 곳 모두 코스콤이 제공하는 '매매 상위 5개사' 자료를 보여주므로 값이 같아야 한다.
    받는 순간 사이에 체결이 있으면 상위권 수량이 조금 다를 수 있어, 같은 창구의 값이
    1% 또는 50주 이내면 일치로 본다.
    """
    now = now or kst_now()
    n = naver.fetch_trader_info(code)
    d = daum.fetch_trader_ranks(code, "TODAY")
    dn = {_norm(t["name"]): t for t in d["traders"]}
    compared, matched, diffs, frozen = 0, 0, [], []
    for t in n["traders"]:
        o = dn.get(_norm(t["name"]))
        if not o:
            continue
        for side in ("buy", "sell"):
            a, b = t[side], o[side]
            if a == 0 and b == 0:
                continue
            live = t[f"{side}_top5"] and o[f"{side}_top5"]
            item = {"name": t["name"], "side": "매수" if side == "buy" else "매도", "naver": a, "daum": b}
            if not live:
                if a != b:
                    frozen.append(item)   # 5위 밖에서 멈춘 값: 멈춘 시점 차이로 다를 수 있어 판정에서 제외
                continue
            compared += 1
            if abs(a - b) <= max(50, 0.01 * max(a, b)):
                matched += 1
            else:
                diffs.append(item)
    nn = {_norm(t["name"]) for t in n["traders"]}
    missing = [{"name": o["name"], "buy": o["buy"], "sell": o["sell"], "foreign": o["foreign"],
                "buy_top5": o["buy_top5"], "sell_top5": o["sell_top5"]}
               for k, o in dn.items() if k not in nn and (o["buy_top5"] or o["sell_top5"])]
    fsum_ok = n["foreign_buy"] == d["foreign_buy"] and n["foreign_sell"] == d["foreign_sell"]
    result = {"ts": now.isoformat(timespec="minutes"), "compared": compared, "matched": matched,
              "diffs": diffs[:6], "frozen_diffs": frozen[:6], "missing_in_naver": missing, "foreign_sum": {"naver": [n["foreign_buy"], n["foreign_sell"]],
                                                 "daum": [d["foreign_buy"], d["foreign_sell"]], "same": fsum_ok}}
    set_state(f"trader_crosscheck:{code}", _json_mod.dumps(result, ensure_ascii=False))
    return result


def last_crosscheck(code: str):
    s = get_state(f"trader_crosscheck:{code}")
    try:
        return _json_mod.loads(s["value"]) if s and s.get("value") else None
    except ValueError:
        return None


def sync_broker_side_daily(code: str, n: int = 30) -> int:
    rows = daum.fetch_trader_histories(code, n)
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO broker_side_daily(symbol, date, foreign_buy, foreign_sell, foreign_net, "
            "domestic_buy, domestic_sell, domestic_net) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(code, r["date"], r["foreign_buy"], r["foreign_sell"], r["foreign_net"], r["domestic_buy"],
              r["domestic_sell"], r["domestic_net"]) for r in rows if r["date"]],
        )
    return len(rows)


def sync_research(code: str) -> int:
    rows = naver.fetch_research(code)
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO research(id, symbol, broker, title, date, url) VALUES (?, ?, ?, ?, ?, ?)",
            [(r["id"], code, r["broker"], r["title"], r["date"], r["url"]) for r in rows],
        )
    return len(rows)


def end_of_day_traders(code: str, peers: list[str], now: datetime | None = None):
    """장 마감 시점 거래원 저장 (이 종목 + 같은 테마 대형 종목. 한투, 열쇠가 없으면 네이버)."""
    now = now or kst_now()
    date = now.date().isoformat()
    for c in [code] + list(peers):
        try:
            save_trader_daily(c, fetch_traders(c), date)
        except Exception:
            continue


def sync_news(code: str, n: int = 20) -> int:
    items = naver.fetch_news(code, n)
    now = kst_now().isoformat(timespec="seconds")
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO news(id, symbol, ts, office, title, body, url, cluster, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(f"{code}:{i['id']}", code, i["ts"], i["office"], i["title"], i["body"], i["url"], i["cluster"], now)
             for i in items],
        )
        return conn.total_changes - before


def sync_disclosures(code: str, n: int = 20) -> int:
    """공시 목록: DART(비밀값 DART_API_KEY가 있으면) → 없으면 예전처럼 네이버. 시각은 KIND에서."""
    from . import dart
    full = False
    if dart.enabled():
        added, full = dart.sync(code)
    else:
        items = naver.fetch_disclosures(code, n)
        now = kst_now().isoformat(timespec="minutes")
        with connect() as conn:
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO disclosures(no, symbol, date, title, kind, summary, first_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(i["no"], code, i["date"], i["title"], i["kind"], i["summary"], now) for i in items],
            )
            added = conn.total_changes - before
    from . import kind
    today = kst_now().date()
    try:                                    # 공시 접수 시각 (기사보다 먼저 나왔는지 보려고)
        since = today - timedelta(days=400)
        if full:                            # DART 전체 기록을 처음 받은 날: 시각도 가장 오래된 공시까지
            with connect() as conn:
                first = conn.execute("SELECT MIN(date) FROM disclosures WHERE symbol=?", (code,)).fetchone()[0]
            since = min(since, date.fromisoformat(first)) if first else since
        kind.fill_times(code, since, today, add_exchange=dart.enabled())
    except Exception as e:                  # noqa: BLE001 - 시각이 없어도 공시 목록은 그대로
        print(f"::warning title=공시 시각::{type(e).__name__}: {str(e)[:150]}", flush=True)
    try:                                    # 단일가매매 공시 원문 (안내 팝업). 못 읽으면 다음 수집 때 다시
        if kind.sync_single_notice(code, today):
            print("::notice title=단일가매매 공시 원문::읽음", flush=True)
    except Exception as e:                  # noqa: BLE001 - 원문이 없으면 팝업에 제목·기간·링크만
        print(f"::warning title=단일가매매 공시 원문::{type(e).__name__}: {str(e)[:150]}", flush=True)
    return added


def sync_investor(code: str) -> int:
    from . import kis
    if kis.enabled():
        rows = [{"bizdate": r["date"], "foreign": r["foreign"], "organ": r["organ"], "individual": r["individual"],
                 "close": None, "volume": None, "foreign_ratio": None} for r in kis.investors(code) if r.get("date")]
    else:
        rows = naver.fetch_investor_trend(code, 30)
    with connect() as conn:
        conn.executemany(
            "INSERT INTO investor_daily(symbol, bizdate, foreign_net, organ_net, individual_net, "
            "close, volume, foreign_ratio) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(symbol, bizdate) DO UPDATE SET foreign_net=excluded.foreign_net, organ_net=excluded.organ_net, "
            "individual_net=excluded.individual_net, close=excluded.close, volume=excluded.volume, "
            "foreign_ratio=excluded.foreign_ratio",      # 매수량·매도량(detail)은 그대로 둠
            [(code, r["bizdate"], r["foreign"], r["organ"], r["individual"], r["close"], r["volume"],
              r["foreign_ratio"]) for r in rows],
        )
    return len(rows)


def sync_market_days(today: date) -> int:
    """거래소 개장·휴장일을 받아 쌓음 (단일가매매 안내 팝업의 종료일 계산용). 지난 것은 한 달만 둠."""
    from . import kis
    st = get_state("market_days")
    days = {**(json.loads(st["value"]) if st else {}), **kis.market_days(today.isoformat())}
    since = (today - timedelta(days=30)).isoformat()
    set_state("market_days", json.dumps({d: v for d, v in days.items() if d >= since}))
    return len(days)


def investor_stale(code: str, today: date) -> bool:
    """투자자별 순매수 기록이 비었는지: 오늘 전 마지막 거래일(일봉 기준) 값이 없으면 True (장중이라도 바로 다시 받게)."""
    with connect() as conn:
        last_day = conn.execute("SELECT MAX(date) FROM daily_bars WHERE symbol=? AND date<?",
                                (code, today.isoformat())).fetchone()[0]
        last_inv = conn.execute("SELECT MAX(bizdate) FROM investor_daily WHERE symbol=?", (code,)).fetchone()[0]
    if not last_day:
        return False
    return not last_inv or last_inv < last_day.replace("-", "")


def purge_related_bars(main_symbol: str, keep_days: int = 10):
    """같은 업종 종목 분봉은 짧게 보관 (이상변동 전후는 유지)."""
    cutoff = (kst_now() - timedelta(days=keep_days)).isoformat(timespec="minutes")
    with connect() as conn:
        conn.execute(
            """
            DELETE FROM minute_bars
            WHERE symbol NOT IN (?, ?) AND ts < ?
              AND NOT EXISTS (
                SELECT 1 FROM events e
                WHERE datetime(minute_bars.ts) BETWEEN datetime(e.start_ts, '-60 minutes')
                                                   AND datetime(e.last_ts, '+130 minutes'))
            """,
            (main_symbol, KOSDAQ, cutoff),
        )
        conn.execute("DELETE FROM trader_snapshots WHERE ts < ?", (cutoff,))
        conn.execute("DELETE FROM broker_foreign_snapshots WHERE ts < ?", (cutoff,))
        # 시장 전체 뉴스는 60일만 보관 (저장 용량을 작게)
        conn.execute("DELETE FROM macro_news WHERE ts < ?",
                     ((kst_now() - timedelta(days=60)).isoformat(timespec="minutes"),))
