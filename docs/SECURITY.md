# Security

The owner's rule for this project: no known vulnerability is acceptable. This page lists what is in
place and what software alone cannot remove.

## In place

- Dashboard: listens on 127.0.0.1 only; host and origin checked (blocks DNS rebinding and
  cross-site requests); the first account needs a one-time setup code that only the person who
  started Dure can read; password login (PBKDF2-SHA256, 600k iterations) with per-account
  lockout and a global cap on failed sign-ins; changing a password ends all other sessions;
  session cookie HttpOnly + SameSite=Strict, token stored only as a hash; CSRF token on every
  change; strict Content-Security-Policy; all text rendered as text, never HTML; no API docs.
- Audit: every change is logged with the operator's name in a hash chain, so editing or deleting
  any entry is detected; the dashboard shows an audit fingerprint to copy into a paper logbook
  weekly, which also exposes a full rewrite of the chain.
- SMS: binding commands from buyers and drivers need a personal 6-digit PIN (`#123456`);
  5 wrong PINs lock the number for 24 h and raise an alert; PINs are removed before storage.
  Inspection results are accepted only on the dashboard. Cash reported by a driver counts only
  after the farmer replies RECEIVED. Per-number rate limits, registration flood limits, no
  replies to unknown numbers on the business line (no SMS reflection), control and bidi
  characters stripped, lengths capped. Pickup and sample codes come from a secure random source.
  Every NO reply tells the farmer how to take it back before the vote closes, so a spoofed or
  accidental NO cannot cost a farmer the sale. Raw SMS text is erased after 180 days.
- AI: the farmer's SMS is passed as quoted data; the reader's answer is schema-constrained and
  every value must be stated in the message; the brain never sees SMS text; every proposal goes
  through the guardrails, which enforce market rules for any proposer. Model files are
  fingerprint-checked before loading.
- Phones: the relay app must answer only on the phone's 127.0.0.1 and prove a shared 40+
  character token on every response; adb is called without a shell and with a checked serial.
  The test phone needs its own 48-character secret, works only in Simulation, may contact only
  127.0.0.1 (network security config) and asks for no SMS, contacts or storage permissions.
- Network: off by default. When allowed, Dure may contact only the weather service and a
  configured mobile-money host over HTTPS; every other connection is blocked inside the program.
- Model packs: open format (no signing key); per-file SHA-256 against the manifest, the pack's own SHA-256 published with each release, self-test before use, rollback.
- Data: the live market's database (farmers' names, phones, villages, every SMS) is sealed on disk
  with one AES-256-GCM key (`dure/vault.py`). Dure reads it into memory at start and writes it back
  sealed every few seconds and on exit, so the file, the daily snapshots and a copied folder hold
  nothing readable. The key is made on the first start and, on Windows, protected by the Windows
  account (DPAPI); elsewhere it is a key file with owner-only permissions (`DURE_DB_KEY` supplies
  your own). The dashboard and CSV exports still show the data to a signed-in operator. An older plain
  database is sealed on first start and the readable copy wiped. Passphrase backups (scrypt +
  AES-256-GCM) for taking a copy off the laptop; CSV exports neutralise spreadsheet formulas.
  Not covered: someone signed in to the same Windows account while Dure runs, or a stolen key file
  on a development machine. The simulation's database holds invented people and is not sealed.
- Build: pinned dependencies, `pip-audit` in CI, adb checksum-verified, `diskcache`
  (PYSEC-2026-2447, unsafe pickle) replaced by an inert stub.

## Risks software cannot remove

- A stolen, unlocked laptop: turn on BitLocker and a Windows password.
- A stolen phone with its SIM: keep the market phones in a locked box and set a SIM PIN.
- SMS is not encrypted on the mobile network.
- Farmers' replies carry no PIN. A spoofed YES only commits that farmer's own lot, and the pickup
  code stops a wrong pickup; a spoofed NO can be reversed by the farmer before the deadline.
- A local Windows user who keeps failing sign-ins can lock the dashboard for 15 minutes.
- The installer and the APKs are not release-signed in the prototype; see
  [ROADMAP.md](ROADMAP.md#release-integrity-checksums-and-signing) for the method planned for a pilot.
- Dure Mind and the operator policy are advisory for money: every payment is a person's decision.
