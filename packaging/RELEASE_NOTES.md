Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**What's new in v3.2.2**
- **Overview between cycles.** At the first start, and once a deal is sealed and paid, the picture of the last auction is gone: "Nothing planned" comes first, with "Last cycle" beside it.
- **Every list sorts.** Click a heading to sort up, again to sort down, a third time for the original order. Dure remembers the choice for each list.
- **Coffee offered this cycle.** The chart draws the total and grades A, B and C as separate lines, in the grade colours. The "carried over" note sits below its dot and no longer collides with the lines.

**What was new in v3.2.1 (re-released 1 December)**
- **One Dure at a time.** Starting Dure twice no longer opens two windows and two tray icons: the second start brings the first to the front. A second window or browser tab says "Dure is already open" and offers to take over.
- **Start on the Overview.** With the last cycle closed and nothing planned, Dure opens on "Plan the next cycle".
- **Alerts and Live messages inside the Overview** again, as before 3.2.1. On other pages a slim handle at the screen edge opens them as a side panel.
- **Calling a farmer.** A phone button in the SMS pane, and Send SMS and Call on the "Call a farmer back" alert. With a relay phone connected the phone dials; the operator talks on it. This needs the new `DureRelay.apk` and its Phone permission.
- **The person window closes with an X** at the top, no longer overlapping the SMS header.
- **The simulation skips weekends and the quiet night** (21:00 to 05:45) in one jump, and stops before anything that is due.
- **Windows notifications and the tray show the new icon.**
- **The simulation no longer has empty weeks.** A settings file saved by an older version could keep an old 5,000 kg minimum auction size, so a small coffee week was postponed and its coffee piled up in the next one (a pool that started with thousands of kg carried over). The market rules now always come from the crop profile; your phones, security, AI and network choices are kept. If you had changed the market limits yourself in Settings, set them again once.
- **Dollars and coffee everywhere.** Prices with an old currency sign and an auction of another crop came from an old settings file. They now read in US dollars and coffee.
- **Restart the simulation.** Settings, General, Simulation: "Reset and run the simulation again" clears the practice market and plays five new weeks. You stay signed in; the live market is not touched.
- **Bidding view.** While buyers bid, the turn grid (Overview) and the turn rings (Deals) fill in as bids arrive, as if bidding closed now. The separate bid chart is gone; the Bid board stays.
- **Alerts keep their place.** The Alerts panel no longer jumps back to the top when it updates, and keeps the height you gave it. The Alerts and Messages tabs of the Inbox are icons.
- **Dark mode.** The calendar's events are readable again, and low-contrast text elsewhere was fixed.
- **Preparing the simulation** no longer shows a time estimate (it was not accurate).
- **Realistic volumes in the simulation.** 100 smallholder farms with harvest-season supply (offers of about 25 to 100 kg, about one tonne a week at the peak) and exporters, traders, roasters and cafés asking for 50 to 340 kg each, a little more than the farms offer. The minimum auction is now 600 kg.
- **Faster simulation start.** Preparing the practice market takes about half as long.
- **Desktop icon.** The installer makes Windows redraw icons, so the new Dure icon replaces the old red one on the desktop shortcut.

**Also in v3.2.1 (first released 25 November)**
- **Better Small AI (v5.1).** It reads farmers' messages in more of their own words, hands questions that belong to the Dure officer over word for word, and words every answer, which Dure checks before sending. On the team's 329 test messages it gets 310 fully right (v4: 294). They are written by the team, not real farmers.
- **Inbox panel.** Alerts and Live messages open from the bell (or key `i`) on every page. Drag it, resize it or snap it to the left or right edge. Each kind of alert has its own icon.
- **Tabs in their own windows.** Drag a tab out (or right-click it) to open it in a second window, for a second monitor. The tab leaves the dashboard and comes back when you close the window. Time and speed stay in the main dashboard.
- **Deals.** Plan review as one flow: move coffee between grade pools with sliders, adjust fixed buyers. Bids and Intake check tables sort by any column.
- **Market.** Weekends are closed. The last call tops up at each bidder's own bid. Clock times such as "at 9" are no longer read as kilograms.
- **Your data is encrypted on disk.** Farmers' names, phone numbers and messages are stored encrypted with a key that stays on your Windows account. You see everything in the dashboard and in CSV exports as before.
- **Model packs need no key.** A pack is an ordinary zip: anyone can open it, read its manifest and check the SHA-256 listed on this page.

**Operator manual:** [Dure-Prototype-Operator-Manual.pdf](https://github.com/Qamar-econ/dure-operator/blob/main/docs/manual/Dure-Prototype-Operator-Manual.pdf).
**How to install:** see [docs/INSTALL.md](https://github.com/Qamar-econ/dure-operator/blob/main/docs/INSTALL.md). Full history: [CHANGELOG.md](https://github.com/Qamar-econ/dure-operator/blob/main/CHANGELOG.md).

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop (Windows 10 or 11, 64-bit; 16 GB of memory recommended, 8 GB minimum; about 6 GB of free disk with the Small AI). It includes the SMS readers, the photo grader and both phone apps.
- `dure-small-ai-v5.2026.12.durepack`: the Small AI model pack (about 2 GB, attached separately after the build). Bring it on a USB stick and choose it on Settings, AI. Its SHA-256 is in the file `dure-small-ai-v5.2026.12.durepack.sha256`, attached with it.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS). Android 8 or later.
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Android 8 or later.

Built with Llama. This is a development build: Windows may warn that the publisher is unknown because the installer is not code-signed yet. Choose "More info", then "Run anyway".
