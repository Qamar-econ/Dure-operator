Dure Market Operator for Windows, with its AI built in (offline). SMS in and out are English only for now.

**What's new in v3.1.0**
- A new auction that sells more of what farmers bring. Every farmer's coffee goes into one open pool per grade (A, B, C); a mixed lot is used only for grades too small for their own pool. Buyers place one sealed bid and pay the price they bid; coffee goes to the highest prices first, with no buyer taking more than half of a pool in the first pass. Whatever is left is offered at a fixed price in a last call (`take 100 B`). Farmers of a pool all get its average price: same grade, same pay. In the simulation 85-92% of the coffee now sells (about 51% before).
- Fixed orders. A buyer with reputation 70 or more can take the same grade every cycle at the fair price plus a premium (0-15%). You approve each one. Farmers with a good record fill them first, and a fifth is kept for farmers new to Dure. An exception for a newer buyer needs a written reason.
- Dure Mind flags sealed bids that bunch at the opening price, and the price forecast follows the new rules.
- Plain, shorter SMS to farmers, with clear line breaks. Farmers are always asked for a photo, with one reminder; without the grader the photo is kept for the inspector.
- Overview and Deals show the bids as a staircase per grade (height is the price, width the kg, with the minimum price), the deal as one ring per product, and fixed orders in the Registry. Reputation shows in the Lots table.
- Windows: no blank window flashes while a phone is plugged in; Quit now really ends Dure. New app icon, also on both phone apps.

**What's new in v3.0.0**
- Everyone talks to Dure in plain words. Farmers, buyers and drivers write as they would to a person, with no codes or commands. Dure answers from this market's own numbers (prices, the pool, pickup, payments, weather), gives practical drying and storage advice, and declines anything off-topic. Complaints go to you as a follow-up.
- Small AI. Dure's own fine-tuned Llama 3.2 3B reads the meaning of every message, offline, with the rules and Dure's intent model as checks. On fresh test messages Dure read 95% completely right (75% without it). It comes as a separate model pack: choose the file on Settings, AI. Without it, Dure works as before.
- Price formula. Settings, Price formula shows how the fair price is worked out as a formula, built from Dure's own data. Economists can change it and its weights, see what it would have done in past weeks, and apply it with a reason.
- Buyers who have not prepaid: the alert now offers Allow on credit, Remind by SMS (one reminder every six hours at most) or Drop buyer, and it clears itself once the money arrives. Small differences from checked weights are settled on the final invoice instead of raising an alert.
- Sensitive functions (the price formula, AI models, payments, operators, backups) ask for the password again.
- Plan tab. Lay out future cycles: pick the crop (coffee today, others shown for later), a length (1 week, 2 weeks, 3 days) and a start date, then move any step. Dure Mind checks the plan (order of steps, clashes, harvest season, who is registered, rain) before you lock it in. Locked cycles run by themselves; you can change or cancel one until its offers open.
- Overview follows the cycle: offers coming in, the auction plan to review, live bids, buyers confirming, farmers deciding, trucks, payments. One screen, with phone-style widgets and a briefing written from the same numbers.
- Price tab. Dure's baseline per grade is worked out in the open (market level, buyers' answers, supply and demand), with candles from past auctions. The auction sets the real price.
- Registry. Sort any column, quick filters (selling now, unpaid, reputation falling, quiet farmers), CSV export, and a 6-week reputation trend. A farmer's page shows every reputation change and why it happened.
- Calendar like Google Calendar, and the Plan tab shows a cycle by day and hour, with export (.ics) and "Add to Google Calendar".
- Photos: farmers' photos and the grade evidence are shown with each offer.
- Simulation and live market run side by side: switching is instant. The simulation (60 virtual farmers, 10 buyers and 6 truck drivers) prepares five weeks of history and then starts by asking you to plan the week's auction.
- Tray icon with an alerts badge and quick actions.
- Safer by design: SMS that try to give Dure instructions are ignored, prices outside a plausible range are never recorded, pickup lists carry no farmer names, and money and price decisions always come to a person.

**Files**
- `Dure-Setup-*.exe`: the program for the market laptop (Windows 10 or 11, 64-bit; 16 GB of memory recommended, 8 GB minimum; about 6 GB of free disk with the Small AI). It includes the SMS readers, the photo grader and both phone apps.
- `dure-small-ai-2026.11.2.durepack`: the Small AI model pack (about 2 GB). Bring it on a USB stick and choose it on Settings, AI.
- `DureRelay.apk`: for the two market phones with SIM cards (real SMS). Android 8 or later. Dure Relay and the Test Phone now wear Dure's colours and icon.
- `DureTestPhone.apk`: for practice with the simulation. No SIM, no internet, USB cable only. Android 8 or later.

Built with Llama. This is a development build: Windows may warn that the publisher is unknown because the installer is not code-signed yet. Choose "More info", then "Run anyway".
