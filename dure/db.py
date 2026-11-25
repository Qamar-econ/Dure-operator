"""SQLite storage. One file holds the farmer registry, every trade and the decision log."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS participants (
  id INTEGER PRIMARY KEY,
  role TEXT NOT NULL,                 -- farmer | buyer | driver | inspector
  name TEXT NOT NULL,
  phone TEXT NOT NULL UNIQUE,
  pickup_point TEXT,
  capacity_kg REAL,
  reputation REAL NOT NULL DEFAULT 50,
  suspended_until TEXT,
  strikes INTEGER NOT NULL DEFAULT 0,
  min_grade TEXT,                     -- buyer condition (no per-farmer blocking)
  min_reputation REAL,                -- buyer condition
  pin_hash TEXT,                      -- buyers, drivers, inspectors
  pin_failures INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS weeks (
  id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,
  anchor TEXT NOT NULL,
  phase TEXT NOT NULL,                -- intake | auction | confirm | vote | tender | pickup | settle | closed | postponed
  postponed INTEGER NOT NULL DEFAULT 0,
  reserve TEXT,                       -- json grade -> price
  notes TEXT
);
CREATE TABLE IF NOT EXISTS lots (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  week_id INTEGER NOT NULL,
  farmer_id INTEGER NOT NULL,
  kg REAL NOT NULL,
  bags INTEGER,
  dryness TEXT NOT NULL DEFAULT 'unknown',
  ask_price REAL,
  prelim_grade TEXT NOT NULL DEFAULT 'B',
  pool TEXT,                          -- grade | contract | blended
  risk REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL,               -- offered | cancelled | in_auction | priced | yes | no | unsold | picked | inspected | rejected | settled
  auction_id INTEGER,
  offered_price REAL,
  final_grade TEXT,
  final_kg REAL,
  pickup_code TEXT,
  advice_sent INTEGER NOT NULL DEFAULT 0,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS auctions (
  id INTEGER PRIMARY KEY,
  week_id INTEGER NOT NULL,
  kind TEXT NOT NULL,                 -- main | express
  status TEXT NOT NULL,               -- round1 | round2 | confirm | done | held
  round1_close TEXT, round2_close TEXT, confirm_close TEXT,
  result TEXT                         -- json clearing per book
);
CREATE TABLE IF NOT EXISTS bids (
  id INTEGER PRIMARY KEY,
  auction_id INTEGER NOT NULL,
  buyer_id INTEGER NOT NULL,
  book TEXT NOT NULL,                 -- grade-A..C (open auction), contract-A..C (standing orders), blended
  price REAL NOT NULL,
  kg REAL NOT NULL,
  round INTEGER NOT NULL,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS allocations (
  id INTEGER PRIMARY KEY,
  auction_id INTEGER NOT NULL,
  buyer_id INTEGER NOT NULL,
  book TEXT NOT NULL,
  price REAL NOT NULL,
  kg REAL NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 0,
  dropped INTEGER NOT NULL DEFAULT 0,
  deposit_received INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS demand (
  id INTEGER PRIMARY KEY, week_id INTEGER, buyer_id INTEGER, kg REAL, price REAL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS inspections (
  id INTEGER PRIMARY KEY,
  lot_id INTEGER NOT NULL,
  inspector_id INTEGER,
  weight_kg REAL, moisture REAL, foreign_pct REAL, splits_pct REAL,
  grade TEXT,
  sample_code TEXT,
  buyer_id INTEGER,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS disputes (
  id INTEGER PRIMARY KEY, lot_id INTEGER, status TEXT, note TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS truck_jobs (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  week_id INTEGER NOT NULL,
  stops TEXT NOT NULL,                -- json [{point, lots:[code], bags, kg}]
  total_kg REAL NOT NULL,
  cap REAL NOT NULL,
  status TEXT NOT NULL,               -- tender | awarded | accepted | picking | delivered | failed
  driver_id INTEGER,
  price REAL,
  accept_deadline TEXT,
  rejected_drivers TEXT DEFAULT '[]',
  tender_round INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS truck_bids (
  id INTEGER PRIMARY KEY, job_id INTEGER, driver_id INTEGER, price REAL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS settlements (
  id INTEGER PRIMARY KEY,
  week_id INTEGER, lot_id INTEGER UNIQUE, farmer_id INTEGER,
  kg REAL, price REAL, amount REAL,
  status TEXT NOT NULL DEFAULT 'pending',   -- pending | cash_reported | paid | disputed
  method TEXT, paid_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  direction TEXT NOT NULL,            -- in | out
  channel TEXT NOT NULL,              -- sell | buy
  phone TEXT NOT NULL,
  text TEXT NOT NULL,                 -- PINs are redacted before storage
  status TEXT,                        -- queued | retry | sent | failed | handled | duplicate | rate_limited | rejected
  attempts INTEGER NOT NULL DEFAULT 0,
  parsed TEXT,
  parser TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS convo (
  phone TEXT PRIMARY KEY, state TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS market_prices (
  id INTEGER PRIMARY KEY, date TEXT, source TEXT, price REAL, note TEXT
);
CREATE TABLE IF NOT EXISTS flags (
  key TEXT PRIMARY KEY, value TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS reputation_events (
  id INTEGER PRIMARY KEY, participant_id INTEGER, kind TEXT, delta REAL, note TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY,
  created_at TEXT,
  source TEXT,                        -- rules | brain
  mode TEXT,                          -- acted | shadow
  action TEXT,
  params TEXT,
  reason TEXT,
  verdict TEXT,                       -- auto | notify | approve | blocked
  executed INTEGER NOT NULL DEFAULT 0,
  agreed INTEGER,                     -- shadow: did the brain agree with the rules?
  state TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY,
  created_at TEXT,
  decision_id INTEGER,
  action TEXT, params TEXT, reason TEXT,
  status TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
  resolved_at TEXT,
  resolved_by TEXT
);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'operator',
  failures INTEGER NOT NULL DEFAULT 0, locked_until TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, csrf TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS standing_orders (
  id INTEGER PRIMARY KEY,
  buyer_id INTEGER NOT NULL,
  grade TEXT NOT NULL,                -- A | B | C
  kg REAL NOT NULL,                   -- per cycle
  premium REAL NOT NULL DEFAULT 0,    -- over the fair price, e.g. 0.03 = +3%
  status TEXT NOT NULL DEFAULT 'proposed',   -- proposed | active | ended
  created_at TEXT, approved_by TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, created_at TEXT, username TEXT, action TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY, created_at TEXT, level TEXT, text TEXT, seen INTEGER DEFAULT 0
);
"""


