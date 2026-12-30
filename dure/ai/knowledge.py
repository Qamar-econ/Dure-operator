"""Dure's rules as short knowledge cards, for answers in the Small AI's own words.

A farmer's question rarely fits one box. Instead of picking one topic and one fixed answer, Dure gives the Small AI a
handful of facts that could matter (the farmer's own coffee, this week's prices and dates from talk.py, and the cards
below) and lets it answer what was actually asked, citing the facts it used (dure/ai/converse.py).

Every card is written from the market's own settings at the time of asking, so a changed rule (the two-hour window,
the newcomer count) changes the card too. The cards say how Dure works; they hold no prices or dates.
"""
from __future__ import annotations

import re

STOP = set("a an the is are was were be to of in on at for and or but if it its i my me you your we our do does did "
           "can could will would should what when how why who which this that there with from by as not no so".split())


def words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z]+", (text or "").lower()):
        if w in STOP or len(w) < 3:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)   # sacks -> sack, buyers -> buyer
    return out


def cards(m) -> list[dict]:
    """[{id, keys, text}] from the current settings."""
    g = m.s.guardrails
    bag = m.s.bag_kg
    unit = g.unit_kg
    fee = getattr(getattr(m.s, "billing", None), "service_fee_rate", 0.015) * 100
    hours = g.change_mind_hours
    hrs = f"{hours:g} hour{'s' if hours != 1 else ''}"
    c = [
        ("join", "join register sign member start new phone name village",
         "To join Dure a farmer texts their name and village, e.g. 'REG Ana Belo, Hatugau'. Joining is free and nobody "
         "has to stay: a farmer can sell elsewhere any week."),
        ("sell", "sell offer how much kg sack bag minimum lowest price offer coffee",
         f"To sell, a farmer texts how much coffee they have, e.g. '150 kg', and can add a lowest price, e.g. "
         f"'min 2.80'. Dure reads it back and saves it after YES. A sack is {bag:g} kg."),
        ("minimum", "minimum lowest price any price floor below",
         "A farmer's minimum is the lowest price per kg they accept. A price at or above it is a YES without another "
         "text. With no minimum, any price the auction reaches is fine."),
        ("auction", "auction buyer bid bidding compete sealed price set who decide",
         "Buyers bid for each grade in sealed bids; coffee goes to the highest bids first. Dure does not set the price: "
         "the buyers' bids do, and everyone with the same grade in a pool gets the same price per kg."),
        ("turns", "turn line share sell some part all partly first second small large big farmer",
         f"When buyers take less coffee than the pool, everyone's first share sells before anyone's second, so a small "
         f"farmer is not pushed out by a big one. A share is between {unit:g} kg and one sack, depending on the day."),
        ("newcomer", "new newcomer first time record start",
         f"Farmers new to Dure (fewer than {g.newcomer_sales} sales) go first within each turn, because their record "
         f"does not say much yet."),
        ("record", "record reputation score point rise fall trust",
         f"A farmer's record starts at 50 out of 100. It rises when the coffee matches what they said and they hand it "
         f"over as agreed, and falls for a no-show or a grade that does not match. A record below "
         f"{g.poor_reputation:g} sells last within a turn. Farm size does not count."),
        ("change_mind", "change mind no cancel after yes back out regret",
         f"An automatic YES can be turned into NO for {hrs}, at a small cost to the record ({g.change_mind_penalty:g} "
         f"points). After that the buyer is counting on the coffee; if something is really wrong, the Dure officer helps."),
        ("withdraw", "withdraw cancel take out remove keep before",
         "Coffee can be taken out of the pool at no cost until the auction starts: text 'cancel'."),
        ("unsold", "unsold not sold left over next pool again carry",
         "Coffee that did not sell is the farmer's again. Texting NEXT moves it to the next pool once, with the same "
         "amount and minimum, one turn ahead of the line."),
        ("second_chance", "second chance freed backfill others said",
         f"When some farmers say NO, the freed amount goes to unsold coffee in the same order, in up to "
         f"{g.backfill_rounds} short rounds."),
        ("grade", "grade quality check inspector defect sample photo decide pay",
         "A photo gives only a first-look grade. At pickup an inspector weighs the sacks and counts defects in a "
         "sample; that check decides the pay, and a sealed sample is kept in case the farmer disagrees."),
        ("dispute", "disagree wrong grade unfair re-test retest dispute complain",
         "A farmer who disagrees with the checked grade can ask for a re-test of the sealed sample; the Dure officer "
         "handles it."),
        ("pickup", "pickup truck driver collect code hand over where place someone",
         "After a sale a truck collects the coffee at the farmer's pickup point. The farmer shows a 4-digit pickup "
         "code; anyone with the code can hand over the sacks, so it should be kept private."),
        ("payment", "pay paid payment money mobile cash when receive how long",
         "Dure pays after the intake check, by mobile money or in cash through the driver. The operator sends the "
         "money and Dure texts the farmer when it is sent."),
        ("fees", "fee cost charge commission free pay dure keep",
         f"Farmers pay nothing to use Dure, not even the truck. Buyers pay the transport and a {fee:g}% service fee."),
        ("weekend", "saturday sunday weekend closed open monday",
         "Dure is closed on Saturdays and Sundays. Messages sent at the weekend are answered on Monday morning."),
        ("officer", "officer person human talk call speak phone help",
         "The Dure officer is a person who answers what Dure cannot, and calls back on complaints. Texting HELP shows "
         "what Dure answers by itself."),
        ("scope", "loan borrow fertiliser seed rice maize other crop advice tree rust disease pest",
         "Dure only sells coffee. It does not lend money or sell inputs. For tree health, pests or fertiliser, the "
         "agriculture extension officer can advise after seeing the farm."),
        # the questions v6 and v7 answered by making up a rule: each card says what Dure's code actually does
        ("phone", "phone number neighbour brother cousin someone else another person sell for him her his use",
         "Dure knows each farmer by their phone number: coffee offered from a phone is sold in that farmer's name and "
         "paid to them. Someone else who wants to sell joins with their own phone, texting REG with their name and "
         "village."),
        ("anyone", "women woman men small large any who can join allowed young old",
         "Any coffee farmer can join Dure, woman or man, with a little coffee or a lot. Farm size does not change the "
         "price or the turn."),
        ("wet", "wet rain damp moisture dry drying ruined spoil reject sacks",
         f"At pickup the coffee is weighed and checked for moisture, foreign matter and defects. Coffee wetter than "
         f"{m.s.grades.moisture['C']:g}% moisture is not accepted and stays the farmer's. Keep the sacks off the floor "
         f"and covered, and dry wet coffee again before pickup."),
        ("rain_pickup", "rain rains storm weather pickup day truck move change",
         "Rain does not move a pickup by itself. If the pickup day or place changes, Dure texts the farmer."),
        ("missed_pickup", "truck not come late missed waited never driver absent",
         "If coffee is not picked up as planned, the Dure officer sees it the next working day and follows up. A farmer "
         "is paid only after the coffee is handed over and checked."),
        ("parchment", "cherry cherries red wet parchment dry form kind type beans",
         "Dure sells dry parchment coffee, not cherries. Buyers collect it at the farmer's pickup point; farmers do not "
         "take coffee to the buyers themselves."),
        ("ask_officer", "allowed rule can may possible permission other question else",
         "A question about a rule that is not in these facts is answered by the Dure officer."),
        ("privacy", "number share data private who see name",
         "Dure keeps farmers' names off the pickup lists and buyers never see them. Payment to another number needs "
         "the Dure officer to confirm it with the farmer by phone first."),
    ]
    say = {        # the same rules said to the farmer ("you"), sent word for word in Dure's assembled answers (answers.py)
        "join": "To join, text REG with your name and village, e.g. 'REG Ana Belo, Hatugau'. Joining is free, and you "
                "can still sell elsewhere any week.",
        "sell": f"To sell, text how much coffee you have, e.g. '150 kg', and add a lowest price if you like, e.g. "
                f"'min 2.80'. I read it back and save it after you reply YES. A sack is {bag:g} kg.",
        "minimum": "Your minimum is the lowest price per kg you accept. A price at or above it counts as YES without "
                   "another text. With no minimum, any price the auction reaches is fine.",
        "auction": "Dure does not set the price: buyers bid for each grade in sealed bids, and the highest bids buy "
                   "first. Everyone with the same grade in a pool gets the same price per kg.",
        "turns": f"If buyers take less than the pool, everyone's first share sells before anyone's second, so small "
                 f"farmers are not pushed out. A share is between {unit:g} kg and one sack.",
        "newcomer": f"Farmers with fewer than {g.newcomer_sales} sales go first within each turn, because their record "
                    f"is still short.",
        "record": f"Your record starts at 50/100. It goes up when your coffee matches what you said and you hand it over "
                  f"as agreed, and down for a no-show or a grade that does not match. Below {g.poor_reputation:g} you "
                  f"sell last within a turn. Farm size does not count.",
        "change_mind": f"You can turn an automatic YES into NO within {hrs}, at a cost of {g.change_mind_penalty:g} "
                       f"points of your record. After that the buyer is counting on the coffee; if something is really "
                       f"wrong, the Dure officer helps.",
        "withdraw": "You can take your coffee out of the pool for free until the auction starts: text 'cancel'.",
        "unsold": "Coffee that did not sell is still yours. Text NEXT to move it to the next pool once, with the same "
                  "amount and minimum, one turn ahead.",
        "second_chance": f"When some farmers say NO, their share goes to unsold coffee in the same order, in up to "
                         f"{g.backfill_rounds} short rounds.",
        "grade": "A photo gives only a first-look grade. At pickup an inspector weighs your sacks and checks a sample: "
                 "that check decides your pay, and a sealed sample is kept in case you disagree.",
        "dispute": "If you disagree with your checked grade, tell me what is wrong: the sealed sample can be re-tested, "
                   "and the Dure officer handles it.",
        "pickup": "After a sale a truck collects your coffee at your pickup point. Show the driver your 4-digit pickup "
                  "code; anyone with the code can hand over your sacks, so keep it private.",
        "payment": "Dure pays after the intake check, by mobile money or in cash through the driver. I text you when "
                   "the money is sent.",
        "fees": f"You pay nothing to use Dure, not even the truck. Buyers pay the transport and a {fee:g}% service fee.",
        "weekend": "Dure is closed on Saturday and Sunday. Messages sent at the weekend are answered on Monday morning.",
        "officer": "The Dure officer is a person who answers what I can't and calls back about complaints. Text HELP to "
                   "see what I can answer myself.",
        "scope": "Dure only sells coffee: it does not lend money or sell seeds or fertiliser. For tree health, pests or "
                 "fertiliser, the agriculture extension officer can advise.",
        "phone": "Dure knows each farmer by their phone number: coffee offered from your phone is sold in your name and "
                 "paid to you. Someone else who wants to sell joins with their own phone, texting REG with their name "
                 "and village.",
        "anyone": "Any coffee farmer can join Dure, woman or man, with a little coffee or a lot. Farm size does not "
                  "change the price or your turn.",
        "wet": f"At pickup your coffee is checked for moisture, foreign matter and defects. Coffee wetter than "
               f"{m.s.grades.moisture['C']:g}% moisture is not accepted and stays yours. Keep the sacks off the floor and "
               f"covered, and dry wet coffee again before pickup.",
        "rain_pickup": "Rain does not move a pickup by itself. If your pickup day or place changes, I will text you.",
        "missed_pickup": "If your coffee is not picked up as planned, the Dure officer sees it the next working day and "
                         "follows up. You are paid once the coffee is handed over and checked.",
        "parchment": "Dure sells dry parchment coffee, not cherries. Buyers collect it at your pickup point; you don't "
                     "take it to them.",
        "privacy": "Buyers never see farmers' names, and names are kept off the pickup lists. Payment to another number "
                   "needs the Dure officer to confirm it with you by phone first.",
    }
    return [{"id": i, "keys": words(k + " " + t), "text": t, "say": say.get(i, "")} for i, k, t in c]


def search(m, text: str, k: int = 3) -> list[dict]:
    """The k cards that share the most words with the message (a plain keyword match: no network, no model)."""
    q = words(text)
    if not q:
        return []
    scored = []
    for c in cards(m):
        s = len(q & c["keys"])
        if s:
            scored.append((s, c["id"], c))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [c for _, _, c in scored[:k]]
