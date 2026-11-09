"""The network gate. Dure runs offline; when the operator turns the network on, it may reach only:
  - the weather service (api.open-meteo.com: a forecast for the market's coordinates; no account, no personal data)
  - the mobile-money provider's API host, once one is configured.
Everything else is refused in two places:
  1. fetch_json() only builds HTTPS requests to an allowed host, follows no redirects, caps size and time.
  2. guard() wraps the socket layer for the whole program: a connection to any address that is not this
     computer (127.0.0.1) or an address an allowed host resolved to is refused. So no library, model
     loader or plugin can open another connection, even by mistake.
Every request is logged (time, host, path, result, bytes) and shown on the dashboard.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
import urllib.parse
import urllib.request

WEATHER_HOST = "api.open-meteo.com"
MAX_BYTES = 512 * 1024
_allowed_ips: set[str] = set()
_lock = threading.Lock()
_allowed_hosts: set[str] = set()
_log: list[dict] = []
_installed = False


def allowed_hosts(settings) -> set[str]:
    n = settings.network
    hosts = set()
    if n.enabled and n.weather:
        hosts.add(WEATHER_HOST)
    if n.enabled and n.payments_host:
        hosts.add(n.payments_host.strip().lower())
    return hosts


def configure(settings) -> None:
    global _allowed_hosts
    with _lock:
        _allowed_hosts = allowed_hosts(settings)
        _allowed_ips.clear()


def _is_local(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in ("localhost",)


def guard() -> None:
    """Refuse outgoing connections except to this computer and to resolved allowed hosts (whole process)."""
    global _installed
    if _installed:
        return
    _installed = True
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            host = str(address[0])
            if not _is_local(host) and host not in _allowed_ips:
                _record("blocked", host, "", 0, "connection refused by the Dure network gate")
                raise PermissionError(f"Dure network gate: connection to {host} is not allowed")

    def connect(sock, address):
        check(sock, address)
        return real_connect(sock, address)

    def connect_ex(sock, address):
        check(sock, address)
        return real_connect_ex(sock, address)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _record(result: str, host: str, path: str, size: int, note: str = "") -> None:
    with _lock:
        _log.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "host": host, "path": path[:80], "result": result,
                     "bytes": size, "note": note[:120]})
        del _log[:-200]


def log() -> list[dict]:
    with _lock:
        return list(reversed(_log))


def fetch_json(url: str, timeout: float = 10.0) -> dict:
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or host not in _allowed_hosts:
        _record("refused", host, u.path, 0, "not an allowed HTTPS service")
        raise PermissionError(f"{host or url} is not an allowed service")
    try:
        ips = {ai[4][0] for ai in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except OSError as e:
        _record("error", host, u.path, 0, f"name lookup failed: {e}")
        raise
    with _lock:
        _allowed_ips.update(ips)
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": "Dure-market/1", "Accept": "application/json"})
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise ValueError("response too large")
            _record("ok", host, u.path, len(body))
            return json.loads(body)
    except Exception as e:
        _record("error", host, u.path, 0, str(e))
        raise
