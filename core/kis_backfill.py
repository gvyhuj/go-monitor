"""지난 기록을 한국투자증권 Open API로 다시 받기 (실행마다 조금씩, 끝나면 멈춤).

순서: ⓪ 외국인·기관·개인 일별 ① 이 종목 일봉 전체 ② KOSDAQ 지수 일봉 전체 ③ 이 종목 지난 날짜 1분봉 (최근 날부터 거슬러, 하루씩 통째로 바꿈).
KOSDAQ 지수의 지난 1분봉은 한투가 주지 않아 기록에 있는 것을 그대로 둠.
진행 상황은 system_state 'kis:backfill' (JSON)에 남김.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from statistics import median

from . import kis, naver
from .db import connect, get_state, set_state
from .macro import KOSDAQ, store_daily_kis

STATE = "kis:backfill"
FIRST_DAY = "2020-01-01"          # 이보다 앞 일봉은 찾지 않음 (상장 전이면 한투가 빈 결과)


def _state() -> dict:
    st = get_state(STATE)
    try:
        return json.loads(st["value"]) if st and st.get("value") else {}
    except ValueError:
        return {}


def _save(s: dict):
    set_state(STATE, json.dumps(s, ensure_ascii=False))


def _investor_detail(code: str, now: datetime, s: dict) -> str | None:
    """투자자별 매수량·매도량: 순매수가 들어온 새 날이 있으면 한 번 물어 채움 (하루 한 번, 아직 안 주면 한 시간 뒤 다시).
    지난 7일은 함께 다시 받아 나중에 고쳐진 값도 맞춤. 처음 한 번은 지난 날 전부."""
    with connect() as conn:
        last = conn.execute("SELECT MAX(bizdate) FROM investor_daily WHERE symbol=? AND foreign_net IS NOT NULL", (code,)).fetchone()[0]
    done, ts = s.get("inv_detail"), now.isoformat(timespec="minutes")
    if not last or (done and last <= done) or ts < (s.get("inv_detail_next") or ""):
        return None
    start = (datetime.strptime(done, "%Y%m%d") - timedelta(days=7)).date().isoformat() if done else FIRST_DAY
    s["inv_detail_next"] = (now + timedelta(hours=1)).isoformat(timespec="minutes")
    _save(s)
    rows = [r for r in kis.investors_range(code, start, now.date().isoformat()) if r.get("detail")]
    if not rows:
        return None
    with connect() as conn:
        conn.executemany("UPDATE investor_daily SET detail=? WHERE symbol=? AND bizdate=?",
                         [(json.dumps(r["detail"], separators=(",", ":")), code, r["date"]) for r in rows])
    s["inv_detail"] = max(r["date"] for r in rows)
    _save(s)
    # 값이 맞는지 기록에 남김 (둘 다 1에 가까워야 함): 네 투자자 매수 합계 ÷ 거래량, 외국인 매수 금액(백만 원) ÷ (매수량 × 종가)
    tot = [sum(r["detail"].get(k, [0])[0] or 0 for k in ("frgn", "orgn", "prsn", "etc")) / r["volume"] for r in rows if r.get("volume")]
    amt = [r["detail"]["frgn"][2] * 1e6 / (r["detail"]["frgn"][0] * r["close"]) for r in rows
           if r.get("close") and (r["detail"].get("frgn") or [0])[0] and r["detail"]["frgn"][2]]
    return (f"투자자별 매수·매도 {len(rows)}일" + (f" (매수 합계÷거래량 {median(tot):.2f}" if tot else " (거래량 없음")
            + (f", 금액 단위 {median(amt):.2f})" if amt else ")"))


def _day_extra(code: str, now: datetime, s: dict) -> str | None:
    """공매도·신용잔고·프로그램(한투)·외국인 보유 비율(네이버): 일봉에 새 날이 있으면 한 번씩. 처음엔 지난 날 전부, 그 뒤엔 지난 7일부터.
    아직 안 나왔으면 한 시간 뒤 다시, 늘 며칠 늦는 신용잔고는 하루 한 번만."""
    with connect() as conn:
        last = conn.execute("SELECT MAX(date) FROM daily_bars WHERE symbol=?", (code,)).fetchone()[0]
    say, st = [], s.setdefault("extra", {})
    for kind, name, fetch, hours in (("short", "공매도", kis.short_sales, 1), ("credit", "신용잔고", kis.credit_balance, 20),
                                     ("program", "프로그램", kis.program_trades, 1), ("hold", "외국인 보유", naver.foreign_hold, 1)):
        x = st.setdefault(kind, {})
        done = x.get("last")
        if not last or (done and last <= done) or now.isoformat(timespec="minutes") < x.get("next", ""):
            continue
        x["next"] = (now + timedelta(hours=hours)).isoformat(timespec="minutes")
        _save(s)
        try:
            rows = fetch(code, (datetime.fromisoformat(done) - timedelta(days=7)).date().isoformat() if done else FIRST_DAY, now.date().isoformat())
        except Exception as e:  # noqa: BLE001 - 하나가 실패해도 나머지는 받음
            say.append(f"{name} 실패({type(e).__name__}: {str(e)[:80]})")
            continue
        if rows and max(rows) > (done or ""):
            with connect() as conn:
                conn.executemany("INSERT OR REPLACE INTO day_extra(symbol, date, kind, data) VALUES (?, ?, ?, ?)",
                                 [(code, d, kind, json.dumps(v)) for d, v in rows.items()])
            x["last"] = max(rows)
            say.append(f"{name} {len(rows)}일({min(rows)}~{max(rows)})")
    _save(s)
    return " · ".join(say) or None


def run(code: str, now: datetime, max_days: int, log=None) -> str | None:
    """이번 실행에서 할 만큼 하고 한 줄 요약 (다 끝났으면 None)."""
    s = _state()
    if s.get("pause_until") and now.isoformat(timespec="minutes") < s["pause_until"]:
        return None                       # 한투가 '접속 자리 꽉 참'이라고 해서 쉬는 중 (시세 수집은 그대로)
    say = []
    end = now.date().isoformat()
    # 외국인·기관·개인 지난 기록 (한투가 주지 않는 날은 네이버 기록 그대로). 한투가 00:00~15:40엔 'TIME LIMIT'으로 거절해 그 뒤에만
    if not s.get("investors") and now.strftime("%H:%M") > "15:40":
        rows = sorted(kis.investors_range(code, FIRST_DAY, end), key=lambda r: r["date"])
        with connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO investor_daily(symbol, bizdate, foreign_net, organ_net, individual_net) "
                             "VALUES (?, ?, ?, ?, ?)", [(code, r["date"], r["foreign"], r["organ"], r["individual"]) for r in rows])
        d = lambda x: f"{x[:4]}-{x[4:6]}-{x[6:8]}"
        s["investors"] = {"n": len(rows), "from": d(rows[0]["date"]) if rows else None, "to": d(rows[-1]["date"]) if rows else None}
        _save(s)
        say.append(f"투자자 {len(rows)}일({s['investors']['from']}~{s['investors']['to']})"
                   + (f" · 일봉·1분봉은 {s['done'][:10]}에 이미 끝남" if s.get("done") else ""))
    if now.strftime("%H:%M") > "15:40":
        say += [m for m in (_investor_detail(code, now, s), _day_extra(code, now, s)) if m]
    if s.get("daily") and not s.get("daily_value"):      # 예전에 받아 둔 일봉에 없는 거래대금만 채움 (한 번, 2026-12-25)
        rows = kis.daily_range(code, FIRST_DAY, end)
        with connect() as conn:
            conn.executemany("UPDATE daily_bars SET value=? WHERE symbol=? AND date=?", [(r.get("value"), code, r["date"]) for r in rows])
        s["daily_value"] = len(rows)
        _save(s)
        say.append(f"거래대금 {len(rows)}일")
    if s.get("done"):
        return "한투로 지난 기록 다시 받기: " + " · ".join(say) if say else None
    if not s.get("daily"):
        rows = kis.daily_range(code, FIRST_DAY, end)
        n = store_daily_kis(code, rows)
        s["daily_value"] = n
        s["daily"] = {"n": n, "from": rows[0]["date"] if rows else None, "to": rows[-1]["date"] if rows else None}
        _save(s)
        say.append(f"일봉 {n}일({s['daily']['from']}~{s['daily']['to']})")
    if not s.get("kosdaq_daily"):
        with connect() as conn:
            first = conn.execute("SELECT MIN(date) FROM daily_bars WHERE symbol=?", (KOSDAQ,)).fetchone()[0] or FIRST_DAY
        rows = kis.daily_range(kis.KOSDAQ_INDEX, min(first, s["daily"].get("from") or first), end, index=True)
        n = store_daily_kis(KOSDAQ, rows)
        s["kosdaq_daily"] = {"n": n, "from": rows[0]["date"] if rows else None, "to": rows[-1]["date"] if rows else None}
        _save(s)
        say.append(f"KOSDAQ 일봉 {n}일({s['kosdaq_daily']['from']}~{s['kosdaq_daily']['to']})")
    # 지난 날짜 1분봉: 오늘 전 거래일을 최근부터 거슬러 (이미 한투로 바꾼 날은 건너뜀)
    with connect() as conn:
        days = [r[0] for r in conn.execute("SELECT date FROM daily_bars WHERE symbol=? AND date<? ORDER BY date DESC",
                                           (code, end))]
    done = set(s.get("minute_days") or [])
    todo = [d for d in days if d not in done]
    got, empty, err = 0, [], None
    s.setdefault("minute_empty", [])
    for d in todo[:max_days]:
        try:
            bars = kis.full_day_bars(code, d)
        except kis.KisError as e:            # 한투 응답 지연 등: 받은 날까지 저장하고 다음 실행에 이어서
            err = str(e)[:120]
            if "SESSION FULL" in err.upper():   # 접속 자리가 꽉 참: 6시간 쉬어 시세 수집 몫을 남김
                s["pause_until"] = (now + timedelta(hours=6)).isoformat(timespec="minutes")
                err += f" → {s['pause_until'][5:16].replace('T', ' ')}까지 쉼"
                _save(s)
            break
        if bars:
            with connect() as conn:
                conn.execute("DELETE FROM minute_bars WHERE symbol=? AND ts >= ? AND ts < ? || 'z'", (code, d, d))
                conn.executemany("INSERT OR REPLACE INTO minute_bars(symbol, ts, open, high, low, close, volume, source) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?, 'kis_backfill')",
                                 [(code, b["ts"], b["open"] or b["close"], b["high"] or b["close"], b["low"] or b["close"],
                                   b["close"], int(b["volume"] or 0)) for b in bars if b.get("close")])
            got += 1
        else:
            empty.append(d)                 # 한투가 주지 않는 날 (너무 오래됨 등): 기록에 있는 것을 그대로 둠
        done.add(d)
        s["minute_days"] = sorted(done)       # 하루마다 진행 상황 저장 (중간에 끊겨도 받은 날은 다시 받지 않음)
        s["minute_empty"] = sorted(set(s["minute_empty"]) | set(empty))
        _save(s)
    left = len([d for d in days if d not in done])
    if todo:
        say.append(f"1분봉 {got}일 받음" + (f", 한투에 없음 {len(empty)}일" if empty else "") + f", 남은 날 {left}일"
                   + (f" (중간에 멈춤: {err}, 다음 실행에 이어서)" if err else ""))
    if not left:
        s["done"] = now.isoformat(timespec="minutes")
        e = s["minute_empty"]
        say.append(f"다시 받기 끝: 1분봉 {len(s['minute_days']) - len(e)}일"
                   + (f" (한투에 없는 날 {len(e)}일: {e[0]}~{e[-1]}, 기록에 있던 값 유지)" if e else "")
                   + ". KOSDAQ 지난 1분봉은 한투가 주지 않아 기록 그대로")
    _save(s)
    return "한투로 지난 기록 다시 받기: " + " · ".join(say) if say else None
