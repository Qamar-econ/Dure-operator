"""Money: invoices, escrow and payouts, kept as a ledger.

How money moves in a deal
  1. Buyers confirm their awards and pay a deposit (guardrails.deposit_rate of the goods value).
  2. Before pickup, each buyer prepays the rest of the estimated invoice into escrow:
       goods (awarded kg x clearing price) + freight share (truck cost x the buyer's share of kg)
       + Dure's service fee (billing.service_fee_rate x goods). Farmers pay nothing.
  3. After the intake check the invoice is final: goods follow the checked kg and grades. The difference is
     refunded to, or charged to, the buyer.
  4. From escrow: farmers are paid for their checked lots, drivers for delivered jobs, and Dure keeps its fee.
     Every payout is approved by a person (the AI prepares the batch).
  5. A buyer who walks away loses the deposit; it goes first to the farmers whose lots were dropped.

The ledger is append-only: each row moves an amount between two named accounts.
  buyer:<id>      what a buyer owes (positive) or has prepaid (negative)
  escrow          money held for the deal
  farmer:<id>     paid to a farmer;  driver:<id> paid to a driver;  dure:fees  Dure's revenue
"""
from __future__ import annotations

from .clock import iso

LEDGER_SQL = """
CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY,
  created_at TEXT, auction_id INTEGER,
  debit TEXT NOT NULL, credit TEXT NOT NULL,      -- money moves from credit to debit
  amount REAL NOT NULL CHECK (amount > 0),
  kind TEXT NOT NULL,                              -- invoice | deposit | prepay | refund | payout_farmer | payout_driver
                                                   -- | fee | forfeit | subscription
  ref TEXT, by_user TEXT
);
"""


def ensure(db) -> None:
    with db.lock:
        db.conn.executescript(LEDGER_SQL)


def post(m, debit: str, credit: str, amount: float, kind: str, auction_id: int | None = None, ref: str = "",
         by_user: str = "") -> None:
    amount = round(float(amount), 2)
    if amount <= 0:
        return
    m.db.x("INSERT INTO ledger(created_at,auction_id,debit,credit,amount,kind,ref,by_user) VALUES(?,?,?,?,?,?,?,?)",
           (m.nows(), auction_id, debit, credit, amount, kind, ref[:80], by_user[:40]))


def balance(m, account: str, auction_id: int | None = None) -> float:
    q = "SELECT COALESCE(SUM(CASE WHEN debit=? THEN amount ELSE -amount END),0) FROM ledger WHERE (debit=? OR credit=?)"
    args = [account, account, account]
    if auction_id is not None:
        q += " AND auction_id=?"
        args.append(auction_id)
    return round(m.db.val(q, args), 2)


def _deal_freight(m, auction_id: int) -> float:
    from .web.views import _jobs_for
    codes = {r["code"] for r in m.db.q("SELECT code FROM lots WHERE auction_id=?", (auction_id,))}
    total = 0.0
    for j in _jobs_for(m.db, codes):
        if j["status"] in ("awarded", "accepted", "picking", "delivered") and j["price"]:
            share = sum(m.db.val("SELECT kg FROM lots WHERE code=?", (c,)) or 0 for s in j["stops"] for c in s["lots"]
                        if c in codes) / max(1.0, j["total_kg"])
            total += j["price"] * min(1.0, share)
    return round(total, 2)


def _apportion(total: float, weights: dict) -> dict:
    """Split an amount in cents by weight so that the parts add up exactly to the rounded total."""
    w = sum(weights.values()) or 1.0
    exact = {k: total * v / w * 100 for k, v in weights.items()}
    cents = {k: int(v + 1e-9) for k, v in exact.items()}
    short = round(total * 100) - sum(cents.values())
    for k in sorted(exact, key=lambda k: exact[k] - cents[k], reverse=True)[:max(0, short)]:
        cents[k] += 1
    return {k: c / 100 for k, c in cents.items()}


