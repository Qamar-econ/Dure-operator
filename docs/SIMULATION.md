# Simulation

Choose **Simulation** on the sign-in screen (or run `python -m dure --demo`). Dure builds a market
of 60 virtual farmers, 10 buyers, 6 truck drivers and an intake inspector, plays five past weeks
so the dashboard has history (about a minute), and then waits for you to plan a cycle.

Every virtual person talks to Dure only by SMS (MMS for photos), through the same code path as a
real phone. What they do follows their own situation: a farmer whose price fell complains, one
whose coffee did not sell may lower the minimum or take it out, a buyer who forgot to prepay pays
after a reminder, a driver bids on a tender. Some get things wrong on purpose (a mistaken
complaint, a price per sack instead of per kg) so the answers can be tested.

## Speed

The speed strip next to the clock shows the multiple of real time:

| Speed | One real minute is | A 3-day cycle takes |
| --- | --- | --- |
| ×1 | one market minute | 3.5 days |
| ×60 | one market hour | about 1.5 hours |
| ×120, ×240 | 2 or 4 market hours | 42 or 21 minutes |
| ×480 | 8 market hours | about 10 minutes |
| ×1440 | one market day | about 3.5 minutes, plus the time you spend on tasks |

Time moves at a steady rate. The market works in steps of 1 minute (×1 to ×60), 5 minutes
(up to ×480) or 15 minutes (×1440); the dashboard clock moves smoothly between steps and never goes
backwards. If the laptop cannot keep up, the clock runs as fast as it can and the speed label's
tooltip says how fast it is really going; the shortfall is dropped, never saved up for a jump.

At ×480 and ×1440 the Small AI reads only the messages the intent model is unsure about (it takes
about two seconds per message on a laptop). At ×240 and slower it reads every message.

## Stopping for tasks

Running faster than ×1, the simulation **stops when a task needs you** and goes on by itself as
soon as it is done. The clock's dot turns amber and a banner names the task. The tasks it stops
for are the decisions only a person makes:

money (pay farmers, pay drivers, refund a buyer, a buyer who has not prepaid), a price below the
minimum, a truck over budget, a quality penalty, a grade dispute, postponing or bringing forward
an auction, an express auction, a check for collusion, a photo sent twice.

It does not stop for a call-back request, a new farmer's registration or the auction plan (which
runs within your limits at its deadline). The **Stops for tasks** button next to the speed turns
this off, so the simulation runs straight through and tasks wait in Alerts.

## The Test Phone

To play a person yourself, plug any Android phone into the laptop (USB debugging on) and press
**Connect test phone** on Settings, Phones. Dure installs the **Dure Test Phone** app if it is
missing and pairs it. Choose any virtual farmer, buyer or driver and text Dure as in a normal
Messages app. While you play a person, the simulation stops answering for them. You can also reply
as a person from their page in the dashboard (**Reply as … (test)**).

## Running a simulation from code

```python
from pathlib import Path
from dure.config import Settings
from dure.sim import Simulator
coffee = Settings.load(Path("scratch/settings.json"), "coffee-tl")   # Settings() alone is the soybean profile
s = Simulator(seed=7, settings=coffee)   # in memory; the app adds history_weeks=5, plan_first=True
s.run_week()                              # operator=True: a simulated operator approves tasks
```

`tests/test_market.py` plays full weeks this way. `Simulator.step(minutes, operator=False)` is what
the app calls, leaving every decision to the person at the dashboard.
