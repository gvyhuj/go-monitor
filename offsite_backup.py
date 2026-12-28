"""GitHub 밖 백업 사본: 복원 시험을 통과한 최신 백업을 매주 Cloudflare KV에도 둠 (GitHub 계정·저장소를 잃을 때 대비).

- GitHub Secrets의 DATA_KEY는 다시 볼 수 없으므로 사본은 사이트 비밀번호로 다시 잠금 → 사이트 비밀번호만 알면 열림
- 프로그램 코드(zip)도 함께 둠. 최근 KEEP개만 남김 (무료 한도 1GB)

python offsite_backup.py push <백업 파일> <되받을 폴더>   (GO_SITE_PASSWORD, GO_DATA_KEY, CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID)
python offsite_backup.py pull <받을 폴더>   (CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID)
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.cloud import _call, _get_raw
from core.sitebuild import decrypt, derive_key, encrypt

KV_TITLE = "go-backup"           # 중계(go-relay) 저장소와 따로 둠: 어떤 Worker에도 연결하지 않음
PART = 24 * 1024 * 1024          # KV 값 하나는 25MiB까지
KEEP = 1                         # 새 사본을 끝까지 확인한 뒤에 옛것을 지움


def _base(token: str, aid: str) -> str:
    root = f"/accounts/{aid}/storage/kv/namespaces"
    for ns in _call("GET", f"{root}?per_page=100", token) or []:
        if ns.get("title") == KV_TITLE:
            return f"{root}/{ns['id']}"
    return f"{root}/{_call('POST', root, token, body={'title': KV_TITLE})['id']}"


def _keys(base: str, token: str) -> list[str]:
    return sorted(k["name"] for k in _call("GET", f"{base}/keys", token) or [])


def relock(raw: bytes, old_pw: str, new_pw: str) -> bytes:
    salt = secrets.token_bytes(16)
    return salt + encrypt(derive_key(new_pw, salt), decrypt(derive_key(old_pw, raw[:16]), raw[16:]))


def push(raw: bytes, code: bytes, token: str, aid: str, stamp: str):
    base = _base(token, aid)
    parts = {f"{stamp}-db{i:02d}": raw[p:p + PART] for i, p in enumerate(range(0, len(raw), PART))}
    parts[f"{stamp}-code.zip"] = code
    for name, data in parts.items():
        _call("PUT", f"{base}/values/{name}", token, raw=data, timeout=300)
        if _get_raw(f"{base}/values/{name}", token) != data:
            raise RuntimeError(f"올린 사본이 원본과 다릅니다: {name}")
    _call("PUT", f"{base}/values/{stamp}-ok", token, raw=json.dumps(sorted(parts)).encode())     # 끝까지 올라간 사본만 씀
    names = set(_keys(base, token)) | set(parts) | {f"{stamp}-ok"}      # 목록에는 방금 올린 것이 늦게 나올 수 있음
    keep = sorted(n[:-3] for n in names if n.endswith("-ok"))[-KEEP:]
    for n in names:
        if n.split("-")[0] not in keep:
            _call("DELETE", f"{base}/values/{n}", token)


def pull(out: Path, token: str, aid: str, stamp: str = "") -> str:
    base = _base(token, aid)
    stamp = stamp or max(n[:-3] for n in _keys(base, token) if n.endswith("-ok"))
    names = json.loads(_get_raw(f"{base}/values/{stamp}-ok", token))
    out.mkdir(parents=True, exist_ok=True)
    (out / "monitor.db.enc").write_bytes(b"".join(_get_raw(f"{base}/values/{n}", token) for n in names if "-db" in n))
    (out / "code.zip").write_bytes(_get_raw(f"{base}/values/{stamp}-code.zip", token))
    return stamp


def main(argv) -> int:
    token, aid = os.environ["CLOUDFLARE_API_TOKEN"].strip(), os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    if argv[1] == "pull":
        print(f"GitHub 밖 사본을 받음: {pull(Path(argv[2]), token, aid)} (UTC)")
        return 0
    site_pw = os.environ["GO_SITE_PASSWORD"]
    raw = relock(Path(argv[2]).read_bytes(), os.environ.get("GO_DATA_KEY") or site_pw, site_pw)
    code = subprocess.run(["git", "archive", "--format=zip", "HEAD"], check=True, capture_output=True).stdout
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    push(raw, code, token, aid, stamp)
    pull(Path(argv[3]), token, aid, stamp)
    print(f"GitHub 밖 사본: {len(raw) / 1e6:.1f}MB 올리고 다시 받음 ({stamp} UTC)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
