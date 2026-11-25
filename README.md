# Dure Market Operator

Dure runs a coffee market for smallholder farmers by SMS, on one Windows laptop with no internet.
Farmers text an offer in their own words. Dure pools the coffee by grade, runs a sealed-bid auction
among buyers, books a truck, keeps an escrow ledger of buyers' prepayments and hands the operator
only the decisions that need a person (money, prices, penalties, disputes).

This repository is the **prototype operator**: the Windows program, the two Android phone apps and
the tools that train and package its AI. The default market is arabica coffee in Ermera,
Timor-Leste (`coffee-tl`), priced in US dollars. Other crops can be added later as profiles.

> Status: prototype for the World Bank Small AI for Development hackathon (2026). It has run in
> simulation only. Read [docs/ROADMAP.md](docs/ROADMAP.md) for what a pilot still needs.

![The Dure dashboard: Overview during the auction-plan review](docs/images/dashboard.png)

*Illustrations on this page are from the [operator manual](docs/manual/Dure-Prototype-Operator-Manual.pdf).*

## Quick start

**Windows (users):** download `Dure-Setup-<version>.exe` from
the [latest release](../../releases/latest) (v3.2.1), install, open **Dure** and choose **Simulation** or **Live market**.
Step by step, including the Small AI pack and the phones: **[docs/INSTALL.md](docs/INSTALL.md)**.

**From source (developers):**

```
python -m pip install -r requirements.txt     # Python 3.12
python -m dure --demo --no-window              # simulation in the browser, http://127.0.0.1:8710
python -m dure                                 # live market
python -m pytest -q                            # tests (set DURE_NO_SMALL_AI=1 to skip the 3B model)
```

**Testers:** everything needed is on the [releases page](../../releases/latest): the installer, the two
phone apps and the Small AI pack (`dure-small-ai-*.durepack`, about 2 GB; its SHA-256 is in the release
notes). Nothing is signed or locked during the test period. Download, check the SHA-256, install, and
choose the pack on Settings, AI. The live market's database is encrypted on disk
([docs/SECURITY.md](docs/SECURITY.md)); the simulation holds only invented people.

The first start prints a one-time setup link: open it to create the operator account.
The simulation prepares five weeks of history (about a minute) and then asks you to plan a cycle.

## How it fits together

**One laptop, two phones.** The market laptop needs no internet. Two Android phones running
Dure Relay connect to it by USB cable: the sell phone (SIM 1) for farmers, the buy phone (SIM 2)
for buyers and truck drivers. Everyone else just sends ordinary SMS.

![The market office: a laptop running Dure with the sell phone and the buy phone on USB cables](docs/images/market-setup.png)

**One cycle, from plan to payment.** Each cycle sells one round of pooled coffee. Dure keeps the
calendar, pools, bids and ledger on the laptop and does the routine work; the operator approves
the plan, new farmers, prices below the minimum and every payout. Rules: [docs/MARKET.md](docs/MARKET.md).

![The eight steps of a cycle: plan, offers, review, auction, farmers decide, truck, pickup, paid](docs/images/cycle.png)

**The auction and the fair price.** Buyers send one sealed bid each. Dure fills the pool from the
highest bid down (no buyer takes more than half in the first pass), and every farmer in the grade
gets the same Pool price: the kilogram-weighted average of the winning bids.

![Worked example: a 1,000 kg Grade A pool filled by four buyers gives a Pool price of $3.35/kg](docs/images/auction.png)

**How Dure reads a message.** Farmers write in their own words. Four local steps turn an SMS into
an understood request in about three seconds; the reply itself is always built from the market's
records, never written by a model. Models and measurements: [docs/AI.md](docs/AI.md).

![A farmer's SMS conversation next to the four steps: rules engine, intent model, Small AI, safety check](docs/images/reading-a-message.png)

![Inside the AI: intake, understanding and control, with the Small AI training figures](docs/images/inside-the-ai.png)

**Who decides what.** Money, prices and people's reputations wait for the operator; some steps
go ahead on time unless the operator steps in; routine work runs by itself. Every operator action
is written to a hash-chained audit log. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Three columns: waits for your approval, proceeds under your rules unless you intervene, done automatically](docs/images/who-decides.png)

### Code layout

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
| `data/` | reader training, evaluation and held-out test messages (JSONL) |
| `.github/workflows/` | CI: Android apps, Windows installer, reader training and evaluation, model pack attach |
| `run-demo.bat`, `build-exe.bat` | Windows shortcuts for developers: run the simulation from source; build `Dure.exe` locally |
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
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | setup, tests, CI, releases |
| [docs/ROADMAP.md](docs/ROADMAP.md) | deferred work: installer checksums, code signing, intake checker app, payments |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each release |

## Principles

- **AI understands, the record answers.** Models read what people mean; every reply is built from
  the market's own data by deterministic code.
- **Money and prices stay with a person.** Payouts, refunds, prices below the minimum and
  penalties always become an operator task.
- **Offline and local.** The dashboard listens on 127.0.0.1 only; the network is off unless the
  operator allows weather and a mobile-money host.

## Licence

Proprietary, all rights reserved: no use, copying or redistribution without written permission.
See [LICENSE](LICENSE). Built with Llama (Llama 3.2 Community License); font and KaTeX licences
are in `dure/web/static/`.
