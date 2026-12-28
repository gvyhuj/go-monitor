"""GitHub 밖 백업 사본: 나눠 올리고, 사이트 비밀번호로 열리고, 최근 것만 남김."""
from __future__ import annotations

import pytest

import offsite_backup as ob
from core import sitebuild


@pytest.fixture
def kv(monkeypatch):
    store, made = {}, []

    def call(method, path, token, body=None, raw=None, **k):
        if path.endswith("per_page=100"):
            return made
        if method == "POST":
            made.append({"id": "ns", "title": body["title"]})
            return made[0]
        name = path.rsplit("/", 1)[1]
        if name == "keys":
            return [{"name": n} for n in store]
        if method == "PUT":
            assert len(raw) <= 25 * 1024 * 1024
            store[name] = raw
        elif method == "DELETE":
            del store[name]
    monkeypatch.setattr(ob, "_call", call)
    monkeypatch.setattr(ob, "_get_raw", lambda path, token: store[path.rsplit("/", 1)[1]])
    monkeypatch.setattr(ob, "PART", 100)
    return store


def test_copy_opens_with_site_password_and_old_ones_are_removed(kv, tmp_path):
    db = tmp_path / "x.db"
    db.write_bytes(b"records" * 200)
    sitebuild.backup_db(db, tmp_path / "bk", "data-key")
    raw = ob.relock((tmp_path / "bk" / "monitor.db.enc").read_bytes(), "data-key", "site-pw")
    for stamp in ("20261214", "20261221", "20261228"):
        ob.push(raw, b"zip", "t", "a", stamp)
    assert {n.split("-")[0] for n in kv} == {"20261221", "20261228"}
    assert sum("20261228-db" in n for n in kv) > 1
    assert ob.pull(tmp_path / "got", "t", "a") == "20261228"
    assert sitebuild.restore_db(tmp_path / "got", tmp_path / "back.db", "site-pw")
    assert (tmp_path / "back.db").read_bytes() == b"records" * 200
    assert (tmp_path / "got" / "code.zip").read_bytes() == b"zip"


def test_broken_upload_keeps_previous_copy(kv, tmp_path, monkeypatch):
    ob.push(b"old" * 100, b"zip", "t", "a", "20261221")
    monkeypatch.setattr(ob, "_get_raw", lambda path, token: b"broken")
    with pytest.raises(RuntimeError):
        ob.push(b"new" * 100, b"zip", "t", "a", "20261228")
    assert "20261221-ok" in kv and "20261228-ok" not in kv
