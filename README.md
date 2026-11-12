# Dure Market Operator (local edition)

Dure runs a weekly coffee market for smallholder farmers in Ermera, Timor-Leste, by SMS, on one
Windows laptop with no internet. Two Android phones on USB carry the texts: one number for farmers
(sell), one for buyers and truck drivers (buy). Farmers text offers in English (Tetum reading is built in but switched off for now), with a
photo if they like; buyers answer a demand survey and bid; Dure splits the coffee into products by
grade, runs the auctions, books trucks, holds buyers' prepayments in an escrow ledger and hands the
operator only the decisions that need a person.

The coffee-tl profile is the default (`--profile soy-zm` keeps the original Zambian soybean market).

## Run it

Install `Dure-Setup-<version>.exe` from the Releases page. It contains the program, the AI models
(signed model pack) and both phone apps. Open **Dure**; on the sign-in screen choose
**Simulation** (virtual farmers, buyers and drivers, time runs fast) or **Live market**.

From source:

```
python -m pip install -r requirements.txt
python -m dure --demo          # simulation: 40 farmers, 10 buyers, 6 drivers, three past weeks
python -m dure                 # live market
```

The Windows installer is built by `.github/workflows/build-windows.yml` (Actions, "Run workflow",
optional version `v0.2.0`): tests, dependency audit, PyInstaller, the window check, the model pack
(signature, fingerprint and self-test), both APKs, Inno Setup, and SHA-256 fingerprints.

## Phone apps

| App | For | How it connects |
| --- | --- | --- |
| Dure Relay (`android-relay/`) | the two market phones with SIM cards | real SMS and MMS photos; `adb forward` over USB |
| Dure Test Phone (`android-testphone/`) | practising with the simulation | no SIM, no internet; `adb reverse` over USB |

Both are plain Android apps (Android 11+, no third-party libraries).

- **Relay:** install, open once, then double-click *Pair sell phone* / *Pair buy phone* in the Start
  menu (`python -m dure pair sell|buy`). Pairing hands the app a fresh 48-character secret and
  checks it before saving. The app shows its status, which SIM it uses, and counts of texts and photos.
- **Test Phone:** in Simulation, open Settings, Phones and press *Connect test phone* with any Android
  phone plugged in (USB debugging on). Dure installs the app if it is missing and pairs it. On the
  phone, choose who you are (any virtual farmer, buyer or driver) and text Dure as in the phone's own
  Messages app; farmers can attach a photo. While you play a person, the simulation stops answering
  for them. The app can reach only 127.0.0.1 and refuses to work with a Live market.

CI signs both APKs with Dure's key when the repository secrets `DURE_KEYSTORE_B64` and
`DURE_KEYSTORE_PASS` exist; otherwise with a throwaway debug key (then each new APK must be
installed after uninstalling the old one).

## AI models

| Job | Model | Result |
| --- | --- | --- |
| Farmer offers (EN/TET) | coffee rules engine v2.1 + reader v3 (Qwen2.5-0.5B, Dure LoRA v3, Q8_0) | held-out test 6: 54/64 with rules (rules alone 50/64) |
| Buyer demand answers | buyer rules + reader v3 | held-out set of 20: model alone 19/20, with rules 20/20* |
| Coffee photo grade | CLIP ViT-B/32 int8 ONNX + Dure heads v3, 6 views | advisory: final grades come from the intake check |
| Fair price | `dure/pricing.py` (reference price, grade spreads, recent clearings) | shown with its working |

*The buyer rules were corrected after seeing two of those 20 messages, so the rules figure is no
longer a clean held-out score; the model-alone figure is.

Models are delivered as **signed model packs** (`.durepack`): an Ed25519-signed manifest, a
SHA-256 for every file and the pack's own checks (farmer and buyer texts, sample photos). To
update the AI without reinstalling, copy a new pack into the folder shown on Settings, AI and
press Install: Dure checks the signature, the fingerprints and the self-test before switching,
and keeps the old pack for rollback. Build a pack with `tools/make_pack.py` (needs the private
key); the Windows build bundles the pack on the `models` branch (Git LFS) with `tools/bundle_pack.py`.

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
  The test phone needs its own 48-character secret, works only in Simulation, may contact only
  127.0.0.1 (network security config) and asks for no SMS, contacts or storage permissions.
- Network: off by default. When allowed, Dure may contact only the weather service and a
  configured mobile-money host over HTTPS; every other connection is blocked inside the program.
- Model packs: Ed25519 signature, per-file SHA-256, self-test before use, rollback.
- Data: SQLite in the user's own profile folder (owner-only permissions where supported);
  encrypted backups (scrypt + AES-256-GCM); CSV exports neutralise spreadsheet formulas.
- Build: pinned dependencies, `pip-audit` in CI, adb checksum-verified, `diskcache`
  (PYSEC-2026-2447, unsafe pickle) replaced by an inert stub.

**Remaining risks the software cannot remove:** a stolen, unlocked laptop (turn on BitLocker
and a Windows password); a stolen phone with its SIM (keep phones in a locked box and set a
SIM PIN); SMS itself is not encrypted on the mobile network; farmers' replies carry no PIN (a
spoofed YES only commits that farmer's own lot and the pickup code check stops a wrong pickup;
a spoofed NO can be reversed by the farmer); a local Windows user who keeps failing sign-ins can
lock the dashboard for 15 minutes; the installer is not code-signed until a certificate is bought; the operator brain is a small model and stays advisory.

## Tests

```
python -m pytest -q                                   # simulated weeks, scenarios, attack tests
python tools/eval_coffee_reader.py --model <gguf>     # farmer test 6
BUYER_TEST=buyer_test2.json python tools/buyer/eval_buyer.py --model <gguf>
```

## Not built yet

- Code signing for the Windows installer.
- Payments through a mobile-money API (the escrow ledger and the network allowlist are ready; payouts
  are made by hand and recorded).