def invoices(m, auction_id: int) -> list[dict]:
    """One invoice per buyer for a deal: estimate until the intake check, final after it."""
    db = m.db
    b = m.s.billing
    allocs = db.q("SELECT a.*, p.name FROM allocations a JOIN participants p ON p.id=a.buyer_id WHERE a.auction_id=? "
                  "AND a.dropped=0 AND a.confirmed=1 AND a.kg>0", (auction_id,))
    # buyers who paid in but whose whole award the farmers kept (0 kg) still need an invoice: with nothing to buy,
    # their balance is a refund. Leaving them out left their prepayment in escrow with no refund ever raised.
    paid_in = {int(r["credit"].split(":")[1]): r["amt"] for r in db.q(
        "SELECT credit, SUM(amount) amt FROM ledger WHERE auction_id=? AND debit='escrow' AND credit LIKE 'buyer:%' "
        "GROUP BY credit", (auction_id,))}
    if not allocs and not paid_in:
        return []
    freight = _deal_freight(m, auction_id) if b.freight_paid_by == "buyer" and allocs else 0.0
    total_kg = sum(a["kg"] for a in allocs) or 1.0
    lots = db.q("SELECT * FROM lots WHERE auction_id=?", (auction_id,))
    checked = {l["id"]: l for l in lots if l["status"] in ("inspected", "settled", "rejected")}
    pending = [l for l in lots if l["status"] in ("yes", "picked")]
    by_book: dict[str, list] = {}
    for a in allocs:
        by_book.setdefault(a["book"], []).append(a)
    out = {}
    parts: dict = {}
    for book, rows in by_book.items():
        book_kg = sum(a["kg"] for a in rows) or 1.0
        book_lots = [l for l in lots if m.book_of(l) == book]
        # final goods value of the book: checked lots at their settlement value (grade-adjusted), rest estimated
        final_val = sum((db.val("SELECT amount FROM settlements WHERE lot_id=?", (l["id"],)) or 0) for l in book_lots
                        if l["id"] in checked)
        est_rest = sum(l["kg"] * (l["offered_price"] or 0) for l in book_lots if l in pending)
        all_checked = not any(l in pending for l in book_lots)
        # pay as bid: each buyer's part of the product follows what they bid for it (kg x their own price), not
        # their kg alone. The intake check's changes (weight, grade) scale every buyer's part alike, so together
        # they are still exactly what the farmers are paid out of escrow.
        bid_val = sum(a["kg"] * a["price"] for a in rows)
        for a in rows:
            share = (a["kg"] * a["price"] / bid_val) if bid_val > 0 else a["kg"] / book_kg
            inv = out.setdefault(a["buyer_id"], {"buyer_id": a["buyer_id"], "buyer": a["name"], "kg": 0.0, "goods": 0.0,
                                                 "final": True, "deposit_paid": bool(a["deposit_received"])})
            inv["kg"] += a["kg"]
            v = share * (final_val + est_rest) if (final_val or est_rest) else a["kg"] * a["price"]
            inv["goods"] += v
            parts.setdefault(book, {})[a["buyer_id"]] = parts.get(book, {}).get(a["buyer_id"], 0.0) + v
            inv["final"] = inv["final"] and all_checked and bool(final_val)
    # round each buyer's goods to the cent so that together they are exactly the deal's goods value (largest
    # remainder): rounded one by one they could fall a cent short of what the farmers are paid out of escrow
    # Done per product, so a product that is final keeps its cents when another product's estimate still moves.
    if out:
        total_c = {bid: 0 for bid in out}
        for book, exact in parts.items():
            target = round(sum(exact.values()) * 100)
            cents = {bid: int(v * 100 + 1e-9) for bid, v in exact.items()}
            short = target - sum(cents.values())
            for bid in sorted(exact, key=lambda k: (exact[k] * 100 - cents[k], -k), reverse=True)[:max(0, short)]:
                cents[bid] += 1
            for bid, c in cents.items():
                total_c[bid] += c
        for bid, inv in out.items():
            inv["goods_exact"] = total_c[bid] / 100
        fr = _apportion(freight, {bid: inv["kg"] for bid, inv in out.items()})
        for bid, inv in out.items():
            inv["freight_exact"] = fr[bid]
    for bid in paid_in:
        if bid not in out:
            name = db.val("SELECT name FROM participants WHERE id=?", (bid,)) or f"buyer {bid}"
            out[bid] = {"buyer_id": bid, "buyer": name, "kg": 0.0, "goods": 0.0, "final": True, "deposit_paid": True,
                        "goods_exact": 0.0, "freight_exact": 0.0}
    res = []
    for bid, inv in out.items():
        inv["goods"] = inv.pop("goods_exact", round(inv["goods"], 2))
        inv["freight"] = inv.pop("freight_exact", round(freight * inv["kg"] / total_kg, 2))
        inv["fee"] = round(inv["goods"] * b.service_fee_rate, 2)
        inv["total"] = round(inv["goods"] + inv["freight"] + inv["fee"], 2)
        inv["deposit"] = round(inv["goods"] * m.s.guardrails.deposit_rate, 2)
        inv["received"] = round(
            m.db.val("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE auction_id=? AND credit=? AND debit='escrow'",
                     (auction_id, f"buyer:{bid}")) - m.db.val(
                "SELECT COALESCE(SUM(amount),0) FROM ledger WHERE auction_id=? AND debit=? AND credit='escrow'",
                (auction_id, f"buyer:{bid}")), 2)
        inv["balance"] = round(inv["total"] - inv["received"], 2)       # > 0: buyer still owes; < 0: refund due
        inv["status"] = ("settled" if inv["final"] and abs(inv["balance"]) < 0.01 else
                         "refund due" if inv["balance"] < -0.01 else
                         "prepaid" if inv["balance"] <= 0.01 else
                         "deposit paid" if inv["received"] >= inv["deposit"] - 0.01 and inv["received"] > 0 else "unpaid")
        res.append(inv)
    return sorted(res, key=lambda r: r["buyer"])


