# Installing Dure

The [operator manual](manual/Dure-Prototype-Operator-Manual.pdf) explains every screen.

## What you need

| | Minimum | Recommended |
| --- | --- | --- |
| Laptop | Windows 10 or 11, 64-bit, 4 CPU cores with AVX2 | same |
| Memory | 16 GB | 16 GB or more (the Small AI uses about 3.7 GB) |
| Disk | 6 GB free | 10 GB |
| Phones (live market) | two Android phones (Android 8+), each with a SIM card and a USB cable | phones kept in a locked box, SIM PIN set |
| Phone (practice) | any Android phone with USB debugging, no SIM needed | |

No internet is needed after installation.

## 1. Download

From [Releases](../../releases) take the newest version:

| File | What it is |
| --- | --- |
| `Dure-Setup-<version>.exe` | the program for the laptop (includes the SMS readers, the photo grader and both phone apps) |
| `Llama-Dure-small-ai-v5.<date>.durepack` | the Small AI model pack (about 2 GB), optional but recommended |
| `DureRelay.apk` | for the two market phones with SIM cards |
| `DureTestPhone.apk` | for practising with the simulation |
| `SHA256SUMS.txt` | fingerprints of the files (checking them is optional in the prototype) |

## 2. Install the program

1. Run `Dure-Setup-<version>.exe`. Windows may say the publisher is unknown, because the prototype is
   not code-signed: choose **More info**, then **Run anyway**.
2. Open **Dure** from the Start menu. The first time, it shows a one-time setup link: open it and
   create the operator account (a password of 12 or more characters).
3. Choose **Simulation** to practise, or **Live market** to run the real market. Both run side by
   side; switch at the top right.

## 3. Add the Small AI (recommended)

Copy the `.durepack` file to the laptop (a USB stick is fine). Open **Settings, AI**, choose the file
and press **Install**. Dure checks the fingerprints and a self-test before switching,
and keeps the previous pack so it can roll back. Without it, Dure reads messages with its fast intent
model and rules.

## 4. Connect the market phones (live market)

1. On each phone: turn on **Developer options** and **USB debugging**, install `DureRelay.apk`
   (or let Dure install it), open the app once and allow SMS.
2. Plug the phone into the laptop and accept the "Allow USB debugging" prompt on the phone.
3. In the Start menu run **Pair sell phone** for the farmers' number and **Pair buy phone** for
   buyers and drivers (or Settings, Phones in Dure).
4. Settings, Phones shows both phones as connected. Keep them plugged in and charging.

## 5. Get the market ready

Overview shows a **Getting ready** list until everything is done:

1. Connect the sell and buy phones.
2. Register farmers: one by one, or many at once from a CSV list (name, phone, village) under
   Registry, Farmers, **Register a farmer**.
3. Add at least two buyers and one truck driver (each gets a PIN to give in person).
4. Enter this week's reference price (Settings, Prices).
5. Make a first encrypted backup (Settings, Safety). Dure also keeps a daily copy of its database
   for seven days. The database is encrypted on disk with a key kept by your Windows account; a
   backup made with a passphrase is the copy to take off the laptop.
6. Plan the first cycle on the **Plan** page.

## Practise with the simulation

Choose **Simulation**. Dure prepares five past weeks (about a minute), then asks you to plan a cycle.
Use the speed buttons by the clock (×1 to ×1440; a 3-day cycle takes about 3.5 minutes at ×1440, plus the time you spend on tasks). The
simulation stops by itself when a decision needs you and carries on when you have made it.

To text Dure as a farmer, buyer or driver yourself: plug in any Android phone and press **Connect test
phone** on Settings, Phones. See [SIMULATION.md](SIMULATION.md).

## Updating

Install the new `Dure-Setup` over the old one; data and accounts are kept. Phone apps install over
the old version when they are signed with the same key (see [ROADMAP.md](ROADMAP.md)); otherwise
uninstall the old app first.

## Where the data is

`%LOCALAPPDATA%\Dure\` holds the live market (`live\dure.db`), the simulation (`demo\`), photos,
daily copies (`live\snapshots\`) and settings. Back it up with **Settings, Safety**, not by copying
the folder while Dure runs.

## From source (developers)

```
python -m pip install -r requirements.txt     # Python 3.12
python -m dure --demo --no-window              # simulation, http://127.0.0.1:8710
python -m dure                                 # live market
```

See [DEVELOPMENT.md](DEVELOPMENT.md).
