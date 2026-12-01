Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**What's new in v3.2.1**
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
- `dure-small-ai-v5.2026.12.durepack`: the Small AI model pack (about 2 GB, attached separately after the build). Bring it on a USB stick and choose it on Settings, AI. SHA-256: `01de8f510751097a2db46bcda14626d5a2ba4680d4d3200aa115e33950be038d`.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS). Android 8 or later.
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Android 8 or later.

Built with Llama. This is a development build: Windows may warn that the publisher is unknown because the installer is not code-signed yet. Choose "More info", then "Run anyway".
