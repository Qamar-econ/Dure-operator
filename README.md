<p align="center">
  <img src="docs/images/dure-icon.png" alt="Dure" width="112">
</p>

<h1 align="center">Dure Market Operator</h1>

<p align="center">
  <b>A cooperative's work, done by text message.</b><br>
  Offline market software for smallholder farmers: pooled sales, sealed-bid auctions, escrow and a Small AI that reads farmers' own words.
</p>

<p align="center">
  <a href="../../releases/latest"><img alt="Release" src="https://img.shields.io/badge/release-v1.0.0-1D3461?style=flat-square"></a>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11%20%C2%B7%20Android%208%2B-1D3461?style=flat-square">
  <img alt="Small AI" src="https://img.shields.io/badge/Small%20AI-v5%20(Llama%203.2%203B)-A8741A?style=flat-square">
  <img alt="Status" src="https://img.shields.io/badge/status-prototype%20%C2%B7%20simulation%20only-6B7280?style=flat-square">
  <img alt="Licence" src="https://img.shields.io/badge/licence-proprietary-6B7280?style=flat-square">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> &middot;
  <a href="#how-it-fits-together">How it works</a> &middot;
  <a href="#documents">Documents</a> &middot;
  <a href="docs/manual/Dure-Prototype-Operator-Manual.pdf">Operator manual (PDF)</a>
</p>

---

Dure runs a coffee market for smallholder farmers by SMS, on one Windows laptop with no internet.
Farmers text an offer in their own words. Dure pools the coffee by grade, runs a sealed-bid auction
among buyers, books a truck, keeps an escrow ledger of buyers' prepayments and hands the operator
only the decisions that need a person (money, prices, penalties, disputes).

This repository is the **prototype operator**: the Windows program, the two Android phone apps and
the tools that train and package its AI. The default market is arabica coffee in Ermera,
Timor-Leste (`coffee-tl`), priced in US dollars; the rules do not depend on the country, and other crops
can be added later as profiles.

> **Built with Llama.** Dure's Small AI is a fine-tune of Llama 3.2 3B ([NOTICE](NOTICE); [Llama 3.2 Community License](licenses/Llama-3.2-Community-License.txt)).
>
> **Status.** Prototype built for the World Bank Small AI for Development hackathon (2026). It has run in
> simulation only, with invented farmers. Read [docs/ROADMAP.md](docs/ROADMAP.md) for what a pilot still needs.

![The Dure dashboard: Overview during the auction, sealed bids closing in 30 minutes, grades A, B and C sold, the turn grid filling](docs/images/dashboard-auction.png)

*The dashboard picture is the simulation with invented farmers and buyers. Other illustrations on this page are from the [operator manual](docs/manual/Dure-Prototype-Operator-Manual.pdf).*

## Quick start

**Windows (users):** download `Dure-Setup-<version>.exe` from
the [latest release](../../releases/latest) (v1.0.0), install, open **Dure** and choose **Simulation** or **Live market**.
Step by step, including the Small AI pack and the phones: **[docs/INSTALL.md](docs/INSTALL.md)**.

**From source (developers):**

```
python -m pip install -r requirements.txt     # Python 3.12
python -m dure --demo --no-window              # simulation in the browser, http://127.0.0.1:8710
python -m dure                                 # live market
python -m pytest -q                            # tests (set DURE_NO_SMALL_AI=1 to skip the 3B model)
```

**Testers:** everything needed is on the [releases page](../../releases/latest): the installer, the two
phone apps and the Small AI pack (`Llama-Dure-small-ai-v5.*.durepack`, about 2 GB; its SHA-256 is in the release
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
highest bid down, in 25 kg units (no buyer takes more than half in the first pass). A Last call then
tops up at each bidder's own bid. Every farmer in the grade gets the same Pool price: the
kilogram-weighted average of the winning bids.

![Worked example: a 450 kg Grade A pool, 275 kg sold in sealed bids and 50 kg more at the Last call, gives a Pool price of $3.35/kg](docs/images/auction.png)

**Whose coffee sells first.** Buyers rarely take the whole pool, so Dure decides in what order farmers
sell. Everyone gets a first share before anyone gets a second. Within a turn, newcomers go first, then
proven farmers by lower minimum price, then by record; a record below 60 goes last. Buyers accept up
to 10% more than they bought, and what is left is carried to the next pool.

![Turn 1 of the worked example: ten farmers ordered by group, minimum price and record](docs/images/turns-order.png)

![Turns 1 and 2: each farmer sells 25 kg per turn until the 325 kg buyers bought is reached](docs/images/turns-shares.png)

**Reputation.** Everyone starts at 50. A delivery as promised adds 3 for a farmer, a no-show costs 10,
and a grade mismatch costs 8. A record of 70 gives fixed-order access; below 60 a farmer waits at the
back of each turn, but is never shut out. Every change is listed with its reason on the person's page.

![A farmer's record over fifteen cycles, with a no-show and a mismatch](docs/images/reputation.png)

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
| [Operator manual (PDF)](docs/manual/Dure-Prototype-Operator-Manual.pdf) | how to run the market, screen by screen (46 pages) |
| [docs/INSTALL.md](docs/INSTALL.md) | installing, phones, getting the market ready, updating |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data flow, how decisions are made |
| [docs/MARKET.md](docs/MARKET.md) | the market cycle and auction rules, as the code runs them |
| [docs/SIMULATION.md](docs/SIMULATION.md) | the simulator, speeds, stopping for tasks, the Test Phone |
| [docs/AI.md](docs/AI.md) | every model, what it does, how it was measured, model packs (Small AI v5) |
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

Proprietary, all rights reserved: no use, copying, or redistribution without written permission. Evaluation and non-commercial pilot review by prospective partners are welcomed—please reach out to discuss collaboration.
See [LICENSE](LICENSE). Built with Llama (Llama 3.2 Community License); font and KaTeX licences
are in `dure/web/static/`.
