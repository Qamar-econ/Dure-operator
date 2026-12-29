"""Operator dashboard API. Local only (127.0.0.1), password login, CSRF-protected writes."""
from __future__ import annotations

import csv
import io
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from ..app import Runtime
from ..clock import iso, parse
from ..security import csv_safe, encrypt_file, hash_secret, new_token, token_hash, valid_phone, verify_secret

STATIC = Path(__file__).parent / "static"
COOKIE = "dure_session"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; frame-src 'self' https://embed.windy.com; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
NAME_RE = r"^[\w .,'()\-]{1,60}$"
REAUTH_MIN = 5          # sensitive functions need the password confirmed within this many minutes


# ------------------------------------------------------------------ request models (all bounded)
class Setup(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: str = Field(min_length=12, max_length=128)
    code: str = Field(default="", max_length=100)


class Login(BaseModel):
    username: str = Field(max_length=32)
    password: str = Field(max_length=128)


class FarmerImport(BaseModel):
    csv: str = Field(min_length=1, max_length=200_000)


class NewParticipant(BaseModel):
    role: Literal["farmer", "buyer", "driver", "inspector"]
    name: str = Field(pattern=NAME_RE)
    phone: str = Field(max_length=16)
    pickup_point: str | None = Field(default=None, max_length=40, pattern=NAME_RE)
    capacity_kg: float | None = Field(default=None, ge=0, le=60000)
    min_grade: Literal["A", "B", "C"] | None = None

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v):
        if not valid_phone(v):
            raise ValueError("phone must be digits with country code")
        return v


class StandingOrder(BaseModel):
    buyer_id: int = Field(ge=1)
    grade: Literal["A", "B", "C"]
    kg: float = Field(ge=25, le=5000)
    premium_pct: float = Field(ge=0, le=15)
    note: str = Field(default="", max_length=200, pattern=r"^[\w .,'()%+/:\-]{0,200}$")


class Decision(BaseModel):
    approve: bool
    text: str = Field(default="", max_length=480)     # review mode: the operator's edit of the Small AI's answer


class Inspection(BaseModel):
    lot: str = Field(pattern=r"^S-\d{4,5}$")
    kg: float = Field(gt=0, le=60000)
    moisture: float = Field(ge=0, le=40)
    foreign: float = Field(ge=0, le=100)
    splits: float = Field(ge=0, le=100)


class Retest(BaseModel):
    lot: str = Field(pattern=r"^S-\d{4,5}$")
    moisture: float = Field(ge=0, le=40)
    foreign: float = Field(ge=0, le=100)
    splits: float = Field(ge=0, le=100)


