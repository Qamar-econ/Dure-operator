Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**Changes since v0.2.1**
- Dure Mind: watches the market, acts alone only on low-risk steps it is sure about, and hands money, doubt and anything new to you with its reasons. Important decisions are never automated; a language model never executes actions.
- Auction plan review: after the pool closes, Dure Mind drafts the products and opening prices from each buyer's learned bidding and a simulated auction (forecast error about 5-6% of the price in backtests, against 8-11% for the rules alone). Adjust kg and prices with sliders and approve; if nobody does by Thursday 08:00, bidding opens with the plan.
- Selling is simpler: a farmer's minimum price is a standing order. If the auction price meets it, the lot is sold without another text (NO withdraws it while answers are open). Plain English works better ("6 bags, at least 3 dollars a kilo", "make it 8 bags").
- Buyers: delivery within plus or minus 10%, paid by the kg delivered and checked; friendlier replies.
- Registry like the website demo: Brief first (numbers, price chart, village heatmap, checked findings, questions for experts), Field signals sheet, workbook download (.xlsx). Sheets stay white in dark mode.
- Watch for the same photo sent by different farmers, and for photos that keep looking better than the hand check.
- New look: coffee-bean icon, real Dure wordmark, light theme by default (dark in Settings), week agenda, pool rings, stat tiles with charts, responsive window, smooth simulation clock.
- Dure stays in the system tray when the window is closed, and only one copy runs.
- Faster with a season of data: database indexes and lighter background work (about 2.5x faster per simulated week at 400 farmers).

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop. It includes the coffee SMS reader, the photo grader and both phone apps.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS).
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Dure can also install it for you from Settings, Phones.
- `SHA256SUMS.txt`: fingerprints. Check them before installing.

Windows may warn that the publisher is unknown, because the installer is not code-signed yet. Choose "More info", then "Run anyway", only if the fingerprint matches.
