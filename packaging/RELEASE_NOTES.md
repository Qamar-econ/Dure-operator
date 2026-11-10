Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**Changes since v0.2.0**
- English only: a Tetum SMS gets a short English-only reply instead of being acted on; virtual farmers write English.
- "2 bags of coffee" is read as 2 sacks (100 kg), not 2 kg.
- Money only leaves escrow when buyers' money is in it (farmer and driver payouts, Dure's fee).
- Allowing a buyer credit is asked once per buyer and deal, not again on every step.
- Fewer false alarms: express deals need at least 300 kg; competition checks skip small and express deals.
- Simulation: you resolve Dure's tasks yourself (practice); replying as a person takes that person over.

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop. It includes the coffee SMS reader, the photo grader and both phone apps.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS).
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Dure can also install it for you from Settings, Phones.
- `SHA256SUMS.txt`: fingerprints. Check them before installing.

Windows may warn that the publisher is unknown, because the installer is not code-signed yet. Choose "More info", then "Run anyway", only if the fingerprint matches.
