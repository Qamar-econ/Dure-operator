Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**Dure v1.0.0, the first release.** The development builds before it (0.1.0 to 3.2.1, November 2026) are withdrawn; this one replaces them all. Install it over an older one and your market data stays.

**What Dure does**
- **Everyone talks to Dure in plain words.** Farmers, buyers and drivers write as they would to a person. Dure's own Small AI (a fine-tuned Llama 3.2 3B, offline) reads the meaning, rules check it, and every answer is checked before it is sent. Questions that belong to the Dure officer are handed over word for word.
- **One open auction pool per grade (A, B, C).** Buyers bid sealed; farmers' minimum prices are standing orders; the last call tops up at each bidder's own bid. Buyers with a good record can place fixed orders. Coffee that did not sell goes back to the farmer with the reason, by SMS.
- **Dure Mind watches the market** and acts alone only on low-risk steps it is sure about. Money, doubt and anything new come to you with reasons; a language model never executes an action.
- **Overview, Plan, Deals, Money, Price, Registry, Data.** The Overview follows the cycle; "Nothing planned" comes first between cycles. Plan lays out future cycles by day and hour (with .ics export). The Price tab shows how the fair price is worked out, and economists can change the formula. Every list sorts: click a heading.
- **Escrow and payments.** Money leaves escrow only when buyers' money is in it; farmers are paid after the intake check, drivers after delivery. Only buyers pay a fee.
- **Practice and live side by side.** The simulation (smallholder volumes, harvest-season supply) skips weekends and quiet nights and waits for decisions only you can make; switch to the live market at any time.
- **Call a farmer back.** A phone button in the SMS pane and on the alert: the relay phone dials, you talk on it.
- **Careful by design.** Farmers' names, phone numbers and messages are encrypted on disk; sensitive functions ask for the password again; SMS that try to instruct Dure are ignored. One Dure runs at a time. Alerts and Live messages sit in the Overview, or as a side panel from any page.
- **Model packs need no key.** A pack is an ordinary zip: anyone can open it, read its manifest and check the SHA-256 listed on this page.

**Operator manual:** [Dure-Prototype-Operator-Manual.pdf](https://github.com/Qamar-econ/dure-operator/blob/main/docs/manual/Dure-Prototype-Operator-Manual.pdf).
**How to install:** see [docs/INSTALL.md](https://github.com/Qamar-econ/dure-operator/blob/main/docs/INSTALL.md). Full history: [CHANGELOG.md](https://github.com/Qamar-econ/dure-operator/blob/main/CHANGELOG.md).

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop (Windows 10 or 11, 64-bit; 16 GB of memory recommended, 8 GB minimum; about 6 GB of free disk with the Small AI). It includes the SMS readers, the photo grader and both phone apps.
- `Llama-Dure-small-ai-v5.2026.12.durepack`: the Small AI model pack (about 2 GB, attached separately after the build). Bring it on a USB stick and choose it on Settings, AI. Its SHA-256 is in the file `Llama-Dure-small-ai-v5.2026.12.durepack.sha256`, attached with it.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS). Android 8 or later.
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Android 8 or later.

Built with Llama. This is a development build: Windows may warn that the publisher is unknown because the installer is not code-signed yet. Choose "More info", then "Run anyway".
