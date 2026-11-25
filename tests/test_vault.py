"""The live database is sealed on disk: nothing readable is left in the file, a snapshot or a copy."""
import sqlite3

import pytest

from dure import vault
from dure.db import DB


def add_farmer(db, name="Maria da Costa", phone="+67077123456"):
    db.x("INSERT INTO participants(role,name,phone,pickup_point,created_at) VALUES('farmer',?,?,?,'2026-11-25')", (name, phone, "Hatubuiliko"))
    db.x("INSERT INTO messages(direction,channel,phone,text,status,created_at) VALUES('in','sell',?,?,'handled','2026-11-25')", (phone, "sell 300kg A from Maria"))


def test_sealed_database_holds_nothing_readable(tmp_path):
    key = vault.get_key(tmp_path)
    f = tmp_path / "dure.db"
    db = DB(f, key=key)
    add_farmer(db)
    db.close()
    raw = f.read_bytes()
    assert raw.startswith(vault.MAGIC) and not raw.startswith(vault.SQLITE)
    for secret in (b"Maria", b"+67077123456", b"Hatubuiliko", b"sell 300kg"):
        assert secret not in raw
    assert not list(tmp_path.glob("dure.db-*")) and not list(tmp_path.glob("*.tmp"))
    again = DB(f, key=key)                                   # reopened with the key: everything is there
    assert again.val("SELECT name FROM participants") == "Maria da Costa"
    assert again.val("SELECT text FROM messages") == "sell 300kg A from Maria"
    again.close()


def test_wrong_key_or_edited_file_is_refused(tmp_path):
    f = tmp_path / "dure.db"
    db = DB(f, key=b"k" * 32)
    add_farmer(db)
    db.close()
    with pytest.raises(vault.VaultError):
        DB(f, key=b"x" * 32)
    raw = bytearray(f.read_bytes())
    raw[-5] ^= 1
    f.write_bytes(bytes(raw))
    with pytest.raises(vault.VaultError):
        DB(f, key=b"k" * 32)


def test_changes_reach_the_disk_without_closing(tmp_path):
    f = tmp_path / "dure.db"
    key = b"k" * 32
    db = DB(f, key=key)
    add_farmer(db)
    db.flush()
    other = vault.load(f, key)                               # what a crash right now would leave behind
    assert other.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 1
    db.close()


def test_an_older_plain_database_is_sealed_and_the_readable_copy_wiped(tmp_path):
    f = tmp_path / "dure.db"
    plain = DB(f)                                            # an install from before sealing
    add_farmer(plain)
    plain.conn.close()
    assert f.read_bytes().startswith(vault.SQLITE) and b"Maria" in f.read_bytes()
    key = vault.get_key(tmp_path)
    db = DB(f, key=key)
    assert db.val("SELECT name FROM participants") == "Maria da Costa"
    raw = f.read_bytes()
    assert raw.startswith(vault.MAGIC) and b"Maria" not in raw
    assert not list(tmp_path.glob("dure.db-*"))
    db.close()


def test_snapshots_are_sealed_and_the_passphrase_backup_gets_a_plain_copy(tmp_path):
    key = vault.get_key(tmp_path)
    db = DB(tmp_path / "dure.db", key=key)
    add_farmer(db)
    db.backup(tmp_path / "snap.db")
    assert b"Maria" not in (tmp_path / "snap.db").read_bytes()
    assert vault.load(tmp_path / "snap.db", key).execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 1
    db.backup(tmp_path / "plain.db", plain=True)             # the operator's passphrase backup encrypts this itself
    assert sqlite3.connect(tmp_path / "plain.db").execute("SELECT name FROM participants").fetchone()[0] == "Maria da Costa"
    db.close()


def test_key_is_made_once_and_kept_private(tmp_path, monkeypatch):
    monkeypatch.delenv("DURE_DB_KEY", raising=False)
    assert vault.get_key(tmp_path, create=False) is None
    k = vault.get_key(tmp_path)
    assert len(k) == 32 and vault.get_key(tmp_path) == k
    DB(tmp_path / "dure.db", key=k).close()
    (tmp_path / vault.KEYFILE).unlink()
    with pytest.raises(vault.VaultError, match="key"):         # never a quiet new key over a sealed database
        vault.get_key(tmp_path)


def test_memory_and_keyless_databases_are_unchanged(tmp_path):
    db = DB()
    add_farmer(db)
    assert db.val("SELECT COUNT(*) FROM participants") == 1
    p = DB(tmp_path / "plain.db")
    add_farmer(p)
    assert (tmp_path / "plain.db").read_bytes().startswith(vault.SQLITE) or (tmp_path / "plain.db-wal").exists()
