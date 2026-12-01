"""Security primitives used across Dure. Standard library and `cryptography` only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import stat
from pathlib import Path

PBKDF2_ITERATIONS = 600_000
PIN_RE = re.compile(r"#\s?(\d{4,8})\b")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]")
E164_RE = re.compile(r"^\+?[0-9]{6,15}$")


# ------------------------------------------------------------------ secrets and hashing
def hash_secret(secret: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    """Salted PBKDF2 hash; the iteration count is stored with it, so verify_secret works for any count.
    Only the simulation passes a smaller count (its players are made-up and a practice market has no secrets)."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, iterations)
    return "pbkdf2${}${}${}".format(iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_secret(secret: str, stored: str | None) -> bool:
    if not stored or not secret:
        # still spend similar time so a missing account is not distinguishable by timing
        hashlib.pbkdf2_hmac("sha256", b"x", b"0" * 16, PBKDF2_ITERATIONS)
        return False
    try:
        _, it, salt, dk = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", secret.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except Exception:
        return False


def new_pin(digits: int = 6) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(digits))


def new_code(digits: int = 4) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(digits))


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ SMS text
def sanitize_sms(text: str, max_chars: int = 480) -> str:
    """Remove control and bidi-override characters; cap the length."""
    text = CONTROL_RE.sub(" ", text or "")
    return text[:max_chars].strip()


def split_pin(text: str) -> tuple[str, str | None]:
    """Return (text without PIN, PIN or None). PINs are written as '#123456'."""
    m = PIN_RE.search(text)
    if not m:
        return text, None
    return (text[:m.start()] + text[m.end():]).strip(), m.group(1)


def redact(text: str) -> str:
    return PIN_RE.sub("#******", text)


def valid_phone(phone: str) -> bool:
    return bool(E164_RE.match(phone or ""))


# ------------------------------------------------------------------ files
def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def restrict_file(path: str | Path) -> None:
    """Owner-only permissions where the OS supports them (Windows relies on the profile folder ACL)."""
    try:
        if os.name != "nt":
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def csv_safe(v) -> str:
    """Neutralise spreadsheet formulas in exported cells (CSV/Excel injection)."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# ------------------------------------------------------------------ encrypted backups
MAGIC = b"DUREBK1"


def encrypt_file(src: str | Path, dst: str | Path, passphrase: str) -> None:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if len(passphrase) < 12:
        raise ValueError("backup passphrase must be at least 12 characters")
    salt, nonce = os.urandom(16), os.urandom(12)
    key = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())
    data = Path(src).read_bytes()
    Path(dst).write_bytes(MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, data, MAGIC))
    restrict_file(dst)


def decrypt_file(src: str | Path, dst: str | Path, passphrase: str) -> None:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    raw = Path(src).read_bytes()
    if not raw.startswith(MAGIC):
        raise ValueError("not a Dure backup")
    salt, nonce, ct = raw[7:23], raw[23:35], raw[35:]
    key = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())
    Path(dst).write_bytes(AESGCM(key).decrypt(nonce, ct, MAGIC))
    restrict_file(dst)
