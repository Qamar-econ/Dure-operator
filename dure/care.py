"""Coffee care advice Dure may give: a short, fixed set of well-established post-harvest practices.

Dure does not make up farming advice. Each answer below is standard extension guidance for washed and natural
Arabica (picking ripe cherries, fermentation, drying to 10-12% moisture, dry storage, separating defects). Tree
health questions (leaf rust, pests, fertiliser) are pointed to the agriculture extension officer, because the right
treatment depends on seeing the farm. The live weather forecast is added when rain is coming.
Reviewed against: SCA / ICO post-harvest guides and the Timor-Leste coffee extension materials (to be checked by
the local extension officer before a pilot)."""
from __future__ import annotations

import re

TOPICS = [
    ("wet", r"\b(got wet|wet|rained on|rain (?:got|wet|on)|soaked|damp)\b",
     "Spread wet beans thin (one or two beans deep) under cover as soon as you can and turn them every hour or two. "
     "Don't bag or pile them while damp: they heat up, smell sour and go mouldy within a day or two. "
     "Dry them back to crisp before bagging; beans that were rained on briefly and dried quickly usually keep their grade."),
    ("mould", r"\b(mou?ld|fung|white (?:stuff|powder|fluff)|fluffy|musty)\b",
     "Take out every bean with mould and keep them apart; don't mix them back in, one mouldy bean spoils the cup and "
     "lowers the grade of the whole sack. Dry the rest thinly in sun or a dry, airy place until crisp. "
     "Mould usually means the beans were bagged or piled before they were fully dry."),
    ("smell", r"\b(sour|smell|smells|stink|vinegar|smoke|smoky|fermented too)\b",
     "A sour or vinegar smell usually means the cherries waited too long before pulping or fermented too long. "
     "Ferment only until the slippery layer washes off (often 12-36 hours, depending on warmth), wash in clean water and "
     "start drying the same day. A smoky smell comes from drying or storing near a fire: keep coffee away from kitchens, "
     "fuel and fertiliser."),
    ("ferment", r"\b(ferment\w*|pulp\w*|wash(?:ed|ing)?|mucilage)\b",
     "Pulp cherries the day you pick them. Ferment in clean water or dry tanks until the slippery layer comes off when you "
     "rub a handful (often 12-36 hours), then wash well with clean water and start drying straight away."),
    ("dry", r"\b(dry\w*|drying|sun|tarp|raised bed|patio|moisture|how many days)\b",
     "Dry on a raised bed or a clean tarp, never on bare soil or the road. Spread thin and turn often; cover at night "
     "and when rain comes. Parchment usually takes 7-14 days of sun. It's dry when a bean snaps cleanly between your "
     "teeth and the parchment rustles - about 10-12% moisture, which is what buyers want."),
    ("store", r"\b(store|storing|storage|keep\w*|sack|bag|plastic|rice sack|kitchen|how long)\b",
     "Store only fully dry coffee, in clean jute or woven sacks, off the floor on planks and away from walls, smoke, "
     "fuel and fertiliser. Plastic bags trap moisture unless the beans are fully dry. Well-dried parchment keeps for "
     "several months in a cool, dry place."),
    ("pick", r"\b(pick\w*|harvest\w*|cherr(?:y|ies)|ripe|red|green cherries)\b",
     "Pick only ripe red cherries and process them the same day. Green, dry or overripe cherries become black and sour "
     "beans, the defects that cost the most at grading."),
    ("sort", r"\b(sort\w*|black beans?|broken|insect|holes?|defects?|stones?)\b",
     "Before bagging, spread a handful at a time on a tray and remove black, broken, insect-holed and sour beans, and "
     "any stones or twigs. Grading counts these defects in a sample, so sorting is the cheapest way to a better grade."),
    ("trees", r"\b(rust|orange (?:powder|spots)|leaf|leaves|yellow|tree|trees|pest|borer|fertili[sz]er|prune|pruning|shade)\b",
     "That's best looked at on your farm: please ask the agriculture extension officer, who can see the trees and say "
     "what to do. Orange powder under the leaves is often coffee leaf rust; keeping good shade, pruning and removing "
     "badly infected leaves help, and the officer can advise on approved treatments."),
]


def advise(text: str, rain_days: list[str] | None = None) -> str:
    low = text.lower()
    hits = [(k, t) for k, rx, t in TOPICS if re.search(rx, low)]
    if not hits:
        body = ("I can help with picking, fermenting, drying, sorting and storing coffee. Could you say a bit more about "
                "what's happening with your beans?")
    else:
        order = ["wet", "mould", "smell", "trees", "ferment", "pick", "sort", "dry", "store"]
        hits.sort(key=lambda h: order.index(h[0]))
        # one topic's advice, plus a second only when it adds something the first does not say
        first = hits[0][1]
        extra = [t for k, t in hits[1:2] if k not in ("ferment", "pick") or hits[0][0] not in ("smell", "ferment", "pick")]
        body = " ".join([first] + extra)
    if rain_days and not any(k == "trees" for k, _ in hits[:1]):
        body += f" Rain is likely {', '.join(rain_days[:2])}, so keep drying coffee under cover."
    return body
