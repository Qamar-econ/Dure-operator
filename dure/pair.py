"""Pair an Android phone running Dure Relay with this laptop.

  python -m dure pair sell        # the farmers' phone
  python -m dure pair buy         # the buyers' and drivers' phone

Steps: find exactly one unpaired phone on USB, create a new random 48-character secret, give it
to the app through its private files folder, forward a local port, and check that the app
answers with the same secret. Only then is it saved to settings.json.
"""
from __future__ import annotations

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


# The Windows app has no console: without this flag every adb call flashes an empty black window on screen
# (the USB link is re-opened every 15 s, so it blinked all the time while a phone was plugged in).
from .sms.gateway import NO_WINDOW  # noqa: E402  (one definition, shared)


def adb_path() -> str:
    return shutil.which("adb") or "adb"


def run(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    # list arguments only: nothing is ever passed through a shell
    try:
        return subprocess.run([adb_path(), *args], capture_output=True, text=True, timeout=timeout, check=False, **NO_WINDOW)
    except FileNotFoundError:
        raise SystemExit("adb was not found. Use the Dure.exe build, which includes it.")
    except subprocess.TimeoutExpired:
        raise SystemExit("The phone did not answer. Unplug it, plug it in again and allow USB debugging.")


def devices() -> list[str]:
    out = run(["devices"]).stdout.splitlines()[1:]
    return [l.split()[0] for l in out if l.strip().endswith("device") and SERIAL_RE.match(l.split()[0])]


def usb_problem() -> str | None:
    """Why no phone is usable, in words the operator can act on (None if a phone is ready)."""
    rows = [l.split() for l in run(["devices"]).stdout.splitlines()[1:] if l.strip()]
    states = [r[1] for r in rows if len(r) >= 2]
    if not rows:
        return ("No phone found on USB. Plug the phone in with a data cable, turn on Developer options and "
                "USB debugging, and set the USB mode to File transfer.")
    if "unauthorized" in states:
        return "The phone is asking for permission. Unlock it and tap Allow on 'Allow USB debugging?', then retry."
    if "offline" in states:
        return "The phone is connected but not answering. Unplug it, plug it in again and retry."
    return None


def install_problem(out: str) -> str:
    """Turn adb's install error into a sentence."""
    if "INSTALL_FAILED_OLDER_SDK" in out:
        return "This phone's Android version is too old for Dure Test Phone (it needs Android 8 or newer)."
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in out or "INSTALL_FAILED_VERSION_DOWNGRADE" in out:
        return ("An older Dure Test Phone with a different signature is on the phone. Uninstall it on the phone "
                "(Settings > Apps > Dure Test Phone > Uninstall) and retry.")
    if "INSTALL_FAILED_USER_RESTRICTED" in out or "INSTALL_CANCELED_BY_USER" in out:
        return "The phone refused the install. On the phone, allow 'Install via USB' (Developer options) and retry."
    if "INSTALL_FAILED_INSUFFICIENT_STORAGE" in out:
        return "The phone is out of storage. Free some space and retry."
    return "Could not install Dure Test Phone. On the phone, allow installing over USB and retry."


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


# ---------------------------------------------------------------- Dure Test Phone (simulation only)
TEST_PKG = "org.dure.testphone"


def reverse(serial: str, port: int) -> bool:
    """Lets the test phone reach this laptop's Dure at 127.0.0.1:<port> over the USB cable (no network)."""
    if not SERIAL_RE.match(serial) or not (1024 <= port <= 65535):
        return False
    try:
        return run(["-s", serial, "reverse", f"tcp:{port}", f"tcp:{port}"], timeout=10).returncode == 0
    except SystemExit:
        return False


def pair_testphone(data_dir: Path, port: int, settings=None) -> dict:
    """Find the one phone on USB with Dure Test Phone installed, give it a new secret and the port, and save
    {"serial", "token"} in the simulation's settings. Raises SystemExit with a message for the operator."""
    devs = devices()
    if not devs:
        raise SystemExit(usb_problem() or "No phone found on USB.")
    found = [d for d in devs if TEST_PKG in run(["-s", d, "shell", "pm", "list", "packages", TEST_PKG]).stdout]
    apk = Path(sys.executable).parent / "phone-apps" / "DureTestPhone.apk"
    if not found and len(devs) == 1 and apk.is_file():
        # one phone plugged in without the app: install the copy that ships with Dure, then open it once
        r = run(["-s", devs[0], "install", "-r", str(apk)], timeout=120)
        if r.returncode != 0:
            raise SystemExit(install_problem((r.stdout or "") + (r.stderr or "")))
        run(["-s", devs[0], "shell", "am", "start", "-n", f"{TEST_PKG}/.MainActivity"])
        import time
        time.sleep(2)
        found = devs
    if len(found) != 1:
        raise SystemExit("Connect one phone with Dure Test Phone installed and USB debugging allowed "
                         f"(found {len(found)})." if found or len(devs) != 1 else
                         "Dure Test Phone could not be found on the phone. Restart Dure and retry.")
    serial = found[0]
    if not reverse(serial, port):
        raise SystemExit("Could not open the USB link to the phone. Unplug it, plug it in again and retry.")
    token = new_token(36)
    import json as _json
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "pair.txt"
        f.write_text(_json.dumps({"token": token, "port": port}))
        run(["-s", serial, "shell", "mkdir", "-p", f"/sdcard/Android/data/{TEST_PKG}/files"])
        r = run(["-s", serial, "push", str(f), f"/sdcard/Android/data/{TEST_PKG}/files/pair.txt"])
        if r.returncode != 0:
            raise SystemExit("Could not hand the secret to the app. Open Dure Test Phone once on the phone and retry.")
    run(["-s", serial, "shell", "am", "start", "-n", f"{TEST_PKG}/.MainActivity"])   # the app reads and deletes it
    cfg = data_dir / "settings.json"
    s = Settings.load(cfg)
    s.testphone = {"serial": serial, "token": token}
    s.save(cfg)
    if settings is not None:
        settings.testphone = dict(s.testphone)
    return {"serial": serial}