class Price(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(min_length=2, max_length=80)
    price: float = Field(gt=0, le=1000)


class Paid(BaseModel):
    method: Literal["mobile money", "cash", "bank"]


class Flag(BaseModel):
    on: bool


class Backup(BaseModel):
    passphrase: str = Field(min_length=12, max_length=256)


class Advance(BaseModel):
    hours: float = Field(gt=0, le=168)


class TestSms(BaseModel):
    channel: Literal["sell", "buy"]
    phone: str = Field(max_length=16)
    text: str = Field(min_length=1, max_length=480)


class ModelChoice(BaseModel):
    tier: Literal["reader", "brain"]
    file: str | None = Field(default=None, pattern=r"^[\w.\-]{1,120}\.gguf$")
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


class PasswordChange(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(min_length=12, max_length=128)


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: str = Field(min_length=12, max_length=128)


class ManualTruck(BaseModel):
    driver_id: int = Field(gt=0)
    price: float = Field(gt=0, le=1_000_000)


class AIMode(BaseModel):
    brain_mode: Literal["off", "shadow"]
    brain_actions_enabled: list[str] = Field(default_factory=list, max_length=10)


def setup_code(data_dir: Path) -> str:
    """One-time code that only the person who started Dure can read (it is in their own data folder)."""
    from ..security import restrict_file
    f = data_dir / "setup-code.txt"
    if not f.exists():
        f.write_text(new_token(18))
        restrict_file(f)
    return f.read_text(encoding="utf-8").strip()


class Reauth(BaseModel):
    password: str = Field(min_length=1, max_length=128)


def create_app(rt: Runtime, data_dir: Path, port: int, loop=None, sim=None, no_window: bool = False,
               open_setup: bool = False) -> FastAPI:
    """`open_setup` skips the first-account setup code. Only a demo started inside a GitHub Codespace sets it
    (see `__main__`): there nobody can read the data folder from a notepad, and the forwarded port is private
    to the signed-in GitHub account."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.data_dir = str(data_dir)
    db, m, op = rt.db, rt.market, rt.operator
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}
    # Testing in GitHub Codespaces: the forwarded address is this codespace's own, and only its owner can open it.
    if os.environ.get("CODESPACE_NAME") and os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"):
        allowed_origins.add(f"https://{os.environ['CODESPACE_NAME']}-{port}.{os.environ['GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN']}")
        # The Codespaces proxy rewrites the browser's Origin to its own local address on the way in.
        allowed_origins |= {f"https://localhost:{port}", f"https://127.0.0.1:{port}"}

    # -------------------------------------------------------------- middleware
    @app.middleware("http")
    async def guard(request: Request, call_next):
        # DNS-rebinding and cross-site protection: only our own host and origin are served.
        if request.headers.get("host", "") not in allowed_hosts:
            return PlainTextResponse("forbidden host", status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin is not None and origin not in allowed_origins:
            return PlainTextResponse("forbidden origin", status_code=403)
        limit = (12 * 1024 * 1024 if request.url.path.endswith("/photo") else
                 4 * 1024 ** 3 if request.url.path == "/api/packs/upload" else 64 * 1024)
        if request.method not in ("GET", "HEAD") and request.headers.get("transfer-encoding", "").lower() == "chunked":
            return PlainTextResponse("length required", status_code=411)
        if int(request.headers.get("content-length") or 0) > limit:
            return PlainTextResponse("request too large", status_code=413)
        resp = await call_next(request)
        # the cycle brief PDF is the one thing shown inside Dure's own page (Data > Brief); nothing may frame anything else
        framed = request.url.path.startswith("/api/briefs/") and request.url.path.endswith("/pdf") and request.query_params.get("inline") == "1"
        resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'") if framed else CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN" if framed else "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # -------------------------------------------------------------- auth
    def audit(user: str, action: str, detail: dict | str = "") -> None:
        from datetime import datetime
        db.audit(iso(datetime.now()), user, action, json.dumps(detail) if isinstance(detail, dict) else (detail or ""))

    def real_now():
        from datetime import datetime
        return datetime.now()

    def session(request: Request) -> dict:
        tok = request.cookies.get(COOKIE)
        if not tok or len(tok) > 100:
            raise HTTPException(401, "login required")
        s = db.one("SELECT s.*, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=?",
                   (token_hash(tok),))
        if not s or parse(s["expires_at"]) < real_now():
            raise HTTPException(401, "login required")
        if request.method not in ("GET", "HEAD"):
            import hmac
            if not hmac.compare_digest(request.headers.get("x-csrf", ""), s["csrf"]):
                raise HTTPException(403, "bad CSRF token")
        return s

    @app.get("/api/auth")
    def auth_state(request: Request):
        need_setup = db.val("SELECT COUNT(*) FROM users") == 0
        try:
            s = session(request)
            return {"setup": need_setup, "user": s["username"], "csrf": s["csrf"], "code_needed": not open_setup}
        except HTTPException:
            return {"setup": need_setup, "user": None, "mode": "demo" if sim else "live", "code_needed": not open_setup}

    @app.post("/api/setup")
    def setup(body: Setup):
        import hmac
        with db.lock:
            if db.val("SELECT COUNT(*) FROM users"):
                raise HTTPException(403, "already set up")
            if not open_setup and not hmac.compare_digest(body.code, setup_code(data_dir)):
                raise HTTPException(403, "The setup code is missing or wrong. Enter it below.")
            db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
                 (body.username, hash_secret(body.password), "admin", iso(real_now())))
        (data_dir / "setup-code.txt").unlink(missing_ok=True)
        audit(body.username, "setup")
        return {"ok": True}

    @app.post("/api/login")
    def login(body: Login, response: Response):
        u = db.one("SELECT * FROM users WHERE username=?", (body.username,))
        now = real_now()
        # across all usernames: stops trying one password against many names
        recent_fails = db.val("SELECT COUNT(*) FROM audit WHERE action='login_failed' AND created_at>=?",
                              (iso(now - timedelta(minutes=15)),))
        if recent_fails >= 20:
            raise HTTPException(429, "too many failed sign-ins; wait 15 minutes")
        if u and u["locked_until"] and parse(u["locked_until"]) > now:
            raise HTTPException(429, "too many attempts; try again in 15 minutes")
        if not u or not verify_secret(body.password, u["pw_hash"]):
            if u:
                fails = u["failures"] + 1
                lock = iso(now + timedelta(minutes=15)) if fails >= rt.settings.security.login_max_failures else None
                db.x("UPDATE users SET failures=?, locked_until=? WHERE id=?", (0 if lock else fails, lock, u["id"]))
            audit(body.username[:32], "login_failed")
            raise HTTPException(401, "wrong username or password")
        db.x("UPDATE users SET failures=0, locked_until=NULL WHERE id=?", (u["id"],))
        db.x("DELETE FROM sessions WHERE expires_at<?", (iso(now),))
        tok, csrf = new_token(), new_token()
        db.x("INSERT INTO sessions(token_hash,user_id,csrf,expires_at,reauth_until) VALUES(?,?,?,?,?)",
             (token_hash(tok), u["id"], csrf, iso(now + timedelta(hours=rt.settings.security.session_hours)),
              iso(now + timedelta(minutes=REAUTH_MIN))))
        response.set_cookie(COOKIE, tok, httponly=True, samesite="strict", path="/",
                            max_age=rt.settings.security.session_hours * 3600)
        audit(u["username"], "login")
        return {"ok": True, "csrf": csrf}

    def fresh(s: dict) -> None:
        """Sensitive functions (money settings, the price formula, AI models, operators) need the password again."""
        if not s.get("reauth_until") or parse(s["reauth_until"]) < real_now():
            raise HTTPException(428, "confirm your password to continue")

    @app.post("/api/reauth")
    def reauth(body: Reauth, s=Depends(session)):
        u = db.one("SELECT * FROM users WHERE id=?", (s["user_id"],))
        now = real_now()
        if u["locked_until"] and parse(u["locked_until"]) > now:
            raise HTTPException(429, "too many attempts; try again in 15 minutes")
        if not verify_secret(body.password, u["pw_hash"]):
            fails = u["failures"] + 1
            if fails >= rt.settings.security.login_max_failures:     # guessing ends the session and locks the account
                db.x("UPDATE users SET failures=0, locked_until=? WHERE id=?", (iso(now + timedelta(minutes=15)), u["id"]))
                db.x("DELETE FROM sessions WHERE user_id=?", (u["id"],))
            else:
                db.x("UPDATE users SET failures=? WHERE id=?", (fails, u["id"]))
            audit(s["username"], "reauth_failed")
            raise HTTPException(401 if fails < rt.settings.security.login_max_failures else 429, "wrong password")
        db.x("UPDATE users SET failures=0 WHERE id=?", (u["id"],))
        db.x("UPDATE sessions SET reauth_until=? WHERE token_hash=?", (iso(now + timedelta(minutes=REAUTH_MIN)), s["token_hash"]))
        audit(s["username"], "reauth")
        return {"ok": True, "minutes": REAUTH_MIN}

    @app.post("/api/logout")
    def logout(request: Request, response: Response, s=Depends(session)):
        db.x("DELETE FROM sessions WHERE token_hash=?", (s["token_hash"],))
        response.delete_cookie(COOKIE, path="/")
        audit(s["username"], "logout")
        return {"ok": True}

    def write_lock():
        """Dashboard changes wait for the market loop to finish its current step."""
        if not rt.lock.acquire(timeout=120):
            raise HTTPException(503, "market busy, try again")
        try:
            yield
        finally:
            rt.lock.release()

    @app.post("/api/password")
    def change_password(body: PasswordChange, request: Request, s=Depends(session)):
        u = db.one("SELECT * FROM users WHERE id=?", (s["user_id"],))
        if not verify_secret(body.current, u["pw_hash"]):
            audit(s["username"], "password_change_failed")
            raise HTTPException(403, "current password is wrong")
        if body.new == body.current:
            raise HTTPException(400, "choose a different password")
        db.x("UPDATE users SET pw_hash=? WHERE id=?", (hash_secret(body.new), u["id"]))
        # every other session of this user ends: a stolen session dies with the old password
        db.x("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (u["id"], s["token_hash"]))
        audit(s["username"], "password_changed")
        return {"ok": True}

    @app.get("/api/users")
    def users(s=Depends(session)):
        return db.q("SELECT id, username, role, created_at, locked_until FROM users ORDER BY id")

    @app.post("/api/users")
    def add_user(body: NewUser, s=Depends(session)):
        me = db.one("SELECT role FROM users WHERE id=?", (s["user_id"],))
        if me["role"] != "admin":
            raise HTTPException(403, "only the admin can add operators")
        fresh(s)
        if db.one("SELECT id FROM users WHERE username=?", (body.username,)):
            raise HTTPException(409, "username taken")
        db.x("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
             (body.username, hash_secret(body.password), "operator", iso(real_now())))
        audit(s["username"], "add_user", {"username": body.username})
        return {"ok": True}

    # -------------------------------------------------------------- reads
    @app.get("/api/overview")
    def overview(s=Depends(session)):
        w = m.week()
        t = m.times(w)
        ai = rt.settings.ai
        return {
            "now": m.nows(), "simulated": rt.simulated, "market": rt.settings.market_name,
            "week": {"label": w["label"], "phase": w["phase"], "reserve": json.loads(w["reserve"] or "{}"),
                     "times": {k: iso(v) for k, v in t.items()}},
            "pool": m.pool_totals(w["id"]) if w["phase"] in ("pre", "intake") else {
                r["g"]: {"kg": r["kg"], "lots": r["n"]} for r in db.q(
                    "SELECT prelim_grade g, SUM(kg) kg, COUNT(*) n FROM lots WHERE week_id=? AND status NOT IN "
                    "('cancelled') GROUP BY g", (w["id"],))},
            "counts": {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM lots WHERE week_id=? GROUP BY status", (w["id"],))},
            "demand": db.one("SELECT COUNT(DISTINCT buyer_id) buyers, COALESCE(SUM(kg),0) kg FROM demand WHERE week_id=? AND kg>0", (w["id"],)),
            "approvals": db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'"),
            "alerts": db.q("SELECT * FROM alerts WHERE seen=0 ORDER BY id DESC LIMIT 20"),
            "reference": {"price": m.reference_price(), "age_days": m.reference_age_days()},
            "rain": bool(db.flag("rain_forecast", False)),
            "ai": {"reader": rt.reader_llm.info(), "brain": rt.brain_llm.info(), "brain_mode": ai.brain_mode,
                   "brain_actions_enabled": ai.brain_actions_enabled, "shadow": op.shadow_score()},
            "phones": rt.gateway.status(),
            "loop_error": getattr(loop, "last_error", None),
            "briefing": db.flag("briefing"),
            "today": op.briefing_facts(),
            "outbox": db.val("SELECT COUNT(*) FROM messages WHERE direction='out' AND status IN ('queued','retry')"),
            "checklist": [
                {"item": "Sell phone paired and connected", "done": bool(rt.gateway.status().get("sell", {}).get("connected"))},
                {"item": "Buy phone paired and connected", "done": bool(rt.gateway.status().get("buy", {}).get("connected"))},
                {"item": "Reference price entered this week", "done": (m.reference_age_days() or 99) <= 7},
                {"item": "At least 2 buyers registered (with PINs)", "done": db.val(
                    "SELECT COUNT(*) FROM participants WHERE role='buyer' AND active=1 AND pin_hash IS NOT NULL") >= 2},
                {"item": "At least 1 truck driver registered", "done": db.val(
                    "SELECT COUNT(*) FROM participants WHERE role='driver' AND active=1 AND pin_hash IS NOT NULL") >= 1},
                {"item": "SMS reader model loaded (optional)", "done": rt.reader_llm.available, "optional": True},
                {"item": "Encrypted backup in the last 7 days", "done": bool(db.flag("last_backup"))},
            ],
        }

    @app.get("/api/lots")
    def lots(s=Depends(session)):
        return db.q("SELECT l.id, l.code, l.kg, l.bags, l.dryness, l.ask_price, l.prelim_grade, l.pool, l.risk, l.status, "
                    "l.offered_price, l.final_grade, l.final_kg, l.created_at, p.name farmer, p.pickup_point, p.reputation "
                    "FROM lots l JOIN participants p ON p.id=l.farmer_id ORDER BY l.id DESC LIMIT 500")

    @app.get("/api/auctions")
    def auctions(s=Depends(session)):
        out = []
        for a in db.q("SELECT * FROM auctions ORDER BY id DESC LIMIT 20"):
            a["label"] = m.auction_label(a)
            a["result"] = json.loads(a["result"] or "{}")
            a["bids"] = db.q("SELECT b.book, b.price, b.kg, b.round, b.created_at, p.name buyer FROM bids b "
                             "JOIN participants p ON p.id=b.buyer_id WHERE auction_id=? ORDER BY b.id", (a["id"],))
            a["allocations"] = db.q("SELECT a.book, a.price, a.kg, a.confirmed, a.dropped, p.name buyer FROM allocations a "
                                    "JOIN participants p ON p.id=a.buyer_id WHERE auction_id=?", (a["id"],))
            out.append(a)
        return out

    @app.get("/api/trucks")
    def trucks(s=Depends(session)):
        rows = db.q("SELECT j.*, p.name driver FROM truck_jobs j LEFT JOIN participants p ON p.id=j.driver_id ORDER BY j.id DESC LIMIT 50")
        for r in rows:
            r["stops"] = json.loads(r["stops"])
            r["bids"] = db.q("SELECT b.price, b.created_at, p.name driver, p.reputation FROM truck_bids b JOIN participants p "
                             "ON p.id=b.driver_id WHERE job_id=? ORDER BY b.price", (r["id"],))
        return rows

    @app.get("/api/approvals")
    def approvals(s=Depends(session)):
        rows = db.q("SELECT * FROM approvals ORDER BY status='pending' DESC, id DESC LIMIT 100")
        for r in rows:
            r["params"] = json.loads(r["params"])
        return rows

    @app.get("/api/decisions")
    def decisions(s=Depends(session)):
        rows = db.q("SELECT id, created_at, source, mode, action, params, reason, verdict, executed, agreed "
                    "FROM decisions ORDER BY id DESC LIMIT 200")
        for r in rows:
            r["params"] = json.loads(r["params"] or "{}")
        return rows

    @app.get("/api/messages")
    def messages(s=Depends(session)):
        return db.q("SELECT id, direction, channel, phone, text, status, parser, created_at FROM messages "
                    "ORDER BY id DESC LIMIT 300")

    @app.get("/api/participants")
    def participants(s=Depends(session)):
        return db.q("SELECT id, role, name, phone, pickup_point, capacity_kg, reputation, strikes, suspended_until, "
                    "min_grade, locked_until, active, pin_hash IS NOT NULL has_pin FROM participants ORDER BY role, name")

    @app.get("/api/settlements")
    def settlements(s=Depends(session)):
        return db.q("SELECT s.*, l.code, p.name farmer FROM settlements s JOIN lots l ON l.id=s.lot_id "
                    "JOIN participants p ON p.id=s.farmer_id ORDER BY s.status='paid', s.id DESC LIMIT 500")

    @app.get("/api/prices")
    def prices(s=Depends(session)):
        return db.q("SELECT * FROM market_prices ORDER BY date DESC, id DESC LIMIT 50")

    @app.get("/api/integrity")
    def integrity(s=Depends(session)):
        """Read-only end-to-end check of the market's records (dure/integrity.py)."""
        from ..integrity import check
        with rt.lock:
            problems = check(rt.market)
        return {"problems": problems, "lots": db.val("SELECT COUNT(*) FROM lots"),
                "settlements": db.val("SELECT COUNT(*) FROM settlements"),
                "ledger": db.val("SELECT COUNT(*) FROM ledger")}

    @app.get("/api/audit")
    def audit_log(s=Depends(session)):
        return {"rows": db.q("SELECT id, created_at, username, action, detail FROM audit ORDER BY id DESC LIMIT 200"),
                "integrity": db.verify_audit()}

    @app.get("/api/export/registry.csv")
    def export_registry(s=Depends(session)):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["lot", "farmer", "pickup_point", "kg", "status", "grade", "final_kg", "price", "amount", "paid"])
        for r in db.q("SELECT l.code, p.name, p.pickup_point, l.kg, l.status, l.final_grade, l.final_kg, st.price, "
                      "st.amount, st.status pay FROM lots l JOIN participants p ON p.id=l.farmer_id "
                      "LEFT JOIN settlements st ON st.lot_id=l.id ORDER BY l.id"):
            w.writerow([csv_safe(v) for v in r.values()])
        audit(s["username"], "export_registry")
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="dure-registry.csv"'})

    # -------------------------------------------------------------- writes
    @app.post("/api/approvals/{aid}")
    def decide(aid: int, body: Decision, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        res = op.resolve(aid, body.approve, s["username"], text=body.text)
        db.x("UPDATE approvals SET resolved_by=? WHERE id=?", (s["username"], aid))
        audit(s["username"], "approval", {"id": aid, "approve": body.approve, "edited": bool(body.text.strip()), "result": res})
        return {"result": res}

    @app.post("/api/approvals/{aid}/remind")
    def remind(aid: int, s=Depends(session), _l=Depends(write_lock)):
        """Text a buyer who has not prepaid. Moves no money, so no second password; at most once per six hours."""
        res = op.remind_buyer(aid, s["username"])
        audit(s["username"], "remind_buyer", {"id": aid, "result": res})
        if res == "not pending":
            raise HTTPException(409, "This alert is already settled")
        return {"result": res}

    @app.get("/api/standing-orders")
    def standing_orders(s=Depends(session)):
        return {"orders": db.q("SELECT o.id, o.buyer_id, p.name buyer, p.reputation, o.grade, o.kg, o.premium, o.status, o.created_at, "
                               "o.approved_by FROM standing_orders o JOIN participants p ON p.id=o.buyer_id ORDER BY o.status, o.id"),
                "threshold": m.s.guardrails.premium_reputation, "buyer_threshold": m.s.guardrails.buyer_fixed_reputation, "newcomer_share": m.s.guardrails.newcomer_share}

    @app.post("/api/standing-orders")
    def propose_standing_order(body: StandingOrder, s=Depends(session), _l=Depends(write_lock)):
        """Records a buyer's standing order as a task: it starts only when a person approves it in the task list."""
        try:
            oid = m.propose_standing_order(body.buyer_id, body.grade, body.kg, body.premium_pct / 100, body.note, s["username"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "standing_order_proposed", {"id": oid, "buyer": body.buyer_id, "grade": body.grade, "kg": body.kg,
                                                         "premium_pct": body.premium_pct})
        return {"id": oid}

    @app.post("/api/standing-orders/{oid}/end")
    def end_standing_order(oid: int, s=Depends(session), _l=Depends(write_lock)):
        o = db.one("SELECT * FROM standing_orders WHERE id=?", (oid,))
        if not o or o["status"] == "ended":
            raise HTTPException(409, "This fixed order is not running")
        m.set_standing_order(oid, False, s["username"])
        audit(s["username"], "standing_order_ended", {"id": oid})
        return {"result": "ended"}

    @app.post("/api/participants")
    def add_participant(body: NewParticipant, s=Depends(session), _l=Depends(write_lock)):
        if db.one("SELECT id FROM participants WHERE phone=?", (body.phone,)):
            raise HTTPException(409, "phone already registered")
        pid = m.add_participant(body.role, body.name, body.phone, body.pickup_point, body.capacity_kg)
        if body.min_grade and body.role == "buyer":
            db.x("UPDATE participants SET min_grade=? WHERE id=?", (body.min_grade, pid))
        pin = m.issue_pin(pid) if body.role != "farmer" else None
        if body.role == "farmer":
            m.welcome_farmer(pid)                      # the form promises it: the farmer gets the selling code by SMS
        audit(s["username"], "add_participant", {"id": pid, "role": body.role})
        return {"id": pid, "pin": pin}

    @app.post("/api/participants/import")
    def import_farmers(body: FarmerImport, s=Depends(session), _l=Depends(write_lock)):
        """Register many farmers at once from a list (name, phone, village), e.g. from a field survey. Each row is
        checked like the one-by-one form; rows with a problem are skipped and reported, nothing else changes."""
        from pydantic import ValidationError
        rows = list(csv.reader(io.StringIO(body.csv)))
        if len(rows) > 2001:
            raise HTTPException(413, "at most 2,000 farmers in one list")
        added, skipped = 0, []
        for i, r in enumerate(rows, 1):
            r = [c.strip() for c in r]
            if not any(r) or (i == 1 and r and r[0].lower() == "name"):
                continue                                   # blank line or a header row
            try:
                p = NewParticipant(role="farmer", name=r[0], phone=(r[1] if len(r) > 1 else "").replace(" ", ""),
                                   pickup_point=(r[2] if len(r) > 2 and r[2] else None))
            except (ValidationError, IndexError):
                skipped.append({"row": i, "why": "name, phone or village is not valid"})
                continue
            if db.one("SELECT id FROM participants WHERE phone=?", (p.phone,)):
                skipped.append({"row": i, "why": "phone already registered"})
                continue
            try:
                m.welcome_farmer(m.add_participant("farmer", p.name, p.phone, p.pickup_point))
                added += 1
            except ValueError as e:
                skipped.append({"row": i, "why": str(e)[:80]})
        audit(s["username"], "import_farmers", {"added": added, "skipped": len(skipped)})
        return {"added": added, "skipped": skipped[:200]}

    @app.post("/api/participants/{pid}/pin")
    def reset_pin(pid: int, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        p = m.participant(pid)
        if not p or p["role"] == "farmer":
            raise HTTPException(400, "PINs are for buyers, drivers and inspectors")
        audit(s["username"], "reset_pin", {"id": pid})
        return {"pin": m.issue_pin(pid)}

    @app.post("/api/participants/{pid}/active")
    def set_active(pid: int, body: Flag, s=Depends(session), _l=Depends(write_lock)):
        db.x("UPDATE participants SET active=? WHERE id=?", (int(body.on), pid))
        audit(s["username"], "set_active", {"id": pid, "on": body.on})
        return {"ok": True}

    @app.post("/api/trucks/{code}/assign")
    def assign_truck(code: str, body: ManualTruck, s=Depends(session), _l=Depends(write_lock)):
        from .. import dispatch
        if not re.fullmatch(r"T-\d{3,5}", code):
            raise HTTPException(404)
        j = db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
        d = m.participant(body.driver_id)
        if not j or j["status"] not in ("failed", "held", "tender"):
            raise HTTPException(400, "this job is not waiting for a driver")
        if not d or d["role"] != "driver" or not d["active"]:
            raise HTTPException(400, "not an active registered driver")
        dispatch.award(m, code, d["id"], body.price)
        db.x("UPDATE truck_jobs SET status='accepted' WHERE code=?", (code,))   # agreed by phone already
        dispatch.send_pickup_list(m, code)
        audit(s["username"], "assign_truck", {"job": code, "driver": d["id"], "price": body.price})
        return {"ok": True}

    @app.get("/api/report")
    def report(s=Depends(session)):
        out = []
        for w in db.q("SELECT * FROM weeks ORDER BY id DESC LIMIT 12"):
            lots = db.q("SELECT * FROM lots WHERE week_id=?", (w["id"],))
            st = db.q("SELECT * FROM settlements WHERE week_id=?", (w["id"],))
            ref = db.one("SELECT price FROM market_prices WHERE date<=? ORDER BY date DESC, id DESC LIMIT 1",
                         (w["anchor"][:10],)) or db.one("SELECT price FROM market_prices ORDER BY date LIMIT 1")
            sold_kg = sum(x["kg"] for x in st)
            paid = sum(x["amount"] for x in st)
            avg = paid / sold_kg if sold_kg else None
            grades = {}
            for g in "ABC":
                rows = [x for x in st if db.val("SELECT final_grade FROM lots WHERE id=?", (x["lot_id"],)) == g]
                k = sum(x["kg"] for x in rows)
                grades[g] = {"kg": k, "avg_price": round(sum(x["amount"] for x in rows) / k, 2) if k else None}
            out.append({
                "week": w["label"], "phase": w["phase"],
                "farmers_offering": len({l["farmer_id"] for l in lots}), "lots": len(lots),
                "offered_kg": sum(l["kg"] for l in lots if l["status"] != "cancelled"),
                "sold_kg": sold_kg, "farmers_paid": len({x["farmer_id"] for x in st if x["status"] == "paid"}),
                "paid_total": round(sum(x["amount"] for x in st if x["status"] == "paid"), 2),
                "owed_total": round(sum(x["amount"] for x in st if x["status"] != "paid"), 2),
                "avg_price": round(avg, 2) if avg else None, "reference_price": ref["price"] if ref else None,
                "vs_reference": round(avg / ref["price"] - 1, 3) if avg and ref else None,
                "grades": grades,
                "said_no": sum(1 for l in lots if l["status"] == "no"),
                "rejected": sum(1 for l in lots if l["status"] == "rejected"),
                "no_shows": db.val("SELECT COUNT(*) FROM reputation_events e JOIN lots l ON l.code=e.note "
                                   "WHERE e.kind='no_show' AND l.week_id=?", (w["id"],)),
                "truck_cost": db.val("SELECT COALESCE(SUM(price),0) FROM truck_jobs WHERE week_id=? AND status IN "
                                     "('accepted','delivered')", (w["id"],)),
                # competition: how many buyers bid, and how much of the awarded kg the largest buyer took
                "bidders": db.val("SELECT COUNT(DISTINCT b.buyer_id) FROM bids b JOIN auctions a ON a.id=b.auction_id "
                                  "WHERE a.week_id=?", (w["id"],)),
                "top_buyer_share": (lambda rows: round(max(rows) / sum(rows), 3) if rows and sum(rows) else None)(
                    [r["kg"] for r in db.q("SELECT SUM(al.kg) kg FROM allocations al JOIN auctions a ON a.id=al.auction_id "
                                           "WHERE a.week_id=? AND al.dropped=0 GROUP BY al.buyer_id", (w["id"],))]),
            })
        return out

    @app.post("/api/inspections")
    def inspect(body: Inspection, s=Depends(session), _l=Depends(write_lock)):
        msg = m.inspect(body.lot, body.kg, body.moisture, body.foreign, body.splits, None)
        audit(s["username"], "inspection", body.model_dump())
        return {"message": msg}

    @app.get("/api/disputes")
    def disputes(s=Depends(session)):
        return db.q("SELECT d.*, l.code, p.name farmer FROM disputes d JOIN lots l ON l.id=d.lot_id "
                    "JOIN participants p ON p.id=l.farmer_id ORDER BY d.id DESC LIMIT 100")

    @app.post("/api/inspections/retest")
    def retest(body: Retest, s=Depends(session), _l=Depends(write_lock)):
        msg = m.retest(body.lot, body.moisture, body.foreign, body.splits)
        audit(s["username"], "retest", body.model_dump())
        return {"message": msg}

    @app.post("/api/settlements/{sid}/paid")
    def paid(sid: int, body: Paid, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        m.mark_paid(sid, body.method)
        audit(s["username"], "mark_paid", {"id": sid, "method": body.method})
        return {"ok": True}

    @app.post("/api/prices")
    def add_price(body: Price, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        db.x("INSERT INTO market_prices(date,source,price,note) VALUES(?,?,?,?)", (body.date, body.source, body.price, s["username"]))
        audit(s["username"], "add_price", body.model_dump())
        return {"ok": True}

    @app.post("/api/rain")
    def rain(body: Flag, s=Depends(session), _l=Depends(write_lock)):
        db.set_flag("rain_forecast", body.on, m.nows())
        audit(s["username"], "rain_flag", {"on": body.on})
        return {"ok": True}

    @app.post("/api/briefing")
    def make_briefing(s=Depends(session)):
        if not rt.brain_llm.available:
            raise HTTPException(400, "load an operator brain model on the AI page first")
        import threading
        threading.Thread(target=op.write_briefing, args=(rt.brain_llm,), daemon=True).start()
        return {"started": True}

    @app.post("/api/alerts/seen")
    def alerts_seen(s=Depends(session)):
        db.x("UPDATE alerts SET seen=1")
        return {"ok": True}

    @app.post("/api/ai")
    def ai_mode(body: AIMode, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        from ..guardrails import BRAIN_ACTIONS
        body.brain_actions_enabled = []          # nothing is handed to a language model to execute
        bad = [a for a in body.brain_actions_enabled if a not in BRAIN_ACTIONS]
        if bad:
            raise HTTPException(400, f"not brain actions: {bad}")
        rt.settings.ai.brain_mode = body.brain_mode
        rt.settings.ai.brain_actions_enabled = body.brain_actions_enabled
        rt.settings.save(data_dir / "settings.json")
        audit(s["username"], "ai_mode", body.model_dump())
        return {"ok": True}

    KNOWN = json.loads((Path(__file__).parents[1] / "ai" / "known_models.json").read_text(encoding="utf-8"))
    models_dir = data_dir / "models"
    models_dir.mkdir(exist_ok=True)

    @app.get("/api/models")
    def models(s=Depends(session)):
        files = []
        for f in sorted(models_dir.glob("*.gguf")):
            k = KNOWN.get(f.name, {})
            files.append({"file": f.name, "gb": round(f.stat().st_size / 1e9, 2), "known": bool(k),
                          "tier": k.get("tier"), "source": k.get("source"), "note": k.get("note")})
        return {"folder": str(models_dir), "files": files,
                "reader": Path(rt.settings.ai.reader_model).name if rt.settings.ai.reader_model else None,
                "brain": Path(rt.settings.ai.brain_model).name if rt.settings.ai.brain_model else None}

    @app.post("/api/models")
    def set_model(body: ModelChoice, s=Depends(session)):
        fresh(s)
        if body.file is None:
            path, sha = "", ""
        else:
            f = models_dir / body.file
            # only plain file names from our own models folder: no paths, no links elsewhere
            if f.parent.resolve() != models_dir.resolve() or not f.is_file() or f.is_symlink():
                raise HTTPException(400, "file not found in the models folder")
            sha = (body.sha256 or KNOWN.get(body.file, {}).get("sha256") or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise HTTPException(400, "unknown model: paste its SHA-256 from the official download page")
            path = str(f)
        from ..ai.llm import LocalLLM
        n_ctx, toks = (1024, 160) if body.tier == "reader" else (4096, 320)
        llm = LocalLLM(path, n_ctx=n_ctx, max_tokens=toks, n_threads=rt.settings.ai.n_threads, expected_sha256=sha)
        if path and not llm.available:
            raise HTTPException(400, llm.error)
        with rt.lock:
            if body.tier == "reader":
                rt.settings.ai.reader_model, rt.settings.security.reader_model_sha256 = path, sha
                rt.reader_llm = llm
                m.reader.llm = llm
            else:
                rt.settings.ai.brain_model, rt.settings.security.brain_model_sha256 = path, sha
                rt.brain_llm = llm
                op.brain.llm = llm
            rt.settings.save(data_dir / "settings.json")
        audit(s["username"], "set_model", {"tier": body.tier, "file": body.file})
        return {"ok": True, "info": llm.info()}

    @app.post("/api/backup")
    def backup(body: Backup, s=Depends(session), _l=Depends(write_lock)):
        fresh(s)
        bdir = data_dir / "backups"
        bdir.mkdir(exist_ok=True)
        tmp = bdir / ".snapshot.db"
        db.backup(tmp, plain=True)
        name = f"dure-{real_now():%Y%m%d-%H%M}.dbk"
        try:
            encrypt_file(tmp, bdir / name, body.passphrase)
        finally:
            tmp.unlink(missing_ok=True)
        db.set_flag("last_backup", iso(real_now()), m.nows())
        audit(s["username"], "backup", {"file": name})
        return {"file": str(bdir / name)}

    # -------------------------------------------------------------- simulator controls (demo only)
    @app.post("/api/sim/advance")
    def sim_advance(body: Advance, s=Depends(session)):
        if sim is None:
            raise HTTPException(404, "not in simulation mode")
        target = sim.clock.now() + timedelta(minutes=int(body.hours * 4) * 15)
        while sim.clock.now() < target:
            sim.skip_quiet(target)                      # "skip to the next step" does not crawl through a closed weekend or the night
            if sim.clock.now() >= target:
                break
            sim.step(15, operator=False)
        return {"now": m.nows()}

    @app.post("/api/sim/sms")
    def sim_sms(body: TestSms, s=Depends(session)):
        if sim is None:
            raise HTTPException(404, "not in simulation mode")
        if not valid_phone(body.phone):
            raise HTTPException(400, "bad phone")
        rt.gateway.inject(body.channel, body.phone, body.text)
        rt.step()
        return {"replies": rt.gateway.inbox_of.get(body.phone, [])[-3:]}

    @app.post("/api/window/show")
    def window_show(request: Request):
        """A second launch of Dure asks this one to come to the front (token from the user's own data folder)."""
        import hmac
        tok = getattr(app.state, "instance_token", "")
        if not tok or not hmac.compare_digest(request.headers.get("x-dure-instance", ""), tok):
            raise HTTPException(403, "forbidden")
        fn = getattr(app.state, "show_window", None)
        if fn:
            fn()
        return {"ok": True}

    from .api2 import register
    ctx = {"rt": rt, "data_dir": data_dir, "port": port, "sim": sim, "session": session,
           "write_lock": write_lock, "audit": audit, "no_window": no_window, "fresh": fresh}
    register(app, ctx)
    from .api3 import register as register3
    register3(app, ctx)

    # -------------------------------------------------------------- static
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", media_type="text/html")

    @app.get("/static/{name}")
    def static(name: str):
        if not re.fullmatch(r"[a-z0-9_-]+\.(js|css|svg|woff2|jpg)", name):
            raise HTTPException(404)
        f = STATIC / name
        if not f.is_file():
            raise HTTPException(404)
        types = {"js": "text/javascript", "css": "text/css", "svg": "image/svg+xml", "woff2": "font/woff2", "jpg": "image/jpeg"}
        return FileResponse(f, media_type=types[name.rsplit(".", 1)[1]])

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        m.alert(f"Dashboard error on {request.url.path}: {type(exc).__name__}", "warn")
        return JSONResponse({"detail": "internal error"}, status_code=500)

    return app
