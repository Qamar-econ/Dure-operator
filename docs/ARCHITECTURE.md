# Architecture

Dure is one Python process on the market laptop. It runs two markets side by side: the **live
market** (real phones, the computer's clock) and the **simulation** (virtual people, a simulated
clock). Switching between them in the dashboard is instant; the live market never stops.

## Process and threads

| Piece | File | Job |
| --- | --- | --- |
| Entry point | `dure/__main__.py` | parses options, loads settings, starts both markets and the window |
| Hub | `dure/hub.py` | prepares the simulation in the background (five past weeks) and switches modes |
| Runtime | `dure/app.py` | `build()` wires one market: database, clock, SMS gateway, readers, operator |
| Live loop | `app.Loop` | runs `Runtime.step()` every 10 s (`--interval`), and keeps a daily copy of the database in `snapshots/` |
| Simulation runner | `web/api2.py` `run_sim` | moves simulated time at the chosen speed, see [SIMULATION.md](SIMULATION.md) |
| Web server | `dure/web/server.py`, `api2.py`, `api3.py` | FastAPI on 127.0.0.1; the dashboard is static files in `web/static/` |

`Runtime.step()` is the heartbeat: pump the SMS gateway, read new messages, move the market through
its deadlines, let the operator policy propose actions, send queued replies.

## Modules

| Module | What it owns |
| --- | --- |
| `market.py` | the market engine: offers, pools, auctions, allocation, votes, pickup, settlement, reputation, alerts |
| `planning.py` | cycles: presets (3 days, 1 week, 2 weeks), the plan check, step times |
| `talk.py` | answers to questions and complaints, written from the market's own numbers |
| `messages.py` | farmer-facing SMS texts (English; Tetum kept for later) |
| `ai/understand.py` | reading a message: rules, then the intent model, then the Small AI |
| `ai/coffee_rules.py`, `ai/reader.py`, `ai/buyer_reader.py` | numbers and exact replies (kg, sacks, prices, YES/NO) |
| `ai/photo_grader.py` | first-look grade from a farmer's photo (advisory) |
| `ai/packs.py` | signed model packs: verify, self-test, install, roll back |
| `pricing.py`, `price_engine.py`, `price_formula.py` | the fair price baseline and the editable formula |
| `operator.py`, `guardrails.py`, `brain.py` | the operator policy, the guardrails every proposal passes, Dure Mind |
| `dispatch.py` | truck tender, routing, pickup lists |
| `ledger.py` | escrow ledger: buyers' prepayments, invoices, payouts (records only) |
| `sim.py` | the simulator: virtual farmers, buyers, drivers and an inspector |
| `sms/gateway.py` | `SimGateway` (in memory) and `RelayGateway` (Dure Relay over adb) |
| `db.py` | SQLite schema and migrations (`DB.migrate` adds columns to older databases) |
| `security.py`, `net.py` | passwords, sessions, the network allowlist |

## A message, end to end

1. A farmer texts the sell number. Dure Relay hands the SMS to Dure over USB (`RelayGateway`).
2. `Market` stores it (`messages`, direction `in`) and asks `Understander.read()` what it means:
   rules first (amounts, prices, YES/NO), then the intent model, then the Small AI.
   Instructions inside an SMS are ignored; every value must appear in the text.
3. The engine acts on the meaning (a new offer, a change, a vote, a question) and writes the reply
   from the database. The reply is queued (`messages`, direction `out`) and sent within the
   per-minute limit.
4. The dashboard shows both sides of the conversation, with how each message was read.

## How decisions are made

| Who | Decides | Power |
| --- | --- | --- |
| Market engine | deadlines, clearing, pool prices, settlement, reputation | deterministic code |
| Rule policy (`operator.py`) | open the auction, reminders, storage advice | proposes |
| Dure Mind (`brain.py`) | checks plans and auction plans, flags oddities | proposes, asks first for action types the operator keeps refusing |
| Guardrails (`guardrails.py`) | every proposal from any source | auto, notify, needs a person, or blocked |
| Operator (a person) | money, prices below the minimum, penalties, disputes, trucks over budget | final say |

Operator tasks live in the `approvals` table and show as **Alerts** on Overview. Each records who
decided and when in the audit log, which is a SHA-256 hash chain.

## Data

One SQLite file per market: `%LOCALAPPDATA%\Dure\live\dure.db` and `...\Dure\demo\demo.db`
(`~/.local/share/Dure` elsewhere; change with `--data-dir`). Photos sit next to the database.
Settings are `settings.json` in the same folder.
