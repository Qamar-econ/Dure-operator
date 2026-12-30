# Changelog

Release pages carry the operator-facing notes (`packaging/RELEASE_NOTES.md`). This file keeps the
history for developers.

## Unreleased
- Replies come from Dure's own texts again (12/30, after the v9 test: a third of the Small AI's free answers that passed
  every check were still wrong, some the opposite of a rule card). `ai.converse` and `ai.phrase_answers` are off.
- Assembled answers (`dure/ai/answers.py`): an SMS with several questions gets one SMS with each answer, from talk.py
  and the rule cards (now with a "you" sentence each), with a short first line for a worry or a complaint. The Small
  AI only picks which answers (from v10, trained on this list); until then rules and the reader's topic pick. A part
  no answer covers goes to the officer.
- Officer drafts (`ai.drafts`): a question that goes to the officer gets a Small AI draft, written in its own thread
  and checked like an answer; the task becomes "Check Dure's answer" (send, fix, or reply yourself). Nothing the model
  writes reaches a farmer unread.
- An action and a question in one SMS: the question's answer leaves out what the action's own reply says.
- Tools: `tools/eval_answers.py` with two hand-written sets (`test_answers_v10.json`, `test_answers_v10b.json`, the
  second never used for tuning), `tools/train/gen_v10.py`, `tools/train/kaggle_v10.sh`.
- Fact verifier: a small NLI model (int8 ONNX, from a model pack) checks that each sentence of a grounded answer follows from the facts it cites; otherwise Dure's own text is sent.
- Rule cards for what farmers asked and early Small AI versions made up (another person's phone, anyone can join, wet coffee, rain on pickup day, a missed pickup, parchment only, other rules go to the officer).
- Simulation: farmers type like people; checked grades match what they said most of the time; farmers who do not dry well bring wet coffee and learn after a refusal. The deal money card says why buyers got money back.
- Screens at 1366x768: unknown addresses go to the Overview; Money table and the deal price tile fit; the first-run form fits a 768 px screen.
- Review mode: the operator can edit the Small AI's answer before sending; the edit and the draft become a training pair.
- Operator screens say "Reputation" everywhere (farmers still read "record" in their SMS).
- Charts: the value scale hides the number under the last-value tag.
- Person drawer: "Deactivate" is red bold text, without a box.

- Grounded answers: the Small AI answers the whole SMS (several questions, questions outside Dure's topics,
  complaints, small talk, a question sent with an offer) from facts it cites, checked before sending
  (`dure/ai/converse.py`, `dure/ai/knowledge.py`; docs/AI.md). Unanswered parts go to the officer with Dure's own
  line. Review mode (`ai.review_replies`) holds each answer for the operator. The Small AI context is 2,048 tokens.
- The answer rewording check (`ai/phrase.py`) now also refuses changed days, dates, names and claims ("today"
  could become "Monday" before).
- Buyers pay as they bid: a buyer's invoice follows kg x their own bid within a product (it followed kg alone, so
  every buyer paid the pool average and a low bidder could pay more than their bid). Invoices still add up to what
  the farmers are paid.
- `allocation = "lots"`: a farmer with a strike no longer sells first (the risk score counted strikes).
- Tools: `tools/eval_converse.py`, `tools/train/gen_converse.py`, `tools/train/kaggle_v6.sh`,
  `field_labels.py prefs`.

- Charts: the day labels on the time axis thin out as the history grows (every other day, then weekly, then every two weeks), so a month of history no longer prints the names on top of each other.
- Dure's app window: "Open in its own window" (the inbox, or a tab dragged out) opens a window of the app, still signed in. Before, the app window handed the address to the default browser, which showed a second, signed-out Dure. A browser still gets an ordinary pop-up.

## v1.0.0 (2026-12-04)

The first release. The development builds before it (0.1.0 to 3.2.1, 9 November to 1 December 2026) are withdrawn; their history stays below under the old numbers. Changes since 3.2.1:

