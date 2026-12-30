"""One Dure, two markets side by side: the live market and the simulation.

Both run in this one program. The live market never stops (its phones keep being read while the operator looks at
the simulation). The simulation is prepared in the background when Dure starts: five past weeks are played out so the
dashboard, the price engine and Dure Mind have a history, and the operator sees a progress screen if they arrive before
it is ready. Switching between the two is instant: the operator's sign-in is carried across.

Each market has its own database and its own web app; the hub sends every request to the one on screen.
Accounts are shared: the live database holds them and the simulation gets a copy whenever it changes.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta

from .clock import parse
from .security import token_hash

SIM_WEEKS = 5
SIM_FARMERS = 100
SIM_BUYERS = 10          # the simulator's default for this many farmers (sim.py)
SIM_DRIVERS = 6


class Hub:
    def __init__(self, port: int, live_app, live_rt, make_sim, make_sim_app, start_mode: str = "live",
                 mode_file=None):
        self.port = port
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}
        # Testing in GitHub Codespaces: the proxy rewrites Origin to its own local https address.
        if os.environ.get("CODESPACE_NAME"):
            self.origins |= {f"https://localhost:{port}", f"https://127.0.0.1:{port}"}
        self.apps = {"live": live_app, "sim": None}
        self.rts = {"live": live_rt, "sim": None}
        self.sim = None
        self._make_sim, self._make_sim_app = make_sim, make_sim_app
        # the market on screen; at start the simulation is not ready yet, so the operator signs in on the live one and
        # is taken to the simulation (through the preparation screen) if that is where they were last time
        self.want = start_mode if start_mode in ("live", "sim") else "live"
        self.mode = "live"
        self.mode_file = mode_file
        self.progress = {"state": "idle", "pct": 0.0, "weeks": SIM_WEEKS, "sim_now": None, "error": None,
                         "farmers": SIM_FARMERS, "buyers": SIM_BUYERS, "drivers": SIM_DRIVERS}
        live_app.state.hub = self

    # ------------------------------------------------------------------ the simulation, prepared in the background
    def warm(self) -> None:
        if self.progress["state"] in ("warming", "ready"):
            return
        self.progress.update(state="warming", pct=0.0, started=time.time(), error=None)

        def report(frac: float, sim_now: datetime) -> None:
            el = time.time() - self.progress["started"]
            self.progress.update(pct=round(min(0.999, frac) * 100, 1), sim_now=sim_now.isoformat(timespec="minutes"),
                                 week=min(SIM_WEEKS, int(frac * SIM_WEEKS) + 1))

        def run():
            try:
                sim = self._make_sim(report)
                if getattr(sim.rt.market, "small_ai", None) is None:
                    # a model pack installed while the simulation was being prepared (it takes minutes) is picked up here
                    from .app import load_small_ai, load_verifier
                    sim.rt.market.small_ai = load_small_ai(sim.rt.settings)
                    sim.rt.market.verifier = load_verifier(sim.rt.settings)
                app = self._make_sim_app(sim)
                app.state.hub = self
                self.sim, self.rts["sim"], self.apps["sim"] = sim, sim.rt, app
                self.sync_users()
                self._restore_session(sim.rt)
                self.progress.update(state="ready", pct=100.0,
                                     took_s=round(time.time() - self.progress["started"]))
            except Exception as e:                                       # shown on the progress screen
                import traceback
                self.progress.update(state="error", error=f"{type(e).__name__}: {e}")
                self.rts["live"].market.alert(f"The simulation could not be prepared: {e!r}", "critical")
                traceback.print_exc()
        threading.Thread(target=run, daemon=True, name="sim-warmup").start()

    def reset_sim(self, token: str | None, csrf: str | None) -> dict:
        """Throw the simulation away and prepare a new one from the real date and time. The operator who asked stays
        signed in: the session moves to the new simulation once it is ready."""
        import hmac
        if self.progress["state"] == "warming":
            return {"error": "The simulation is already being prepared."}
        rt = self.rts.get("sim")
        if rt is None or not token:
            return {"error": "Sign in to the simulation first."}
        s = rt.db.one("SELECT s.csrf, s.expires_at, u.username FROM sessions s JOIN users u ON u.id=s.user_id "
                      "WHERE s.token_hash=?", (token_hash(token),))
        if not s or not csrf or not hmac.compare_digest(csrf, s["csrf"]):
            return {"error": "bad CSRF token"}
        self._keep = (token_hash(token), s["csrf"], s["expires_at"], s["username"])
        self.apps["sim"], self.rts["sim"], self.sim = None, None, None      # requests now meet the preparation screen
        try:
            rt.db.close()
        except Exception:
            pass
        self.progress.update(state="idle", pct=0.0, sim_now=None, error=None)
        self.warm()
        return {"mode": self.mode, "preparing": self.progress}

    def _restore_session(self, rt) -> None:
        keep, self._keep = getattr(self, "_keep", None), None
        if not keep:
            return
        th, csrf, expires, username = keep
        u = rt.db.one("SELECT id FROM users WHERE username=?", (username,))
        if u:
            rt.db.x("DELETE FROM sessions WHERE token_hash=?", (th,))
            rt.db.x("INSERT INTO sessions(token_hash,user_id,csrf,expires_at) VALUES(?,?,?,?)", (th, u["id"], csrf, expires))

    # ------------------------------------------------------------------ accounts and sign-in across the two
    def sync_users(self, src: str = "live") -> None:
        """Copy accounts from one market to the other (new users, changed passwords, roles)."""
        a, b = self.rts.get(src), self.rts.get("sim" if src == "live" else "live")
        if not a or not b:
            return
        for u in a.db.q("SELECT username, pw_hash, role, created_at FROM users"):
            if b.db.one("SELECT id FROM users WHERE username=?", (u["username"],)):
                b.db.x("UPDATE users SET pw_hash=?, role=? WHERE username=?", (u["pw_hash"], u["role"], u["username"]))
            else:
                b.db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
                       (u["username"], u["pw_hash"], u["role"], u["created_at"]))

    def carry_session(self, token: str, to: str) -> bool:
        src = self.rts[self.mode]
        dst = self.rts[to]
        th = token_hash(token)
        s = src.db.one("SELECT s.*, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=?", (th,))
        if not s or parse(s["expires_at"]) < datetime.now():
            return False
        self.sync_users("live" if self.mode == "live" else "sim")
        u = dst.db.one("SELECT id FROM users WHERE username=?", (s["username"],))
        if not u:
            return False
        dst.db.x("DELETE FROM sessions WHERE token_hash=?", (th,))
        dst.db.x("INSERT INTO sessions(token_hash,user_id,csrf,expires_at) VALUES(?,?,?,?)",
                 (th, u["id"], s["csrf"], s["expires_at"]))
        return True

    def switch(self, to: str, token: str | None, csrf: str | None, after_signin: bool = False) -> dict:
        """Choose the market on screen. The live market and the simulation are separate sessions: moving between them
        signs the operator out and goes back to the sign-in screen, so practice actions never reach the live market by
        mistake. The one exception is the hop straight after signing in (the sign-in screen said where to go)."""
        if to not in ("live", "sim"):
            return {"error": "unknown mode"}
        if to == self.mode:
            self.want = to
            return {"mode": self.mode}
        if to == "sim" and self.progress["state"] != "ready":
            self.want = "sim"
            self.warm()
            return {"mode": self.mode, "preparing": self.progress}
        signed_out = False
        if token:
            src = self.rts[self.mode]
            s = src.db.one("SELECT csrf, reauth_until FROM sessions WHERE token_hash=?", (token_hash(token),))
            import hmac
            if s and (not csrf or not hmac.compare_digest(csrf, s["csrf"])):
                return {"error": "bad CSRF token"}
            if s:
                just_signed_in = after_signin and s.get("reauth_until") and parse(s["reauth_until"]) > datetime.now()
                if just_signed_in:
                    self.carry_session(token, to)
                else:
                    src.db.x("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))
                    signed_out = True
        self.mode = self.want = to
        if self.mode_file:
            try:
                self.mode_file.write_text(to)
            except OSError:
                pass
        return {"mode": self.mode, "signed_out": signed_out}

    def status(self) -> dict:
        return {"mode": self.mode, "want": self.want, "sim": dict(self.progress, started=None)}

    # ------------------------------------------------------------------ ASGI: send each request to the market on screen
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.apps["live"](scope, receive, send)
        if scope["type"] != "http":
            return
        path = scope.get("path", "")
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        if path in ("/api/hub", "/api/mode"):
            if headers.get("host", "") not in self.hosts:
                return await self._json(send, {"detail": "forbidden host"}, 403)
            if scope["method"] == "GET" and path == "/api/hub":
                return await self._json(send, self.status())
            if scope["method"] == "POST" and path == "/api/mode":
                if headers.get("origin") is not None and headers["origin"] not in self.origins:
                    return await self._json(send, {"detail": "forbidden origin"}, 403)
                body = b""
                while True:
                    msg = await receive()
                    body += msg.get("body", b"")
                    if len(body) > 4096:
                        return await self._json(send, {"detail": "request too large"}, 413)
                    if not msg.get("more_body"):
                        break
                try:
                    req = json.loads(body or b"{}")
                    want, after = req.get("mode"), bool(req.get("after_signin"))
                    reset = bool(req.get("reset_sim"))
                except (ValueError, AttributeError):
                    want, after, reset = None, False, False
                want = {"demo": "sim", "simulation": "sim"}.get(want, want)
                tok = None
                for part in headers.get("cookie", "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "dure_session" and len(v) <= 100:
                        tok = v
                res = self.reset_sim(tok, headers.get("x-csrf")) if reset and self.mode == "sim" \
                    else self.switch(want, tok, headers.get("x-csrf"), after)
                return await self._json(send, res, 400 if "error" in res else 200)
        app = self.apps.get(self.mode)
        if app is None:                                  # simulation still being prepared
            if path == "/api/auth":
                return await self._json(send, {"setup": False, "user": None, "mode": "sim", "preparing": self.status()["sim"]})
            if path.startswith("/api/"):
                return await self._json(send, {"detail": "simulation preparing", "preparing": self.status()["sim"]}, 503)
            app = self.apps["live"]                      # the page and its files are the same in both
        return await app(scope, receive, send)

    @staticmethod
    async def _json(send, obj, status: int = 200):
        body = json.dumps(obj).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                                (b"x-content-type-options", b"nosniff"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def sim_start() -> datetime:
    """The simulation's 'now' is the real date and time (to the quarter hour), so its calendar reads like the real one:
    open it on a Wednesday afternoon and the simulated farmers are just finishing their offers."""
    now = datetime.now().replace(second=0, microsecond=0)
    return now - timedelta(minutes=now.minute % 15)
