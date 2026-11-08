"""Pair an Android phone running Dure Relay with this laptop.

  python -m dure pair sell        # the farmers' phone
  python -m dure pair buy         # the buyers' and drivers' phone

Steps: find exactly one unpaired phone on USB, create a new random 48-character secret, give it
to the app through its private files folder, forward a local port, and check that the app
answers with the same secret. Only then is it saved to settings.json.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import Settings
from .security import new_token
from .sms.gateway import RelayGateway

PKG = "org.dure.relay"
SERIAL_RE = re.compile(r"^[A-Za-z0-9.:_-]{4,64}$")


def adb_path() -> str:
    return shutil.which("adb") or "adb"


def run(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    # list arguments only: nothing is ever passed through a shell
    try:
        return subprocess.run([adb_path(), *args], capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        raise SystemExit("adb was not found. Use the Dure.exe build, which includes it.")
    except subprocess.TimeoutExpired:
        raise SystemExit("The phone did not answer. Unplug it, plug it in again and allow USB debugging.")


def devices() -> list[str]:
    out = run(["devices"]).stdout.splitlines()[1:]
    return [l.split()[0] for l in out if l.strip().endswith("device") and SERIAL_RE.match(l.split()[0])]


def pair(channel: str, data_dir: Path, serial: str | None = None) -> str:
    if channel not in ("sell", "buy"):
        raise SystemExit("channel must be 'sell' or 'buy'")
    cfg = data_dir / "settings.json"
    s = Settings.load(cfg)
    phones = dict(s.phones or {})
    known = {p["serial"] for ch, p in phones.items() if ch != channel}
    found = [d for d in devices() if d not in known]
    if serial:
        if not SERIAL_RE.match(serial) or serial not in found:
            raise SystemExit(f"phone {serial} not connected (or already paired as the other number)")
    elif len(found) != 1:
        raise SystemExit(f"connect exactly one new phone by USB with USB debugging allowed (found {len(found)})")
    serial = serial or found[0]
    if PKG not in run(["-s", serial, "shell", "pm", "list", "packages", PKG]).stdout:
        raise SystemExit("Dure Relay is not installed on this phone")
    token = new_token(36)                               # 48 URL-safe characters
    port = 18765 if channel == "sell" else 18766
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "pair.txt"
        f.write_text(token)
        r = run(["-s", serial, "push", str(f), f"/sdcard/Android/data/{PKG}/files/pair.txt"])
        if r.returncode != 0:
            raise SystemExit("could not hand the secret to the app; open Dure Relay once on the phone and retry")
    run(["-s", serial, "shell", "am", "start", "-n", f"{PKG}/.MainActivity"])   # app reads and deletes the file
    gw = RelayGateway({channel: {"serial": serial, "port": port, "token": token}})
    gw.connect()
    if not gw.connected[channel]:
        raise SystemExit("the app did not confirm the secret; check that it is running and try again")
    phones[channel] = {"serial": serial, "port": port, "token": token}
    s.phones = phones
    s.save(cfg)
    return serial


def main(argv: list[str], data_dir: Path) -> None:
    if not argv:
        raise SystemExit(__doc__)
    serial = pair(argv[0], data_dir, argv[1] if len(argv) > 1 else None)
    print(f"Paired {argv[0]} phone {serial}.")