- `NOTICE` carries the Llama 3.2 attribution; the README says "Built with Llama" at the top.
- `NOTICE` now also credits Qwen2.5-0.5B-Instruct (Apache-2.0) and CLIP ViT-B/32 (MIT), whose models are inside the Windows installer, with their licence texts in `licenses/`; the installer puts `NOTICE`, `LICENSE.txt` and `licenses\` into the program folder.
- The Llama 3.2 Community License Agreement and Acceptable Use Policy are in `licenses/` (unchanged, from Meta), `NOTICE` uses Meta's exact attribution wording, and `attach-pack.yml` puts them and `NOTICE` inside every pack and beside the model file on the model release. `LICENSE` stays all rights reserved and now says collaboration is welcome by written permission.
- The model and its pack carry the Llama name the Llama 3.2 Community License asks for: `Llama-Dure-reader-v51-3b-q4_k_m.gguf` in `Llama-Dure-small-ai-v5.2026.12.durepack` (same weights, same SHA-256 `dc4f4446…537c`; the pack file has a new SHA-256). `SMALL_AI_FILES` still finds the old file name for a loose file in the models folder. `attach-pack.yml` takes the pack name with capitals, `source_file` (an older file name on the model release, renamed there) and `remove_assets` (superseded assets on the tag).
- Overview between cycles: at the first start and once a deal is sealed (stage `idle`) the picture of the last auction (turn grid, buyers) is not shown; "Nothing planned" comes first, with "Last cycle" beside it.
- Every list sorts. `table()` is the one list component and now has clickable headings: ascending, descending, then the original order, remembered per list (`dure-sort-<headings>` in localStorage). A column sorts by its `k` where it has one (the timestamp behind "Sat 00:00"), otherwise by what the cell shows (`$3,505`, `1,057 kg`, `12%` as numbers); blanks last. `sortTable` is now the same component, and the Registry sheets follow the same order of clicks.
- Coffee offered this cycle: the chart draws the total and grades A, B and C as separate lines in the grade colours (`/api/glance` `series.this[]` carries `A`, `B`, `C` beside `kg`, and `series.carried_by` what each carried over). The "carried over" label sits below its dot with a halo, clear of the rising line and the "now" mark.

## v3.2.1 (development build, re-released 2026-12-01)

- One Dure at a time. The program takes an operating-system lock (a named mutex on Windows, a file lock elsewhere) at its very first moment; the old check looked at the port, which Dure binds only after loading its database, so two quick launches both passed and left two windows and two tray icons. A second launch now asks the first to come to the front and ends. In the page, every open window claims the market (`POST /api/client/claim`, heartbeat `/api/client/beat`, `/api/client/release`; `dure/web/instance.py`): a second window or browser tab says "Dure is already open" with "Use Dure in this window", and the first one is told it was taken over.
- Start on the Overview: with the last cycle closed and nothing planned (`needs_plan`), Dure starts on the Overview ("Plan the next cycle") whatever address was open; a deal page that is open when its cycle closes is taken there once.
- Alerts and Live messages are part of the Overview again by default (the 3.2.1 side panel is closed once for everyone who saved it open). On every other page a slim handle sits at the screen edge; pulling it, the bell or `I` opens the panel, the panel's close folds it back.
- Person window: Close is an X on a bar above the content, so it no longer overlaps the SMS header.
- Calling. The SMS pane has a phone button at its top right, and a "Call a farmer back" alert has Send SMS (opens the person with the text box ready) and Call. `POST /api/people/{id}/call` asks the relay phone to dial (`POST /call` on the relay, v3.0.0+ of the app: Telecom `placeCall` with the new Phone permission, or a notification to tap when it is not granted); the operator talks on the phone. Without a connected relay phone the computer's own phone app is offered through a `tel:` link; in the simulation the call is only recorded. The relay app needs the new APK.
- The simulation skips what cannot matter: the weekend and the night outside the calendar (21:00 to 05:45, Monday 04:45 so the Monday price still comes at 05:00) pass in one jump (`Simulator.skip_quiet`). It stops before anything that is due (cycle steps, auction and truck deadlines, planned texts), and the simulated people's weekend texts arrive on Monday morning. "Skip to the next step" uses it too.
- Windows notifications and the tray carry the new icon: the program sets its own AppUserModelID (`Dure.MarketOperator.3`), the same id as the Start-menu and desktop shortcuts, so Windows no longer shows the icon it remembered for the old Dure.exe.

- Settings: a settings file now carries a version (`rev`). A file saved by an older version no longer overrides the market rules of its profile (guardrails, grades, schedule, measures, currency, crop, timezone): they are taken from the profile once, and the file is saved with the new version. Phones, security, AI, network, billing and truck choices are kept. Defaults in the code (guardrails, grades, haul costs) are now the coffee profile's values, so no leftover limit or currency of an older crop can appear.
- The simulation can be reset from Settings, General (`POST /api/mode` with `reset_sim`): the hub drops the practice market, prepares a new one from the real date and time, and moves the operator's session into it. The Inbox panel is hidden while it is prepared.
- The preparation screen no longer shows a time estimate (`eta_s` is gone from `/api/hub`).
- Auction bidding: the sealed-bid staircase chart is removed. While bidding is open the deal detail carries `provisional` (what the sealed bids would buy if bidding closed now, from `allocate`; nothing is saved) and the turn grid (Overview) and turn rings (Deals) draw from it, the sold shares being the front of the turn line up to what the buyers would take (+10%). The Bid board stays.
- Alerts: `patchRailKids` updates the Alerts card in place (`patchCard`, only the children that changed) instead of replacing the card, so its scroll position, the height set with the split handle and the open state of "notices" survive a refresh. The feed list keeps its scroll when it has to be replaced.
- Dark mode: the calendar's events are buttons, and `html[data-theme=dark] button` (a dark fill) outranked the kind colours, so events were dark on dark. They have dark-mode kind colours now. A contrast check of every text on every page in both themes found and fixed the selected product tile, today's date, grade B badges, red and purple numbers, the fresh-farmer badge and the Data page's selected cycle (`--card` was undefined).
- Inbox: the Alerts and Messages tabs are icons (Both stays text).
- Simulation volumes follow a smallholder market (sim.py): each farmer has a yearly parchment crop (120 to 1,050 kg; Timor-Leste yields are about 200 kg of green coffee a hectare), sells 55 to 95% of it through Dure, and harvest comes in a season (`season_f`: a flush around the peak week with a floor of late coffee). A farmer offers once its stock reaches a sack (25 kg), not every week; unsold coffee goes back to its stock. 100 farmers (`SIM_FARMERS`) offer about 0.8 to 1.3 t a week. Buyers are exporters, traders, roasters and cafés (50 to 340 kg a cycle); trade and export demand moves a quarter as much as supply over the season, roasters half as much. Demand is about 1.0 to 1.3 times supply at the peak. Standing orders are 100 kg of A and 150 kg of B.
- Preparing the simulation takes about half the time (25 s instead of 54 s for 100 farms): the made-up buyers and drivers get a PIN hash with 2,000 PBKDF2 rounds instead of 600,000 (`hash_secret(..., iterations)`; the count is stored with the hash, real PINs are unchanged). The test suite runs three times faster for the same reason.
- Dark mode, second pass: the "Needs your approval" label, count badges, and the buyer colour chips (`inkOn`) read on their fills.
- Defaults in the code (guardrails, grades, haul costs) are the coffee profile's values, and the minimum auction is 600 kg (book 150 kg) for a district of this size. No setting of an older crop or currency is left in the code.
- Installer: shortcuts point at their own icon file (`Dure-icon.ico`), `ChangesAssociations=yes` and `ie4uinit -show` make Windows redraw icons, so an older cached icon (the red one) does not stay on the desktop shortcut.
- attach-pack: the pack zip is built with fixed timestamps, so its SHA-256 is the same on every run, and a `.sha256` file is attached with it.

## Also in this release (earlier unreleased changes)

- The Small AI pack is named `Llama-Dure-small-ai-v5.2026.12` (same model, `Llama-Dure-reader-v51-3b-q4_k_m.gguf`, so that the name of a model built on Llama 3.2 begins with "Llama"; SHA-256 `dc4f4446…537c`; it is "Dure Small AI v5, rev 1" in the documents). The pack file has a new SHA-256, given in the release notes. The old manifest `dure-small-ai-2026.11.3` is removed.
- README redone: header with the Dure icon, badges, and the worked auction, turn order and reputation figures from the project proposal (450 kg pool, Pool price $3.35).
- Smoother scrolling and no flicker: the SMS thread is only redrawn when a message changes and keeps its scroll position (it was rebuilt every 2.5 s); the right-hand column no longer recalculates its height on every scroll event (once a frame, only when it changes); a chart is no longer replaced on every refresh (its gradient had a random id); the Overview swaps one card instead of the whole left column, so the turn grid and buyers are not redrawn under the pointer; the grid no longer dims every other tile while hovering one.
- Person view (Farmers, buyers, drivers): the page behind no longer scrolls while it is open, and the details on the left and the SMS conversation on the right are separate scroll areas, each with its scrollbar at its own edge, so a wheel over one never moves the other.
- Dashboard no longer drifts or jumps by itself while the market runs: the browser's scroll anchoring is switched off for the page, which keeps its own scroll position through refreshes (it was nudging the page down about 70 px on every update).
- Overview auction card: the four figures are back across the top in one low row with larger numbers, the turn grid has the full width again (grid footer text scales down instead of overlapping), and the buyers are listed in columns beneath it.
- Auction views: a tile or ring segment bought at the last call now has a red border (no inner ring or dot); the legend swatch matches.
- Data sheets: click a column heading to sort ascending or descending (again to reverse), as in the Registry lists; blanks always sort last and the choice is remembered per sheet.
- Overview: "Coffee offered this cycle" now spans the offer window (open to close) instead of the whole week, with hourly ticks and the day shown at midnight; coffee carried over from the last cycle is the starting level of the line, labelled, and the line runs on to now.
- Overview: "This week" has a slimmer day header and all-day lane, with the freed room given to the hour grid.
- Overview: the page no longer jumps up when a section is swapped during a refresh (the page height is held for a moment so the scroll position is not clamped).
- Overview auction card: the buyers list in the side rail keeps its scroll position while the market runs (it jumped back to the top every few seconds), and a rebuilt card draws at the previous width instead of redrawing at a default one.
- The Inbox panel is at least 360px wide and its header can no longer run out of the panel: under 390px the word "Inbox" is dropped and the tabs tighten, and anything left over is clipped inside the rounded corner (the close buttons used to stick out of a narrow panel).
- Auction views are shorter: the four figures are small pastel tiles. On the Overview they sit in a side rail beside the turn grid, with the buyers as a list under them (the full-width figure row and buyer cards are gone; the rail drops under the grid on a narrow card). On the Deal page they are three tiles on top of the right column (the ring already shows how much sold).
- Scrollbars are slim without arrow buttons, so they no longer stick out of rounded cards. With the Deals week list folded, its handle is flush with the left edge of the screen and takes no room.
- The Deals list handle uses the same edge-handle design as the Inbox handle (grey, flush with the divider), and the Inbox's fold button in its header is the same grey so it reads as a button.
- Overview: the six tiles sit at the top right of the briefing while the card is wide, and glide below the text (card height following) when a docked Inbox or a small window narrows it, and back when it widens. Reduced-motion settings skip the glide.
- A folded Inbox is a slim handle flush with the screen edge (rounded on the side that faces the page, with the bell on it), like the Galaxy edge-panel handle. A docked, open Inbox sits closer to the page and to the screen edge. The Deals list handle is taller and has no arrow.
- A demo started in a GitHub Codespace (`python -m dure --demo --no-window` with `CODESPACES=true`) creates its
  first account without the setup code, since nobody can open the data folder there and the forwarded port is
  private to the signed-in GitHub account. Normal runs still need the code.
- The sign-in screen no longer shows "Preparing… 0%" on the Simulation card; the progress is shown after sign-in.
- Turn grid and rings: a unit bought at the last call now carries a thin white ring inside its block instead of a red outline (a dot when the block is too thin), so it no longer looks like the red "farmer said no" hatch.
- The Inbox panel starts docked to the right edge, and folding it leaves a slim strip down that edge (count and a sideways "Inbox"; click it to open) instead of a title bar. A panel saved as floating by an earlier version is docked once.
- Advanced settings are sorted into sub-tabs under General / Advanced: Prices, AI models, Internet, Audit log. Old links such as `#/settings/ai` still open the right one.
- Dark theme: the price formula page, the Live messages and the auction visuals (figure tiles, turn grid rows, buyer and farmer lists, legend) no longer force light-theme colours; selected chips, primary buttons and toasts have readable text. The cause was a class name (`fx`) shared with the spreadsheet formula bar.
- The four figures under the grade cards use one soft pastel tint each. Buyer and grade colours stay saturated so they remain easy to tell apart.
- Release builds attach the installer to the release instead of a 780 MB artifact; build artifacts live one day.

