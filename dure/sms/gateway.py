"""Gateways move SMS between Dure and the phones.

SimGateway   - virtual phones for testing and demos.
RelayGateway - real Android phones on USB. Each phone runs the Dure Relay app, which serves
               a small HTTP API on the phone; `adb forward` makes it reachable on the laptop
               without Wi-Fi or internet.

Relay app API (served on the phone at 127.0.0.1:8765 only, never on Wi-Fi; every request
must carry the header X-Dure-Token with the secret set during pairing):
  GET  /health                     -> {"ok": true, "sim": "...", "battery": 87}
  GET  /inbox?after=<id>           -> [{"id": 12, "from": "+260...", "text": "...", "ts": "..."}]
  POST /send {"to": "...", "text": "..."} -> {"id": 5, "status": "sent"|"failed"}
  POST /call {"to": "..."}         -> {"status": "dialing"|"tap_phone"|"failed"}
                                      (the phone places the call itself; "tap_phone" = it needs the user to tap a
                                      notification, because the call permission is not granted yet)
"""
from __future__ import annotations

import hmac
import json
import shutil
import os
import subprocess
import urllib.request
from dataclasses import dataclass, field

# no console window flash for each adb call in the Windows app (see pair.NO_WINDOW)
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if os.name == "nt" else {}


@dataclass
class Inbound:
    channel: str
    phone: str
    text: str
    rid: int | None = None          # the phone's message id (relay gateway only)
    photo: bytes | None = None      # a photo sent by MMS (relay gateway only)


class Gateway:
    def send(self, channel: str, phone: str, text: str) -> bool:
        raise NotImplementedError

    def receive(self) -> list[Inbound]:
        raise NotImplementedError

    def call(self, channel: str, phone: str) -> str:
        """Ring `phone` from the channel's phone. "dialing", "tap_phone", "simulated" or "unavailable"."""
        return "unavailable"

    def status(self) -> dict:
        return {}


@dataclass
class SimGateway(Gateway):
    """Virtual phones. Outbound texts land in `inbox_of[phone]`; tests inject inbound texts."""
    inbox_of: dict = field(default_factory=dict)
    _incoming: list = field(default_factory=list)
    fail_next: int = 0
    calls: list = field(default_factory=list)

    def send(self, channel, phone, text):
        if self.fail_next > 0:
            self.fail_next -= 1
            return False
        self.inbox_of.setdefault(phone, []).append(text)
        return True

    def receive(self):
        out, self._incoming = self._incoming, []
        return out

    def call(self, channel, phone):
        self.calls.append((channel, phone))
        return "simulated"

    def inject(self, channel, phone, text):
        self._incoming.append(Inbound(channel, phone, text))

    def status(self):
        return {"sell": {"connected": True, "kind": "simulator"},
                "buy": {"connected": True, "kind": "simulator"}}


class RelayGateway(Gateway):
    """Talks to the Dure Relay app on each Android phone over USB (adb port forwarding)."""

    MAX_BODY = 256 * 1024

    def __init__(self, phones: dict[str, dict], adb_path: str | None = None, timeout: float = 5.0):
        # phones = {"sell": {"serial": "R58M...", "port": 18765, "token": "..."}, "buy": {...}}
        for ch, p in phones.items():
            if not (isinstance(p.get("port"), int) and 1024 < p["port"] < 65536):
                raise ValueError(f"{ch}: invalid local port")
            if not p.get("token") or len(p["token"]) < 32:
                raise ValueError(f"{ch}: relay token missing or too short")
            if not str(p.get("serial", "")).replace("-", "").replace(":", "").replace(".", "").isalnum():
                raise ValueError(f"{ch}: invalid device serial")
        self.phones = phones
        self.adb = adb_path or shutil.which("adb") or "adb"
        self.timeout = timeout
        self.last_id = {ch: 0 for ch in phones}
        self.connected = {ch: False for ch in phones}

    def _forward(self, ch: str) -> None:
        p = self.phones[ch]
        subprocess.run([self.adb, "-s", p["serial"], "forward", f"tcp:{p['port']}", "tcp:8765"],
                       capture_output=True, timeout=10, check=False, **NO_WINDOW)

    def _call(self, ch: str, path: str, body: dict | None = None, limit: int | None = None):
        p = self.phones[ch]
        url = f"http://127.0.0.1:{p['port']}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                              "X-Dure-Token": p["token"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never via a proxy
        with opener.open(req, timeout=self.timeout) as r:
            cap = limit or self.MAX_BODY
            raw = r.read(cap + 1)
            if len(raw) > cap:
                raise ValueError("relay response too large")
            # the relay echoes the token back so a different program on the port is not trusted
            if not hmac.compare_digest(r.headers.get("X-Dure-Token", ""), p["token"]):
                raise PermissionError("relay did not authenticate")
            return json.loads(raw.decode())

    def connect(self) -> None:
        for ch in self.phones:
            try:
                self._forward(ch)
                self.connected[ch] = bool(self._call(ch, "/health").get("ok"))
            except Exception:
                self.connected[ch] = False

    def send(self, channel, phone, text):
        try:
            r = self._call(channel, "/send", {"to": phone, "text": text})
            return r.get("status") == "sent"
        except Exception:
            self.connected[channel] = False
            return False

    def call(self, channel, phone):
        """The relay phone places the call (the operator talks on the phone). Nothing is dialled by the laptop."""
        if channel not in self.phones:
            return "unavailable"
        try:
            r = self._call(channel, "/call", {"to": phone})
        except Exception:
            self.connected[channel] = False
            return "unavailable"
        st = r.get("status")
        return st if st in ("dialing", "tap_phone") else "unavailable"

    def receive(self):
        out = []
        for ch in self.phones:
            if not self.connected[ch]:
                self.connect()
                if not self.connected[ch]:
                    continue
            try:
                rows = self._call(ch, f"/inbox?after={self.last_id[ch]}")
            except Exception:
                self.connected[ch] = False
                continue
            if not isinstance(rows, list):
                continue
            for m in rows[:500]:
                try:
                    mid, frm, txt = int(m["id"]), str(m["from"]), str(m["text"])
                except (KeyError, TypeError, ValueError):
                    continue
                if mid <= self.last_id[ch]:
                    continue
                photo = None
                if m.get("kind") == "photo":
                    try:
                        import base64
                        r = self._call(ch, f"/photo?id={mid}", limit=12 * 1024 * 1024)
                        photo = base64.b64decode(r["data"], validate=True)
                    except Exception:
                        break          # try this message again on the next poll; never skip a farmer's photo
                self.last_id[ch] = max(self.last_id[ch], mid)
                out.append(Inbound(ch, frm[:20], txt[:2000], mid, photo))
        return out

    def status(self):
        return {ch: {"connected": self.connected[ch], "kind": "android", "serial": p["serial"]}
                for ch, p in self.phones.items()}
