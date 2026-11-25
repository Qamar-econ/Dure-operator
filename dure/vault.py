"""Keeps the live market's database sealed on disk.

Farmers' names, phone numbers, villages and every SMS live in one SQLite file. Dure keeps that file
encrypted (AES-256-GCM): the program reads it into memory when it starts and writes it back sealed every
couple of seconds and when it closes, so nothing readable is left on the disk, in a copied folder, in
a snapshot or in a stolen laptop's backup. The dashboard and the CSV exports still show everything to a
signed-in operator, because the program itself holds the key.

The key is made on the first start and kept next to the database:
  Windows   protected by the Windows account (DPAPI): a copy of the folder on another computer or account
            cannot open it.
  other     a key file with owner-only permissions (development machines).
Set DURE_DB_KEY (base64, 32 bytes) to supply your own key.

This is protection for data at rest. It does not stop someone who is signed in to this Windows account
while Dure runs. There are no signatures or certificates here: only one key and one cipher.
"""
from __future__ import annotations

import base64
import os
import sqlite3
import sys
from pathlib import Path

MAGIC = b"DUREDB1\0"
SQLITE = b"SQLite format 3\0"
KEYFILE = "db.key"


class VaultError(Exception):
    pass


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inb, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out)):
        raise VaultError("Windows could not " + ("protect" if protect else "open") + " the database key")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def get_key(folder: str | Path, create: bool = True) -> bytes | None:
    """The 32-byte key for the database in `folder`. Made on the first start; None if there is none and
    create is False. Refuses to make a new key when a sealed database is already there (the old key was lost)."""
    env = os.environ.get("DURE_DB_KEY")
    if env:
        key = base64.b64decode(env)
        if len(key) != 32:
            raise VaultError("DURE_DB_KEY must be 32 bytes, base64")
        return key
    folder = Path(folder)
    f = folder / KEYFILE
    if f.exists():
        raw = f.read_bytes()
        if raw.startswith(b"DPAPI1:"):
            if sys.platform != "win32":
                raise VaultError("this database key belongs to a Windows account")
            return _dpapi(base64.b64decode(raw[7:]), False)
        return base64.b64decode(raw)
    if not create:
        return None
    if (folder / "dure.db").exists() and (folder / "dure.db").read_bytes()[:8] == MAGIC:
        raise VaultError(f"the database key ({f}) is missing, so the sealed database cannot be opened")
    folder.mkdir(parents=True, exist_ok=True)
    key = os.urandom(32)
    if sys.platform == "win32":
        f.write_bytes(b"DPAPI1:" + base64.b64encode(_dpapi(key, True)))
    else:
        f.write_bytes(base64.b64encode(key))
    from .security import restrict_file
    restrict_file(f)
    return key


def seal(data: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def unseal(raw: bytes, key: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not raw.startswith(MAGIC):
        raise VaultError("not a sealed Dure database")
    try:
        return AESGCM(key).decrypt(raw[8:20], raw[20:], MAGIC)
    except InvalidTag:
        raise VaultError("wrong database key, or the file was changed")


def is_sealed(path: str | Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(8) == MAGIC
    except OSError:
        return False


def load(path: str | Path, key: bytes | None) -> sqlite3.Connection:
    """An in-memory copy of a database file, sealed or plain (for reading accounts and counts)."""
    p = Path(path)
    conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    head = p.read_bytes()[:16] if p.stat().st_size else b""
    if head.startswith(MAGIC):
        if key is None:
            raise VaultError("the database is sealed and no key was given")
        conn.deserialize(unseal(p.read_bytes(), key))
    elif head.startswith(SQLITE):
        src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        src.backup(conn)
        src.close()
    conn.row_factory = sqlite3.Row
    return conn


def is_plain(path: str | Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == SQLITE
    except OSError:
        return False


def shred(path: str | Path, keep: bool = False) -> None:
    """Overwrite a file with zeros and delete it (keep=True: leave it, empty). Used on a plain database
    that has just been sealed."""
    p = Path(path)
    try:
        if p.exists():
            size = p.stat().st_size
            with open(p, "r+b") as f:
                for _ in range(0, size, 1 << 20):
                    f.write(b"\0" * min(1 << 20, size))
                f.flush()
                os.fsync(f.fileno())
            if not keep:
                p.unlink()
    except OSError:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