class DB:
    def __init__(self, path: str | Path = ":memory:", key: bytes | None = None):
        """With a key, the file is sealed (see vault.py): the database lives in memory and is written back
        encrypted every couple of seconds and on close. Without one it is an ordinary SQLite file."""
        self.path = str(path)
        self.key = key if self.path != ":memory:" else None
        self._plain_left: Path | None = None
        self._saved = -1
        self.stop_saver = threading.Event()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        if self.key:
            self.conn = self._open_sealed()
        else:
            self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        with self.lock:
            self.conn.executescript(SCHEMA)
        self.migrate()
        from .ledger import ensure
        ensure(self)
        from .dispatch import ensure as ensure_trucks
        ensure_trucks(self)
        self.migrate()                    # again, so the indexes on the ledger and truck tables exist from the first run
        if self.key:
            self.flush(force=True)
            threading.Thread(target=self._saver, daemon=True, name="db-saver").start()
            import atexit
            atexit.register(self.close)
        elif self.path != ":memory:":
            from .security import restrict_file
            restrict_file(self.path)

    # ---- sealed storage
    def _open_sealed(self) -> sqlite3.Connection:
        from . import vault
        conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        p = Path(self.path)
        tmp = p.with_name(p.name + ".tmp")
        if tmp.exists() and vault.is_sealed(tmp) and not (vault.is_sealed(p) or vault.is_plain(p)):
            os.replace(tmp, p)               # stopped between wiping a plain copy and putting the sealed file in its place
        if p.exists() and p.stat().st_size:
            raw = p.read_bytes()
            if raw.startswith(vault.MAGIC):
                conn.deserialize(vault.unseal(raw, self.key))
            elif raw.startswith(vault.SQLITE):
                src = sqlite3.connect(self.path)          # a plain database from an earlier version: read it in, seal it below
                src.backup(conn)
                src.close()
                self._plain_left = p
            else:
                raise vault.VaultError("the database file is not a Dure database")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=MEMORY")
        return conn

    def _write_sealed(self, dest: str | Path, data: bytes) -> None:
        from .security import restrict_file
        from .vault import seal
        dest = Path(dest)
        tmp = dest.with_name(dest.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(seal(data, self.key))
            f.flush()
            os.fsync(f.fileno())
        if self._plain_left and Path(dest) == self._plain_left:       # first seal of an older plain database
            from .vault import shred
            for suffix in ("-wal", "-shm", "-journal"):
                shred(str(dest) + suffix)
            shred(dest, keep=True)                                  # zero the readable file where it lies
            self._plain_left = None
        os.replace(tmp, dest)
        restrict_file(dest)

    def flush(self, force: bool = False) -> None:
        """Write the sealed database to disk if anything changed (never in the middle of a transaction)."""
        if not self.key:
            return
        with self.lock:
            n = self.conn.total_changes
            if self.conn.in_transaction or (not force and n == self._saved):
                return
            data = self.conn.serialize()
            self._saved = n
        self._write_sealed(self.path, bytes(data))

    def _saver(self) -> None:
        wait = 1.5
        while not self.stop_saver.wait(wait):
            t0 = time.perf_counter()
            try:
                self.flush()
            except Exception:
                pass
            wait = max(1.5, 20 * (time.perf_counter() - t0))      # a big database is written less often, never starving the market

    def close(self) -> None:
        if self.key and not self.stop_saver.is_set():
            self.stop_saver.set()
            try:
                self.flush(force=True)
            except Exception:
                pass

    def migrate(self) -> None:
        """Add columns introduced after a database was created (older installs keep their data)."""
        added = [("truck_jobs", "urgent", "INTEGER NOT NULL DEFAULT 0"),
                 ("audit", "hash", "TEXT"),
                 ("participants", "lang", "TEXT"),            # language of the farmer's last message (tet/en)
                 ("lots", "stated_grade", "TEXT"),            # grade the farmer stated in the offer (coffee)
                 ("lots", "photo_grade", "TEXT"),             # first-look grade from the photo grader
                 ("lots", "photo_conf", "REAL"),
                 ("lots", "photo_file", "TEXT"),
                 ("demand", "grade", "TEXT"),                 # A | B | C | any (demand survey)
                 ("demand", "text", "TEXT"),
                 ("auctions", "plan", "TEXT"),
                 ("participants", "farmer_code", "TEXT"),     # personal selling code, e.g. D-4721
                 ("participants", "crops", "TEXT"),
                 ("participants", "address", "TEXT"),
                 ("participants", "verified", "INTEGER NOT NULL DEFAULT 1"),   # 0 = registered by SMS, not yet checked
                 ("participants", "subscription_until", "TEXT"),
                 ("auctions", "opens_at", "TEXT"),
                 ("lots", "photo_hash", "TEXT"),               # exact fingerprint: catches one photo reused for many lots
                 ("lots", "photo_probs", "TEXT"),              # the grader's evidence (json): grade probabilities and checks
                 ("messages", "media", "TEXT"),                # a photo a farmer sent: file name in the photos folder
                 ("approvals", "evidence", "TEXT"),
                 ("lots", "carried_from", "TEXT"),             # an unsold lot moved to the next pool (once)            # what a task rests on (json): rows the operator can open
                 ("auctions", "approved_by", "TEXT"),          # who approved the auction plan
                 ("auctions", "approved_at", "TEXT"),
                 ("weeks", "times", "TEXT"),                   # planned cycle: the time of every step (json)
                 ("weeks", "crop", "TEXT"),
                 ("weeks", "preset", "TEXT"),
                 ("weeks", "series", "TEXT"),
                 ("sessions", "reauth_until", "TEXT"),      # the password was confirmed again until (sensitive functions)
                 ("lots", "unsold_reason", "TEXT"),
                 ("messages", "next_at", "TEXT")]              # an SMS that failed is tried again from (backoff)            # why a lot did not sell in its auction (plain words)
        with self.lock:
            for table, col, decl in added:
                cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            # v3.1: products are named by grade for everyone ('grade-A'), not 'premium-A' (the old reputation pool)
            for table in ("bids", "allocations"):
                self.conn.execute(f"UPDATE {table} SET book='grade-'||substr(book,9) WHERE book LIKE 'premium-%'")
            self.conn.execute("UPDATE lots SET pool='grade' WHERE pool='premium'")
            for col in ("result", "plan"):
                self.conn.execute(f"UPDATE auctions SET {col}=replace({col}, '\"premium-', '\"grade-') "
                                  f"WHERE {col} LIKE '%\"premium-%'")
            # lookups the market makes every tick; without them each one scans the whole season
            have = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for name, table, cols in [("ix_lots_status", "lots", "status"), ("ix_lots_auction", "lots", "auction_id"),
                                      ("ix_lots_farmer", "lots", "farmer_id"), ("ix_lots_week", "lots", "week_id"),
                                      ("ix_lots_code", "lots", "code"), ("ix_settle_lot", "settlements", "lot_id"),
                                      ("ix_settle_farmer", "settlements", "farmer_id"), ("ix_alloc_auction", "allocations", "auction_id"),
                                      ("ix_bids_auction", "bids", "auction_id"), ("ix_ledger_auction", "ledger", "auction_id"),
                                      ("ix_ledger_ref", "ledger", "ref"), ("ix_msg_phone", "messages", "phone"),
                                      ("ix_rep_person", "reputation_events", "participant_id"),
                                      ("ix_appr_status", "approvals", "status, action"), ("ix_people_phone", "participants", "phone")]:
                if table in have:
                    tcols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                    if all(c.strip() in tcols for c in cols.split(",")):
                        self.conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({cols})")

    def x(self, sql: str, args: tuple | list = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    def many(self, sql: str, rows: list) -> None:
        if rows:
            with self.lock:
                if self.conn.in_transaction:
                    self.conn.executemany(sql, rows)
                else:
                    self.conn.execute("BEGIN")                 # one commit for the batch, not one per row
                    try:
                        self.conn.executemany(sql, rows)
                        self.conn.execute("COMMIT")
                    except Exception:
                        self.conn.execute("ROLLBACK")
                        raise

    def q(self, sql: str, args: tuple | list = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list = ()) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def val(self, sql: str, args: tuple | list = ()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return r[0] if r else None

    def flag(self, key: str, default=None):
        r = self.one("SELECT value FROM flags WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def set_flag(self, key: str, value, now: str) -> None:
        self.x("INSERT INTO flags(key,value,updated_at) VALUES(?,?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
               (key, json.dumps(value), now))

    def audit(self, created_at: str, username: str, action: str, detail: str) -> None:
        """Append to the audit log. Each row's hash covers the previous row's hash, so editing or
        deleting any past row breaks the chain (verify_audit finds it)."""
        import hashlib
        with self.lock:
            prev = self.val("SELECT hash FROM audit ORDER BY id DESC LIMIT 1") or "genesis"
            h = hashlib.sha256("|".join([prev, created_at, username, action, detail]).encode()).hexdigest()
            self.x("INSERT INTO audit(created_at,username,action,detail,hash) VALUES(?,?,?,?,?)",
                   (created_at, username, action, detail, h))

    def verify_audit(self) -> dict:
        import hashlib
        prev, n = "genesis", 0
        for r in self.q("SELECT * FROM audit ORDER BY id"):
            if r["hash"] is None:            # rows written before chaining existed
                continue
            h = hashlib.sha256("|".join([prev, r["created_at"], r["username"], r["action"], r["detail"] or ""]).encode()).hexdigest()
            if h != r["hash"]:
                return {"ok": False, "broken_at": r["id"], "checked": n}
            prev, n = h, n + 1
        return {"ok": True, "checked": n, "fingerprint": prev[:12] if n else None}

    def backup(self, dest: str | Path, plain: bool = False) -> None:
        """A copy of the database. On a sealed database the copy is sealed too, unless plain=True (the
        operator's passphrase backup encrypts the plain copy itself and deletes it)."""
        with self.lock:
            if self.key and not plain:
                self._write_sealed(dest, bytes(self.conn.serialize()))
                return
            out = sqlite3.connect(str(dest))
            self.conn.backup(out)
            out.close()