def record_receipt(m, auction_id: int, buyer_id: int, amount: float, method: str, by_user: str = "") -> None:
    post(m, "escrow", f"buyer:{buyer_id}", amount, "prepay", auction_id, method, by_user)
    a = m.db.one("SELECT * FROM allocations WHERE auction_id=? AND buyer_id=? AND dropped=0", (auction_id, buyer_id))
    if a:
        inv = next((i for i in invoices(m, auction_id) if i["buyer_id"] == buyer_id), None)
        if inv and inv["received"] >= inv["deposit"] - 0.01:
            m.db.x("UPDATE allocations SET deposit_received=1 WHERE auction_id=? AND buyer_id=?", (auction_id, buyer_id))


def refund(m, auction_id: int, buyer_id: int, amount: float, by_user: str = "") -> None:
    post(m, f"buyer:{buyer_id}", "escrow", amount, "refund", auction_id, "refund of overpayment", by_user)


def escrow(m, auction_id: int) -> float:
    return balance(m, "escrow", auction_id)


def pay_farmers(m, settlement_ids: list[int], method: str, by_user: str = "") -> int:
    n = 0
    for sid in settlement_ids:
        s = m.db.one("SELECT s.*, l.auction_id, l.code FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE s.id=?", (sid,))
        if not s or s["status"] in ("paid", "disputed"):
            continue
        if escrow(m, s["auction_id"]) + 0.01 < s["amount"]:      # a cent of rounding is tolerated
            continue                       # never pay out money the buyers have not paid in
        post(m, f"farmer:{s['farmer_id']}", "escrow", s["amount"], "payout_farmer", s["auction_id"], s["code"], by_user)
        m.mark_paid(sid, method)
        n += 1
    return n


def job_deal(m, job_code: str) -> int | None:
    import json
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (job_code,))
    codes = [c for s in json.loads(j["stops"]) for c in s["lots"]] if j else []
    return m.db.val("SELECT auction_id FROM lots WHERE code=?", (codes[0],)) if codes else None


def pay_driver(m, job_code: str, by_user: str = "") -> bool:
    """Pays a delivered truck job from its deal's escrow, only if the escrow holds enough."""
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (job_code,))
    if not j or not j["price"] or m.db.val("SELECT 1 FROM ledger WHERE kind='payout_driver' AND ref=?", (job_code,)):
        return False
    au = job_deal(m, job_code)
    if au is None or escrow(m, au) + 0.01 < j["price"]:
        return False
    post(m, f"driver:{j['driver_id']}", "escrow", j["price"], "payout_driver", au, job_code, by_user)
    return True


def take_fees(m, auction_id: int, by_user: str = "") -> None:
    for inv in invoices(m, auction_id):
        # the fee comes out of what the buyer actually paid in, once the invoice is final and paid
        if inv["final"] and inv["received"] >= inv["total"] - 0.01 and not m.db.val("SELECT 1 FROM ledger WHERE kind='fee' AND auction_id=? AND ref=?",
                                         (auction_id, f"buyer:{inv['buyer_id']}")):
            # a cent the buyer is short (the final invoice moved by rounding after the prepayment) comes out of
            # Dure's fee, never out of the farmers' money
            fee = round(inv["fee"] - max(0.0, inv["total"] - inv["received"]), 2)
            post(m, "dure:fees", "escrow", fee, "fee", auction_id, f"buyer:{inv['buyer_id']}", by_user)


