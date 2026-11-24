"""Stress test: buyers who agree not to compete. Five seeds each: competitive bidding, every buyer at the
opening price, every buyer 10% below it. Prints what farmers sold and earned and what Dure caught."""
import sys, json, collections; import os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dure.sim import Simulator
from dure.integrity import check
out={}
for label,c in (("competitive",None),("all at opening",0.0),("10% below opening",0.10)):
    R=collections.Counter()
    for seed in (3,7,11,23,42):
        s=Simulator(seed=seed, farmers=60, history_weeks=3, plan_first=True, cartel=c); s.run_week(); db=s.rt.db
        au=db.one("SELECT * FROM auctions WHERE kind='main' ORDER BY id DESC LIMIT 1")
        lots=db.q("SELECT * FROM lots WHERE auction_id=?",(au["id"],))
        R["pool"]+=sum(l["kg"] for l in lots); R["sold"]+=sum(l["kg"] for l in lots if l["status"] in ("yes","picked","inspected","settled"))
        pay=db.q("SELECT s.kg,s.amount FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE l.auction_id=?",(au["id"],))
        R["paid"]+=sum(x["amount"] or 0 for x in pay); R["paidkg"]+=sum(x["kg"] or 0 for x in pay)
        R["flag"]+=db.val("SELECT COUNT(*) FROM approvals WHERE action='review_competition' AND params LIKE ?",(f'%"auction_id": {au["id"]}%',)) or 0
        R["held"]+=db.val("SELECT COUNT(*) FROM approvals WHERE action='accept_below_reserve' AND params LIKE ?",(f'%"auction_id": {au["id"]}%',)) or 0
        R["held_refused"]+=db.val("SELECT COUNT(*) FROM approvals WHERE action='accept_below_reserve' AND status='rejected' AND params LIKE ?",(f'%"auction_id": {au["id"]}%',)) or 0
        R["prob"]+=len(check(s.m))
    out[label]=R
for k,R in out.items():
    print(f"{k:20s} sold {R['sold']/R['pool']:.0%}  farmer price ${R['paid']/max(1,R['paidkg']):.2f}  paid ${R['paid']:,.0f}  surveillance flags {R['flag']}/5  below-reserve holds {R['held']} (refused {R['held_refused']})  integrity {R['prob']}")