## v3.2.1 as first released (2026-11-25)

Small AI v5.1
- New Small AI model, `dure-reader-v51-3b-q4_k_m.gguf` (Llama 3.2 3B, Q4_K_M), shipped as pack `dure-small-ai-2026.11.3`.
  It is trained on the v5 reading and phrasing rows plus 2,400 reading rows rewritten in farmers' own
  words by a teacher model (numbers and labels kept and checked by rules). Scores are in
  [docs/AI.md](docs/AI.md#how-they-were-measured).
- The app prefers v5.1, then v4, then the released instruct model. The prompt gets one start token,
  as in training; fine-tuned models of any version use the short prompt.
- The Small AI words every answer (checked by Dure before it is sent), and reads questions that belong
  to the Dure officer and minimum-price changes.

Data at rest
- The live database is sealed on disk (AES-256-GCM, one key kept by the Windows account via DPAPI): the
  file, the daily snapshots and a copied folder hold nothing readable. Dashboard and CSV exports are
  unchanged. An older plain database is sealed on the first start and the readable copy wiped.
  Details and limits in [docs/SECURITY.md](docs/SECURITY.md).

Simpler AI
- Only Dure's own fine-tune (v5 and later) is used as the Small AI. The v4 reader, the released
  Llama 3.2 instruct model and its few-shot prompt are gone; without the fine-tune the intent model decides.

Inbox and market
- The Inbox opens as a floating panel by default and folds to its title bar (button, double-click on the bar);
  a handle between Alerts and Live messages sets how tall each is. Notices no longer sit against the approval card.
- Offers (the week's pool and a deal's Lots) mark coffee carried over from the last cycle with a "Carried over" tag
  and a line saying how much of the pool it is.
- Plan: a new cycle starts as a 3-day round by default (1 week and 2 weeks stay one tap away).
- Deals: the week list folds away with a tab on its border (and week by week); the choice is remembered.
- A sold lot nobody confirmed as picked up no longer keeps a cycle open for ever: once everything else is settled
  Dure asks the operator, once a day, whether to close without it (the awards shrink to the coffee that arrived, the
  farmer gets the coffee back with no mark on the record).
- The quick-sale (express auction) question comes once a day, after the day's pooling is over (16:00), whether
  or not the answer was no. A yes opens the quick sale the next morning (08:00), after the guardrails look again.

Model packs
- Packs carry no signature and need no key: a zip with a manifest, the model files and SHA-256s.
  Dure checks every fingerprint and the pack's self-test before switching. Anyone can download a pack,
  read it and build their own (`tools/make_pack.py`); the release page lists each pack's SHA-256.
  Older signed packs still install (the signature is ignored).

Dashboard
- Inbox panel: Alerts and Live messages open from the bell (or key `i`) on every page, float or
  snap to the left or right edge, resize, and remember where they were. Alerts have an icon per kind.
- Any tab can be dragged out (or right-click, Open in new window) into its own window for a second
  monitor. The tab leaves the dashboard and comes back when its window closes; time and speed
  controls stay in the main dashboard.
- Overview: pool against demand as one square per sack, taller Alerts, in-place refresh without
  scroll jumps, speeds 120 to 1440.
- Deals: plan review as one flow (grades into auction products, sliders move coffee between pools,
  fixed buyers can be adjusted), sortable Bids and Intake tables, Pool tab on the Overview squares.
- Price: each grade as a chart with Dure's forecast band and the price paid. Cycle brief: one A4 page
  per finished cycle (PDF).

Market and SMS
- Weekends are closed: plans skip Saturday and Sunday, weekend SMS wait and are answered Monday 06:00.
- Last call is a top-up at each bidder's own sealed bid (higher first, bidders only).
- Clock times and "at 9" are no longer read as weights; pickup days are said as days.
- A driver with an older job waiting on its delivery text no longer skips the new pickup (simulation).

## v3.2.0 (2026-11-16)

Simulation and time
- Speeds are shown as ×1, ×60, ×120, ×240, ×480 and the new ×1440 (a 3-day cycle in about
  3.5 minutes). The hidden "quiet hours ×4" fast-forward is gone: time runs at the chosen rate.
- Running faster than ×1, the simulation stops when a decision only the operator makes is waiting
  (money, prices, penalties, disputes, trucks over budget, collusion checks) and resumes by itself
  when it is done. Always on. Farmer payouts come as one task per batch, not one per sack.
- The clock restarts cleanly on a new simulation or a switch between live and simulation (it used
  to freeze on the other market's time). A laptop that cannot keep up runs as fast as it can and
  drops the shortfall instead of jumping later; the speed tooltip shows the real rate.
- At ×480 and above the Small AI reads only the messages the intent model is unsure about.

Market and SMS
- Unsold coffee is no longer carried into the next pool (it showed as "offered" with no SMS about
  it). It goes back to the farmer, who offers it again to have buyers bid on it. Offers made before a
  cycle opens still join it.
- Unsold lots record why (`lots.unsold_reason`): no bids for the grade, the pool filled first, or
  too little left for the lot (sacks are not split). The farmer's SMS and the dashboard show it.
- "Why only this price? Last week was more" is checked against the farmer's own record: Dure
  answers with the numbers when the price rose or held or another grade is being compared, and
  explains a real fall from the auction's numbers (and hands it to the operator).
- A pool open for more than six days names its closing date ("Mon 30 Nov 18:00"). Lots older than a
  week are described with their date ("from Monday 9 Nov"). A farmer's status answers leave out
  finished lots older than a week.
- Simulated farmers react to what really happened to their price, with some mistaken complaints
  (wrong week, another grade, price per sack) to exercise the answers.

Live market (pilot readiness)
- SMS that fail to send are retried for about half an hour (1, 2, 4, 8, 16 minutes) instead of
  giving up after three tries in three minutes; a phone that is unplugged does not use up tries, and
  the operator is told which texts are waiting or could not be sent.
- The same unread alert is not repeated within the hour (no alert every 10 s from a loop error).
- A daily safety copy of the database (`snapshots/`, last 7 kept) next to it.
- Live market steps every 10 s (was 20 s): faster replies.
- Payment tasks say Dure does not move money: send it, then press **Money sent**; only then is the
  farmer told they were paid.
- Register many farmers from a CSV list (name, phone, village); each row is checked.
- Fixed: a farmer registered on the dashboard was told on screen they had been texted their selling
  code, but no SMS was sent.

Models
- Fast intent model retrained with hand-written messages for thin topics: 35 of 40 on the newest test
  set with the rules (was 30).
- Small AI context 512 tokens (saves about 170 MB).

Interface
- Clock reads the server several times a second while the simulation runs; no backward steps,
  shorter pauses at high speed.
- Getting ready list ticks off finished steps; empty Live messages explain themselves; alerts
  sorted by time.

Phones and docs
- New app icons: the Dure D in a message bubble; Relay in cherry, Test Phone in navy with an amber
  test light. Version 3.2.0.
- Documentation reorganised into `docs/` (architecture, market, simulation, AI, security,
  development, roadmap). Release checksums and signing, and the intake checker app, are recorded as
  deferred work with their method in `docs/ROADMAP.md`.

## v3.1.0 (2026-11-12)

- A new auction that sells more of what farmers bring. Every farmer's coffee goes into one open pool per grade (A, B, C); a mixed lot is used only for grades too small for their own pool. Buyers place one sealed bid and pay the price they bid; coffee goes to the highest prices first, with no buyer taking more than half of a pool in the first pass. Whatever is left is offered at a fixed price in a last call (`take 100 B`). Farmers of a pool all get its average price: same grade, same pay. In the simulation 85-92% of the coffee now sells (about 51% before).
- Fixed orders. A buyer with reputation 70 or more can take the same grade every cycle at the fair price plus a premium (0-15%). You approve each one. Farmers with a good record fill them first, and a fifth is kept for farmers new to Dure. An exception for a newer buyer needs a written reason.
- Dure Mind flags sealed bids that bunch at the opening price, and the price forecast follows the new rules.
- Plain, shorter SMS to farmers, with clear line breaks. Farmers are always asked for a photo, with one reminder; without the grader the photo is kept for the inspector.
- Overview and Deals show the bids as a staircase per grade (height is the price, width the kg, with the minimum price), the deal as one ring per product, and fixed orders in the Registry. Reputation shows in the Lots table.
- Windows: no blank window flashes while a phone is plugged in; Quit now really ends Dure. New app icon, also on both phone apps.

## v3.0.0 (2026-11-12)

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

## v0.2.2, v0.2.1, v0.2.0 (2026-11)

Earlier development releases of the local operator (Dure Mind, auction plan review, standing minimum
prices, registry brief, English-only SMS). See the release pages for their notes.