def forfeit_deposit(m, auction_id: int, buyer_id: int, dropped_farmers: list[int]) -> float:
    """A buyer who walked away: the deposit is shared among the farmers whose lots were dropped."""
    held = m.db.val("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE auction_id=? AND credit=? AND debit='escrow'",
                    (auction_id, f"buyer:{buyer_id}"))
    if held <= 0:
        return 0.0
    if dropped_farmers:
        each = round(held / len(dropped_farmers), 2)
        for f in dropped_farmers:
            post(m, f"farmer:{f}", "escrow", each, "forfeit", auction_id, f"buyer:{buyer_id} deposit")
    else:
        post(m, "dure:fees", "escrow", held, "forfeit", auction_id, f"buyer:{buyer_id} deposit")
    return held


def deal_money(m, auction_id: int) -> dict:
    """Flows for the money chart of one deal."""
    rows = m.db.q("SELECT kind, debit, credit, SUM(amount) amt FROM ledger WHERE auction_id=? GROUP BY kind, debit, credit",
                  (auction_id,))
    inflow = sum(r["amt"] for r in rows if r["debit"] == "escrow")
    out = {k: round(sum(r["amt"] for r in rows if r["kind"] == k), 2)
           for k in ("payout_farmer", "payout_driver", "fee", "refund", "forfeit")}
    inv = invoices(m, auction_id)
    return {"in": round(inflow, 2), "out": out, "escrow": escrow(m, auction_id), "invoices": inv,
            "invoiced": round(sum(i["total"] for i in inv), 2), "refund_why": refund_reasons(m, auction_id)}


def refund_reasons(m, auction_id: int) -> list[str]:
    """Why buyers got money back on a deal, in the operator's words: buyers prepay the estimate before pickup, and
    the intake check (and farmers who did not hand over) can only lower it. Counts and kg, not dollars: each buyer's
    refund is their own pay-as-bid share of these."""
    db = m.db
    lots = db.q("SELECT l.*, i.grade AS checked FROM lots l LEFT JOIN inspections i ON i.id=(SELECT MAX(id) FROM inspections "
                "WHERE lot_id=l.id) WHERE l.auction_id=?", (auction_id,))
    out = []
    rej = [l for l in lots if l["status"] == "rejected"]
    if rej:
        out.append(f"{len(rej)} lot{'s' if len(rej) != 1 else ''} refused at the intake check ({sum(l['kg'] or 0 for l in rej):g} kg)")
    order = {"A": 0, "B": 1, "C": 2}
    down = [l for l in lots if l["checked"] and l["prelim_grade"] in order and l["checked"] in order
            and order[l["checked"]] > order[l["prelim_grade"]]]
    if down:
        out.append(f"{len(down)} lot{'s' if len(down) != 1 else ''} checked a grade lower than offered")
    chk = [l for l in lots if l["status"] in ("inspected", "settled") and l["final_kg"] is not None and l["kg"]]
    said, got = sum(l["kg"] for l in chk), sum(l["final_kg"] for l in chk)
    if said and got < said * 0.995:
        out.append(f"{said - got:g} kg less on the scale than declared ({(said - got) / said:.0%})")
    noshow = [l for l in lots if l["status"] == "no" and db.val(
        "SELECT 1 FROM reputation_events WHERE participant_id=? AND kind='no_show' AND note=?", (l["farmer_id"], l["code"]))]
    if noshow:
        out.append(f"{len(noshow)} farmer{'s' if len(noshow) != 1 else ''} not at the pickup point after saying yes "
                   f"({sum(l['kg'] or 0 for l in noshow):g} kg)")
    return out



def economics(m) -> dict:
    """Is Dure paying for itself? Fees and subscriptions against SMS cost, per week."""
    db = m.db
    b = m.s.billing
    weeks = []
    for w in reversed(db.q("SELECT * FROM weeks ORDER BY id DESC LIMIT 12")):
        aus = [a["id"] for a in db.q("SELECT id FROM auctions WHERE week_id=?", (w["id"],))]
        fees = db.val(f"SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind IN ('fee') AND auction_id IN "
                      f"({','.join('?' * len(aus)) or 'NULL'})", aus) if aus else 0.0
        due = sum(i["fee"] for a in aus for i in invoices(m, a))
        nxt = db.one("SELECT anchor FROM weeks WHERE id>? ORDER BY id LIMIT 1", (w["id"],))
        sms = db.val("SELECT COUNT(*) FROM messages WHERE direction='out' AND created_at>=? AND created_at<?",
                     (w["anchor"], nxt["anchor"] if nxt else "9999"))
        subs = db.val("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE kind='subscription' AND created_at>=? AND created_at<?",
                      (w["anchor"], nxt["anchor"] if nxt else "9999"))
        goods = db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE week_id=?", (w["id"],))
        weeks.append({"week": w["label"], "fees": round(max(fees, due), 2), "subscriptions": round(subs, 2),
                      "sms": sms, "sms_cost": round(sms * b.sms_cost, 2), "farmer_income": round(goods, 2),
                      "net": round(max(fees, due) + subs - sms * b.sms_cost, 2)})
    return {"weeks": weeks, "fee_rate": b.service_fee_rate, "monthly_fee": b.buyer_monthly_fee, "sms_cost": b.sms_cost}


