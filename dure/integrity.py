"""End-to-end integrity checks: from an SMS to a lot, a pool, an auction, a settlement and the ledger.

Each check reads the market's own records and returns problems in plain words. Nothing is changed. The simulation's
tests run these after whole weeks (tests/test_integrity.py), and the dashboard can run them at any time, so a broken
link between an SMS and the money it leads to is found by a check, not by a farmer.
"""
from __future__ import annotations

LOT_STATUSES = {"offered", "cancelled", "in_auction", "priced", "yes", "no", "unsold", "carried", "picked", "inspected",
                "rejected", "settled"}
SOLD = ("yes", "picked", "inspected", "settled")
# The GSM 03.38 alphabet every phone reads as plain SMS (160 characters per message). One character outside it
# (a curly quote, a long dash, a degree sign) makes the whole SMS Unicode: 70 characters per message.
GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
           "¿abcdefghijklmnopqrstuvwxyzäöñüà^{}\\[~]|€")


def non_gsm(text: str) -> str:
    """The characters in an SMS that are not in the plain SMS alphabet ('' if none)."""
    return "".join(sorted({c for c in text if c not in GSM7}))


def check(m) -> list[str]:
    db, out = m.db, []

    def bad(msg: str) -> None:
        out.append(msg)

    # 1. lots: what the farmer offered, kept exactly
    for l in db.q("SELECT * FROM lots"):
        c = l["code"]
        if l["status"] not in LOT_STATUSES:
            bad(f"{c}: unknown status {l['status']!r}")
        if not (0 < l["kg"] <= 20000):
            bad(f"{c}: {l['kg']} kg is not a possible offer")
        if l["ask_price"] is not None and not (0.2 <= l["ask_price"] <= 25):
            bad(f"{c}: minimum {l['ask_price']} is not a price per kg of coffee")
        if l["prelim_grade"] not in ("A", "B", "C"):
            bad(f"{c}: grade {l['prelim_grade']!r}")
        if l["status"] in ("priced", "yes", "no", "picked", "inspected", "settled") and not l["offered_price"]:
            bad(f"{c}: {l['status']} without a price")
        if l["status"] in SOLD and not l["auction_id"]:
            bad(f"{c}: sold outside an auction")
    # 2. a farmer's minimum is never broken by an automatic YES
    for l in db.q("SELECT l.code, l.ask_price, l.offered_price, l.farmer_id FROM lots l WHERE l.status IN "
                  "('yes','picked','inspected','settled') AND l.ask_price IS NOT NULL AND l.offered_price < l.ask_price - 1e-6"):
        said = db.val("SELECT COUNT(*) FROM messages m JOIN participants p ON p.phone=m.phone WHERE p.id=? AND "
                      "m.direction='in' AND m.parsed LIKE '%\"intent\": \"yes\"%'", (l["farmer_id"],))   # what Dure read
        if not said:
            bad(f"{l['code']}: sold at {l['offered_price']} below the farmer's minimum {l['ask_price']} without a YES")
    # 3. settlements: one per checked lot, final kg x price
    for s in db.q("SELECT s.*, l.code, l.status AS lot_status, l.final_kg FROM settlements s LEFT JOIN lots l ON l.id=s.lot_id"):
        c = s["code"] or f"settlement {s['id']}"
        if s["lot_status"] not in ("inspected", "settled"):
            bad(f"{c}: paid while the lot is {s['lot_status']}")
        if s["kg"] is None or s["price"] is None or s["amount"] is None:
            bad(f"{c}: settlement incomplete")
            continue
        if abs(s["amount"] - s["kg"] * s["price"]) > 0.01:
            bad(f"{c}: pays {s['amount']} but {s['kg']} kg x {s['price']} = {s['kg'] * s['price']:.2f}")
        if s["final_kg"] is not None and abs(s["kg"] - s["final_kg"]) > 1e-6:
            bad(f"{c}: paid for {s['kg']} kg, checked {s['final_kg']} kg")
    # 4. auctions: buyers never get more coffee than farmers agreed to sell, per grade pool
    for au in db.q("SELECT * FROM auctions WHERE status IN ('confirm','done')"):
        sold = {}
        # a lot refused at the intake check was still agreed and allocated: the buyer is refunded for it, but it
        # counts as sold here (the simulation never refused coffee before its farmers could bring wet beans)
        for l in db.q("SELECT * FROM lots WHERE auction_id=? AND status IN ('yes','picked','inspected','settled','rejected')",
                      (au["id"],)):
            b = m.book_of(l)
            sold[b] = sold.get(b, 0) + (l["kg"] or 0)
        for a in db.q("SELECT book, SUM(kg) kg FROM allocations WHERE auction_id=? AND dropped=0 GROUP BY book", (au["id"],)):
            if au["status"] == "done" and a["kg"] > sold.get(a["book"], 0) + 1e-6:
                bad(f"auction {au['id']} {a['book']}: buyers awarded {a['kg']:.0f} kg, farmers sold {sold.get(a['book'], 0):.0f} kg")
    # 5. money: payouts match settlements, and escrow never pays out more than came in
    for s in db.q("SELECT s.*, l.code FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE s.status='paid'"):
        got = db.val("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind='payout_farmer' AND ref=?", (s["code"],))
        if got and abs(got - s["amount"]) > 0.01:
            bad(f"{s['code']}: ledger paid {got:.2f}, settlement says {s['amount']:.2f}")
    held = db.val("SELECT COALESCE(SUM(CASE WHEN debit='escrow' THEN amount ELSE 0 END) - "
                  "SUM(CASE WHEN credit='escrow' THEN amount ELSE 0 END), 0) FROM ledger")
    if held < -0.01:
        bad(f"escrow is overdrawn by {-held:.2f}")
    # 6. every SMS that came in was handled, and no farmer was sent another person's pickup code
    stuck = db.val("SELECT COUNT(*) FROM messages WHERE direction='in' AND status IN ('error','new')")
    if stuck:
        bad(f"{stuck} incoming SMS were not handled")
    # 7. lot codes are Dure's own bookkeeping: farmers hear about "your 100 kg of grade A coffee" and get a pickup code
    import re
    for r in db.q("SELECT m.text FROM messages m JOIN participants p ON p.phone=m.phone WHERE m.direction='out' "
                  "AND p.role='farmer'"):
        if re.search(r"\bS-\d{4}\b", r["text"] or ""):
            bad(f"a farmer was sent an internal lot code: \u201c{(r['text'] or '')[:60]}\u201d")
            break
    return out
