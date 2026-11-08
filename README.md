# Dure Market Operator (local edition)

Dure runs a weekly soybean market for smallholder farmers by SMS, on one Windows laptop with
no internet. Two Android phones on USB carry the texts: one number for farmers (sell), one for
buyers and truck drivers (buy). The laptop collects offers, decides when to auction, runs a
sealed-bid auction among buyers, asks every farmer to accept or refuse their price, tenders the
pickup to truck drivers, records the intake check, and tells the operator whom to pay.

Pilot assumptions: Zambia, soybean, English only, weekly cycle (Mon-Wed offers, Thu auction,
Fri pickup, Sat payment). All of it is configurable in `settings.json`.

## Run it

**Windows, easiest:** install Python 3.12 from python.org (tick "Add python.exe to PATH"),
unzip Dure, double-click `run-demo.bat`. The first run installs packages (needs internet once).

**Build Dure.exe on your own Windows laptop:** with Python 3.12 installed, double-click
`build-exe.bat`. It installs the build tools, runs all tests, downloads and verifies adb, and
produces `dist\Dure\Dure.exe` plus `Dure-windows.zip`. The local AI library is installed from
the maintainer's prebuilt Windows wheel, pinned by SHA-256; if it cannot be installed, the build
continues without it (SMS are then read by rules only).


```
python -m pip install -r requirements.txt
python -m dure --demo          # simulated market with 40 virtual farmers, 4 buyers, 6 drivers
python -m dure                 # live market
```

The dashboard opens in its own window (or at http://127.0.0.1:8710). On first start you create
the operator account. In demo mode, use the +1 h / +6 h / +1 day buttons to move time.

The Windows installer is built by `.github/workflows/build-windows.yml` (push a tag `v0.1.0`):
tests, dependency audit, PyInstaller, Inno Setup, and a SHA-256 fingerprint of the installer.

## How decisions are made

| Who | What | Power |
| --- | --- | --- |
| Market engine | deadlines, clearing, pricing, settlement, reputation | deterministic code |
| Rule policy | open the auction, postpone, express auctions, storage advice, reminders | proposes |
| Operator brain (local LLM, optional) | the same decisions, with reasons | proposes; shadow by default |
| Guardrails | check every proposal against the market facts | auto / notify / needs a person / blocked |
| Operator (person) | low prices, transport over cap, penalties, disputes, payments | final say |

The brain starts in **shadow mode**: it only advises and is scored against the rules on the AI
page. Authority can be handed over one action at a time. Money never moves without a person.

## AI models

| Tier | Job | Tested model | Size | Result |
| --- | --- | --- | --- | --- |
| 1 SMS reader | read free-text farmer SMS | Qwen2.5-0.5B-Instruct Q4_K_M | 0.49 GB | held-out set: 93% intents, 96% fields (rules alone 87% / 92%), 0.65 s per message on 2 CPU cores |
| 2 Operator brain | propose market actions | Qwen3-4B Q4_K_M | 2.5 GB | not reliable enough for authority yet; keep in shadow (see `tools/eval_brain.py`) |

Put `.gguf` files in the `models` folder shown on the AI page and choose them there. A model
loads only if its SHA-256 matches `dure/ai/known_models.json` or a hash pasted from the
official download page. To improve the reader: `tools/make_reader_data.py`, then
`tools/finetune_reader.py` on a free GPU, then `tools/eval_reader.py` on the held-out set.

Photo grading is not included yet; photos sent by MMS are not processed. Final grades always
come from the intake check (scale, moisture meter, sieve).

## Security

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
- Data: SQLite in the user's own profile folder (owner-only permissions where supported);
  encrypted backups (scrypt + AES-256-GCM); CSV exports neutralise spreadsheet formulas.
- Build: pinned dependencies, `pip-audit` in CI, adb checksum-verified, `diskcache`
  (PYSEC-2026-2447, unsafe pickle) replaced by an inert stub.

**Remaining risks the software cannot remove:** a stolen, unlocked laptop (turn on BitLocker
and a Windows password); a stolen phone with its SIM (keep phones in a locked box and set a
SIM PIN); SMS itself is not encrypted on the mobile network; farmers' replies carry no PIN (a
spoofed YES only commits that farmer's own lot and the pickup code check stops a wrong pickup;
a spoofed NO can be reversed by the farmer); a local Windows user who keeps failing sign-ins can
lock the dashboard for 15 minutes; the installer and APK are not code-signed until certificates
are bought; the operator brain is a small model and stays advisory.

## Phones (Android relay app)

`android-relay/` is a small Android app (no third-party libraries, Android 11+) that passes SMS
between the SIM and the laptop over USB. Build it with `.github/workflows/build-relay.yml` or
`gradle assembleRelease`, install it on each phone, open it once, then on the laptop:

```
python -m dure pair sell     # farmers' phone plugged in
python -m dure pair buy      # buyers' and drivers' phone plugged in
```

Pairing creates a fresh 48-character secret, hands it to the app, and checks that the app
answers with it before saving. The app serves only on the phone's 127.0.0.1, so it is reachable
over USB (adb port forwarding) and never over Wi-Fi. Replace the debug signing key in
`android-relay/app/build.gradle.kts` with your own release key before the pilot.

## Tests

```
python -m pytest -q          # full simulated weeks, scenario playbook, attack tests
python tools/eval_reader.py data/reader_holdout.jsonl --model <gguf> --sha256 <hash>
python tools/eval_brain.py --model <gguf> --sha256 <hash>
```

## Not built yet

- Photo grading model (photos are not processed; grades come from the intake check).
- Backfill after quality rejections at intake (backfill after farmer NO votes is built).
- Code signing for the Windows installer and the Android app.
