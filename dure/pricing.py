"""This week's reference price per grade (the baseline), for the rest of Dure.

The method lives in dure/price_engine.py and is shown step by step on the Price page. This module keeps the
shape older code expects ({"grades": {g: {price, low, high, why, history}}}) and caches the answer while nothing it
depends on has changed.
"""
from __future__ import annotations

from .price_engine import PriceEngine


def _key(m, week_id):
    db = m.db
    return (week_id or m.week()["id"],
            db.val("SELECT COUNT(*) FROM auctions WHERE result IS NOT NULL"),
            db.val("SELECT COALESCE(MAX(id),0) FROM demand"),
            db.val("SELECT COALESCE(MAX(id),0) FROM market_prices"),
            db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE status<>'cancelled'"),
            str(m.grade_weights()))


def estimate(m, week_id: int | None = None, supply: dict | None = None) -> dict:
    cache = m.__dict__.setdefault("_price_cache", {})
    k = _key(m, week_id)
    if k in cache:
        return cache[k]
    full = PriceEngine(m).estimate(week_id)
    out = {"ready": full.get("ready", False), "why": full.get("why"), "grades": {}, "full": full}
    for g, e in (full.get("grades") or {}).items():
        out["grades"][g] = {"price": e["price"], "low": e["low"], "high": e["high"], "history": e["history"],
                            "last": e["last"], "trend_pct": e["trend_pct"],
                            "why": [f"{s['step']}: {s['detail']}" for s in e["steps"]]}
    if len(cache) > 32:
        cache.clear()
    cache[k] = out
    return out


def m_money(v):
    from .market import money
    return money(v)