def live(m, weeks: int = 4) -> dict:
    """What the operator needs to act on in money right now, and whose money escrow is holding.

    Escrow belongs to someone: farmers whose lots are checked but not yet paid, drivers whose trucks delivered,
    buyers who paid more than their final invoice (refund due), and Dure's fee not yet taken. Whatever is left is
    money for coffee not yet checked (buyers' prepayments). Buyers who still owe are listed with what they owe."""
    db = m.db
    aus = db.q("SELECT a.id, w.label wk FROM auctions a JOIN weeks w ON w.id=a.week_id ORDER BY a.id DESC LIMIT ?", (weeks * 2,))
    deals, todo = [], []
    tot = {"farmers": 0.0, "drivers": 0.0, "refunds": 0.0, "fees": 0.0, "held": 0.0, "buyers_owe": 0.0}
    for a in aus:
        aid, label = a["id"], f"{a['wk']}-{a['id']}"
        held = escrow(m, aid)
        inv = invoices(m, aid)
        if not inv and abs(held) < 0.01:
            continue
        rows = db.q("SELECT kind, SUM(amount) amt FROM ledger WHERE auction_id=? GROUP BY kind", (aid,))
        got = {r["kind"]: r["amt"] for r in rows}
        far = db.q("SELECT s.amount, s.status FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE l.auction_id=? AND s.status NOT IN ('paid','disputed')", (aid,))
        owed_f = round(sum(x["amount"] for x in far), 2)
        codes = {r["code"] for r in db.q("SELECT code FROM lots WHERE auction_id=?", (aid,))}
        from .web.views import _jobs_for
        owed_d = round(sum(j["price"] or 0 for j in _jobs_for(db, codes) if j["status"] == "delivered"
                           and not db.val("SELECT 1 FROM ledger WHERE kind='payout_driver' AND ref=?", (j["code"],))), 2)
        refunds = round(sum(-i["balance"] for i in inv if i["balance"] < -0.01 and i["final"]), 2)
        owe = [(i["buyer"], round(i["balance"], 2)) for i in inv if i["balance"] > 0.01]
        fees_due = round(max(0.0, sum(i["fee"] for i in inv) - (got.get("fee") or 0)), 2)
        d = {"id": aid, "label": label, "invoiced": round(sum(i["total"] for i in inv), 2), "received": round(got.get("prepay") or 0, 2),
             "paid_farmers": round(got.get("payout_farmer") or 0, 2), "paid_drivers": round(got.get("payout_driver") or 0, 2),
             "fee": round(got.get("fee") or 0, 2), "refunded": round((got.get("refund") or 0) + (got.get("forfeit") or 0), 2),
             "held": held, "owed_farmers": owed_f, "farmers_waiting": len(far), "owed_drivers": owed_d, "refunds_due": refunds,
             "fees_due": fees_due, "buyers_owe": round(sum(x[1] for x in owe), 2)}
        deals.append(d)
        for k, v in (("farmers", owed_f), ("drivers", owed_d), ("refunds", refunds), ("fees", fees_due), ("held", held), ("buyers_owe", d["buyers_owe"])):
            tot[k] += v
        if owed_f > 0.01:
            todo.append({"kind": "farmers", "deal": aid, "label": label, "amount": owed_f, "text": f"Pay {len(far)} farmer{'s' if len(far) != 1 else ''}"})
        if owed_d > 0.01:
            todo.append({"kind": "drivers", "deal": aid, "label": label, "amount": owed_d, "text": "Pay the driver"})
        for name, bal in owe:
            todo.append({"kind": "buyer_owes", "deal": aid, "label": label, "amount": bal, "text": f"{name} still owes"})
        for i in inv:
            if i["balance"] < -0.01 and i["final"]:
                todo.append({"kind": "refund", "deal": aid, "label": label, "amount": round(-i["balance"], 2), "text": f"Refund {i['buyer']}"})
    tot = {k: round(v, 2) for k, v in tot.items()}
    # what escrow holds that is nobody's yet: prepayments for coffee still to be checked
    tot["prepaid"] = round(max(0.0, tot["held"] - tot["farmers"] - tot["drivers"] - tot["refunds"] - tot["fees"]), 2)
    return {"deals": deals, "todo": todo, "totals": tot}
