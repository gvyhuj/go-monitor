"""1회용 (2026-12-23 사용자 승인): 새 화면을 실제 기록으로 미리 만들어 확인. 쓰고 나면 지움.
build = 백업을 풀어 임시 비밀번호로 사이트를 만들고 숫자를 셈, lock = 결과를 공개 열쇠로 잠가 출력."""
import base64, io, json, os, secrets, sys, tarfile, time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
OUT = Path("preview_out")


def build():
    from core import db, observatory, sitebuild
    assert sitebuild.restore_db(Path("restore"), db.DB_PATH, os.environ.get("GO_DATA_KEY") or os.environ["GO_SITE_PASSWORD"])
    db.init_db()
    real, spent = observatory.add_hour, []

    def timed(*a):
        t = time.monotonic(); real(*a); spent.append(round(time.monotonic() - t, 2))
    observatory.add_hour = timed
    now, lines, t = datetime.now(timezone(timedelta(hours=9))), [], time.monotonic()
    items = sitebuild.refresh_items(now, lines.append)
    took = round(time.monotonic() - t, 1)
    pw = secrets.token_urlsafe(16)
    sitebuild.build(Path("preview_site"), pw, secrets.token_bytes(16), items)
    raw = {k: v for k, v, _ in items}
    rows, hours = json.loads(raw["reactions"])["items"], json.loads(raw["hours"])
    arts = {a["id"]: a for a in json.loads(raw["articles"])["items"]}
    discs = {a["id"]: a for a in json.loads(raw["disclosures"])["items"]}
    with db.connect() as c:
        import webserver as ws
        sym = ws.load_settings()["symbol"]
        px = dict(c.execute("SELECT substr(ts,1,16), close FROM minute_bars WHERE symbol=? AND close>0", (sym,)))
    kq = defaultdict(list)
    table, check, pick, months = defaultdict(Counter), Counter(), {}, defaultdict(Counter)
    for r in sorted(rows, key=lambda r: r.get("ts") or "", reverse=True):
        h = r.get("hour") or {}
        kind = "공시" if r["id"] in discs else "기사"
        until = h.get("until") or "1시간"
        state = "값 있음" if h.get("own") is not None else "시작 전" if not h.get("start") else "값 없음"
        table[kind + " " + until][state] += 1
        months[(r.get("ts") or "")[:7]][state] += 1
        if h.get("own") is not None:
            table[kind + " " + until]["KOSDAQ 없음"] += h.get("kq") is None
            kq[until + (" 없음" if h.get("kq") is None else " 있음")].append(r["ts"][:10])
            table[kind + " " + until]["평소 부족"] += h.get("usual") is None
            pick.setdefault(kind + " " + until, r["id"])
            if until in ("1시간", "close"):      # 1분봉에서 따로 다시 계산해 맞는지
                t0 = datetime.fromisoformat(h["start"][:16])
                end = h["start"][:10] + "T15:30" if until == "close" else (t0 + timedelta(hours=1)).isoformat(timespec="minutes")
                a, b = h.get("price"), px.get(end)
                check["일치" if a and b and abs(b / a - 1 - h["own"]) < 1e-6 else "비교할 값 없음" if not (a and b) else "다름"] += 1
    shown = [a for a in arts.values() if not a.get("hidden") and a.get("category") != "단순 언급" and a.get("ts")]
    days = Counter(a["ts"][:10] for a in shown)
    trading = {d["date"] for d in json.loads(raw["daily"])["days"]} if isinstance(json.loads(raw["daily"]), dict) and "days" in json.loads(raw["daily"]) else None
    busy = [d for d, _ in days.most_common() if d in {k[:10] for k in px}][:2]
    usual = sorted(h["usual"] for h in hours.values() if h.get("usual") is not None)
    own = sorted(abs(h["own"]) for h in hours.values() if h.get("own") is not None)
    stat = {"전체 만들기 초": took, "add_hour 초": spent, "기록": lines, "종류별": table, "다시 계산": check, "KOSDAQ 날짜 범위": {k: [min(v), max(v), len(v)] for k, v in kq.items()},
            "달별": {k: months[k] for k in sorted(months)}, "소식 많은 날": days.most_common(5), "고른 날": busy,
            "가장 긴 제목": max((len(a["title"]) for a in shown), default=0), "크기 KB": {k: len(raw[k]) // 1024 for k in ("hours", "reactions", "articles")},
            "평소 최소·중앙·최대": [usual[0], usual[len(usual) // 2], usual[-1]] if usual else None,
            "변화 크기 중앙·최대": [own[len(own) // 2], own[-1]] if own else None, "분봉 날 수": len({k[:10] for k in px})}
    (OUT / "stat.json").write_text(json.dumps(stat, ensure_ascii=False, indent=1))
    Path("preview_plan.json").write_text(json.dumps({"pw": pw, "busy": busy, "days": json.loads(raw["daily"])["days"]}))


def lock():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add(OUT, "out")
    k, iv = AESGCM.generate_key(256), secrets.token_bytes(12)
    pub = serialization.load_pem_public_key((Path(__file__).parent / "pub.pem").read_bytes())
    ek = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    s = base64.b64encode(ek + iv + AESGCM(k).encrypt(iv, buf.getvalue(), None)).decode()
    for i in range(0, len(s), 30000):
        t = s[i:i + 30000]
        print("ENC:" + "-".join(t[j:j + 3] for j in range(0, len(t), 3)))   # 암호문이 Secret 값과 우연히 겹쳐 *** 로 가려지지 않게


OUT.mkdir(exist_ok=True)
{"build": build, "lock": lock}[sys.argv[1]]()
