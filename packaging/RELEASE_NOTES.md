Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**What's new in v3.2.0**
- Faster simulation. The speed shows as ×1 to ×1440; at ×1440 a 3-day cycle runs in about three and a half minutes. Time now moves at a steady rate and the clock never jumps back.
- The simulation waits for you. Running fast, it stops when a decision only you can make comes up (payments, refunds, a buyer who has not prepaid, a low price, a truck over budget, a penalty, a dispute, a collusion check) and goes on by itself once you have dealt with it. Farmers' payouts come as one task per batch.
- Coffee that did not sell is no longer carried into the next pool (before, it showed as "offered" with no SMS about it). It goes back to the farmer, who offers it again so buyers bid on it afresh.
- Every unsold lot says why: no bids for that grade, the pool filled first, or too little left for a whole lot. Farmers get the reason by SMS.
- "Why only this price? Last week was more" gets the facts: Dure compares this price with the farmer's last one and the grade, answers with the numbers, and passes a real fall to you as a call-back.
- New phone app icons: the Dure D in a message bubble. Dure Relay is cherry; Dure Test Phone is navy with an amber dot.
- The GitHub page and documents are reorganised for developers (`docs/`).

**Operator manual:** [Dure-Prototype-Operator-Manual.pdf](https://github.com/Qamar-econ/dure-operator/blob/main/docs/manual/Dure-Prototype-Operator-Manual.pdf).
**How to install:** see [docs/INSTALL.md](https://github.com/Qamar-econ/dure-operator/blob/main/docs/INSTALL.md). Full history: [CHANGELOG.md](https://github.com/Qamar-econ/dure-operator/blob/main/CHANGELOG.md).

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop (Windows 10 or 11, 64-bit; 16 GB of memory recommended, 8 GB minimum; about 6 GB of free disk with the Small AI). It includes the SMS readers, the photo grader and both phone apps.
- `dure-small-ai-2026.11.2.durepack`: the Small AI model pack (about 2 GB, attached separately after the build). Bring it on a USB stick and choose it on Settings, AI.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS). Android 8 or later.
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Android 8 or later.

Built with Llama. This is a development build: Windows may warn that the publisher is unknown because the installer is not code-signed yet. Choose "More info", then "Run anyway".
