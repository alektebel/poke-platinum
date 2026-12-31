"""What a run costs: tokens, seconds and list price of every model call."""
import json
import os

PRICES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "prices.json")))


def price(model, usage):
    """Dollars at list price, or None when the price is not known. `in` includes the cached tokens."""
    if usage.get("usd") is not None:
        return usage["usd"]
    p = PRICES.get("jev" if model.startswith("jev") else model)
    if not p or usage.get("in") is None:
        return None
    cached = usage.get("cached") or 0
    return ((usage["in"] - cached) * p["in"] + cached * p["cached"] + (usage.get("out") or 0) * p["out"]) / 1e6


class Meter:
    def __init__(self):
        self.rows = {}

    def add(self, role, model, usage, seconds, ok=True):
        """Failed calls count too: they are paid as well."""
        usd = price(model, usage or {})
        r = self.rows.setdefault((role, model), {"calls": 0, "failed": 0, "in": 0, "cached": 0, "out": 0, "seconds": 0.0, "usd": 0.0, "unpriced": 0})
        r["calls"] += 1
        r["failed"] += not ok
        for k in ("in", "cached", "out"):
            r[k] += (usage or {}).get(k) or 0
        r["seconds"] = round(r["seconds"] + seconds, 3)
        r["usd"] += usd or 0
        r["unpriced"] += usd is None
        return usd

    def table(self):
        return [{"role": role, "model": model, **r, "usd": round(r["usd"], 6)} for (role, model), r in self.rows.items()]

    def total(self):
        return {"usd": round(sum(r["usd"] for r in self.rows.values()), 6), "unpriced_calls": sum(r["unpriced"] for r in self.rows.values()),
                "calls": sum(r["calls"] for r in self.rows.values()), "thinking_seconds": round(sum(r["seconds"] for r in self.rows.values()), 1)}
