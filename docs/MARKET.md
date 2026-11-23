# The market

How a cycle runs, as the code in `dure/market.py` and `dure/planning.py` runs it.

## A cycle

The operator plans cycles on the **Plan** tab. Each cycle has these steps, and every step can be
moved before offers open:

| Step | 3 days | 1 week | 2 weeks |
| --- | --- | --- | --- |
| Offers open | day 0, 06:00 | Mon 06:00 | day 0, 06:00 |
| Offers close | day 1, 18:00 | Wed 18:00 | day 9, 18:00 |
| Bidding opens | day 2, 08:00 | Thu 08:00 | day 10, 08:00 |
| Sealed bids close | day 2, 11:00 | Thu 11:00 | day 10, 11:00 |
| Results (after last call) | day 2, 14:00 | Thu 14:00 | day 10, 14:00 |
| Farmers' answers due | day 2, 20:00 | Thu 20:00 | day 10, 20:00 |
| Truck booked | day 2, 22:00 | Thu 22:00 | day 10, 22:00 |
| Pickup | day 3 | Fri | day 11 |

Dure Mind checks a plan before it is locked: step order, clashes with other cycles, harvest
season, registered farmers and buyers, rain, Sunday pickups.

## Offers

- A farmer texts an offer in plain words ("coffee 50 kg A, minimum 2.80"). Dure reads it back and
  saves it after YES. A photo is asked for, with one reminder; the photo grader gives a first-look
  grade. The intake check at pickup decides the pay.
- Coffee that went to auction and did not sell is the farmer's again. With one SMS (NEXT) it moves
  to the next pool, once (see below). (Offers made before a cycle
  opens, or in a postponed cycle, were never auctioned and do join the next pool.)

## Products and the auction

- **Grade pools.** Every lot goes into the pool for its grade (A, B, C). A grade with less than
  200 kg (`min_book_kg`) goes into one mixed lot instead.
- **Fixed orders.** A buyer with reputation 70+ can take the same grade every cycle at the fair
  price plus a premium (0–15%). The operator approves each one. Farmers with reputation 70+ fill
  them first, by the sack (a lot bigger than what is left sells the sacks that fit); 20% is kept for farmers new to Dure (fewer than 3 sales, no strikes).
- **Sealed bids, pay as bid.** Buyers bid in 25 kg units. Coffee goes to the highest prices first;
  in the first pass no buyer takes more than half a pool (when two or more bid), then the rest goes
  back to capped buyers. Each buyer pays their own bid.
- **Last call (top-up at your own bid).** If coffee is left after the sealed bids, the buyers who bid
  for that product may buy more of it at their own sealed bid (`take 100 B`), until the results; the
  higher bids are served first. No new price is set, so waiting never beats bidding, and buyers who
  did not bid cannot take part. What is still left goes back to the farmers (they can move it to the
  next pool with NEXT). Top-up kilograms come at the end of the line and count in the pool price.
- **Pool price.** Every farmer in a pool gets the kg-weighted average: same grade, same pay.

## Which coffee sells when buyers take less than the pool (turns)

Every sack (50 kg) of every farmer whose minimum the pool price meets stands in one line, and the
line is filled until the sold kilograms (plus the buyers' 10% tolerance) are used:

1. **turn** - everyone's first share comes before anyone's second, so a small farmer with one or two
   sacks sells before a large farmer's later sacks. A share is the day's sold kg divided by the farmers
   who can sell, in 25 kg steps between 25 kg and one 50 kg sack (`turn_unit = "auto"`): on a small
   day more farmers sell something instead of a few selling whole sacks;
2. **record** - within a turn, farmers new to Dure (fewer than 3 sales, `newcomer_sales`, and no strikes) go
   first, because their record does not say much yet; after that a farmer with a poor record (below 60,
   `poor_reputation`) goes last;
3. **minimum** - then the lower minimum first; "any price" counts as the pool's floor price;
4. **record again** - then the better record, then a weekly draw.

A lot that is only partly reached is split: the sacks reached are sold, the rest becomes its own
unsold lot and the farmer gets one SMS saying how much sold. Each unsold lot records why
(`lots.unsold_reason`); the farmer's SMS and the dashboard show it.

**Second chance.** When farmers say NO, the freed kilograms go to the unsold coffee in the same order
(minimum met first, then the lower minimum, then the better record); a lot bigger than the gap sells
the part that fits, in 25 kg steps. Up to two rounds of 90 minutes; a farmer who lets an offer pass is
not asked again.

**Changing your mind.** A price that meets the farmer's minimum is a YES without another text. It
can be turned into NO for two hours (`change_mind_hours`), at a small cost to the farmer's record
(-3, `change_mind_penalty`): otherwise a low minimum would buy an early place in the line for free.
The sale SMS says so before, and the NO is answered with what it cost. After two hours the buyer is
counting on the coffee, and the farmer is pointed to the Dure officer if something is really wrong.

**Next pool.** Unsold coffee can move to the next pool with one SMS (NEXT), once, with the same kg,
minimum and grade. There it stands one turn ahead, because it already waited a cycle. The intake check
at pickup confirms the grade.

**Buyers who do not compete.** When three or more buyers bid and nearly all sealed bids sit on the
opening price, the product waits for a person (accept, or keep the coffee for the next auction).
`python tools/stress_cartel.py` runs this case. **A day before offers close**, a farmer whose minimum is above the week's likely
range gets one SMS saying so; they can lower it or keep it.

The older whole-lot rule (`allocation = "lots"`) can still be chosen in the settings.

## Votes, pickup and money

- A price at or above the farmer's minimum is a YES without another text; otherwise the farmer
  replies YES or NO. No reply means NO. A NO can be taken back before the deadline.
- Buyers prepay goods, freight and the 1.5% fee into the escrow ledger before pickup. A buyer who
  has not paid raises a task: allow on credit, remind by SMS (at most every 6 h) or drop.
- Trucks are booked from driver profiles, with an SMS tender as fallback. Pickup lists carry lot
  codes, never farmers' names. Farmers show a 4-digit pickup code.
- The intake check sets the final grade and weight. Payouts to farmers and drivers are operator
  tasks. **The escrow is a ledger**: the operator sends the money outside Dure (mobile money or
  cash), then presses **Money sent**; only then is the payout recorded and the farmer told they were
  paid. A payment integration can come later.

## Reputation

Farmers and buyers start at 50. Buyers: +2 for confirming on time, −10 for not confirming, −20 for a
default. Farmers: +3 for delivering as promised, −10 for a no-show, −8 for a grade mismatch, −5 for
a reused photo (these farmer values are to be confirmed before a pilot). Every change is listed with
its reason on the person's page.

## Answers to price questions

"Why only this price? Last week was more" is checked against the farmer's own record. If the price
rose or held, or the farmer is comparing another grade, Dure answers with the numbers. If it really
fell, Dure says by how much and what happened in that auction (pool size, kilograms sold, number of
bidders), and the complaint also goes to the operator as a call-back task. Dure never changes a
price in reply to an SMS.

## Weekends

Dure is closed on Saturdays and Sundays. A planned cycle never puts a step (offers, bids, votes, truck,
pickup) on a weekend: preset day offsets count working days, and Dure Mind's plan check refuses a weekend step.
Late trucks collect on the next working day and payments fall on the working day after pickup. An SMS at the
weekend gets one reply ("Dure is closed on Saturdays and Sundays... Monday from 06:00"). Farmers' messages are
kept and answered on Monday from 06:00, oldest first; buyers and drivers are asked to send again on Monday,
because their PIN is never stored.
