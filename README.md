# Dure Market Operator

Dure runs a coffee market for smallholder farmers by SMS, on one Windows laptop with no internet.
Farmers text an offer in their own words. Dure pools the coffee by grade, runs a sealed-bid auction
among buyers, books a truck, keeps an escrow ledger of buyers' prepayments and hands the operator
only the decisions that need a person (money, prices, penalties, disputes).

This repository is the **prototype operator**: the Windows program, the two Android phone apps and
the tools that train and package its AI. The default market is arabica coffee in Ermera,
Timor-Leste (`coffee-tl`); the original Zambian soybean market is kept as `soy-zm`.

> Status: prototype for the World Bank Small AI for Development hackathon (2026). It has run in
> simulation only. Read [docs/ROADMAP.md](docs/ROADMAP.md) for what a pilot still needs.

## Quick start

**Windows (users):** download `Dure-Setup-<version>.exe` from
[Releases](../../releases), install, open **Dure** and choose **Simulation** or **Live market**.
Step by step, including the Small AI pack and the phones: **[docs/INSTALL.md](docs/INSTALL.md)**.

**From source (developers):**

```
python -m pip install -r requirements.txt     # Python 3.12
python -m dure --demo --no-window              # simulation in the browser, http://127.0.0.1:8710
python -m dure                                 # live market
python -m pytest -q                            # tests (set DURE_NO_SMALL_AI=1 to skip the 3B model)
```

The first start prints a one-time setup link: open it to create the operator account.
The simulation prepares five weeks of history (about a minute) and then asks you to plan a cycle.

## How it fits together

```
farmers' phones ─SMS─┐                         ┌─ Overview · Plan · Deals · Price
buyers, drivers  ─SMS─┤  market phones (USB)    │  Registry · Data · Money · Settings
                      └─ Dure Relay app ──adb──▶ Dure on the laptop (127.0.0.1 only)
                                                 │
                         SMS reading: rules ▸ intent model ▸ Small AI (Llama 3.2 3B)
                         market engine ▸ guardrails ▸ operator tasks
```

| Folder | What is in it |
| --- | --- |
| `dure/` | the program: market engine, SMS reading, simulation, web dashboard |
| `dure/web/` | FastAPI server and the dashboard (plain JS, no build step) |
| `dure/ai/` | readers, intent model, photo grader, model packs |
| `android-relay/` | **Dure Relay**: the market phones with SIM cards (real SMS and MMS) |
| `android-testphone/` | **Dure Test Phone**: play any virtual farmer, buyer or driver in the simulation |
| `packaging/` | PyInstaller spec, Inno Setup script, release notes |
| `tools/` | reader training and evaluation, model pack builder |
| `tests/` | simulated weeks, scenarios, security and attack tests |
| `docs/` | the documents below |

## Documents

| Document | For |
| --- | --- |
| [Operator manual (PDF)](docs/manual/Dure-Prototype-Operator-Manual.pdf) | how to run the market, screen by screen (39 pages) |
| [docs/INSTALL.md](docs/INSTALL.md) | installing, phones, getting the market ready, updating |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data flow, how decisions are made |
| [docs/MARKET.md](docs/MARKET.md) | the market cycle and auction rules, as the code runs them |
| [docs/SIMULATION.md](docs/SIMULATION.md) | the simulator, speeds, stopping for tasks, the Test Phone |
| [docs/AI.md](docs/AI.md) | every model, what it does, how it was measured, model packs |
| [docs/SECURITY.md](docs/SECURITY.md) | protections in place and the risks software cannot remove |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | setup, tests, CI, releases, signing secrets |
| [docs/ROADMAP.md](docs/ROADMAP.md) | deferred work: installer checksums and signing, intake checker app, payments |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each release |

## Principles

- **AI understands, the record answers.** Models read what people mean; every reply is built from
  the market's own data by deterministic code.
- **Money and prices stay with a person.** Payouts, refunds, prices below the minimum and
  penalties always become an operator task.
- **Offline and local.** The dashboard listens on 127.0.0.1 only; the network is off unless the
  operator allows weather and a mobile-money host.

Built with Llama. Font and KaTeX licences are in `dure/web/static/`.
