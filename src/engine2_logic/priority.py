"""Engine 2: ranks everything that needs the shopkeeper's attention, most urgent first.

Each problem gets a key (tier, detail, name). The MinHeap always returns the smallest key first.
Tiers, from most to least urgent:
    0 expired medicine   1 overdue payment   2 expiring soon   3 out of stock   4 low stock
Inside a tier: the longest expired, the most days overdue, the soonest expiry and the lowest stock come first.
"""
from . import rules
from .min_heap import MinHeap

LABELS = {"expired": "Expired", "overdue": "Overdue", "soon": "Expiring", "out": "Out of stock", "low": "Low stock"}
COLOURS = {"expired": "red", "overdue": "red", "soon": "amber", "out": "red", "low": "amber"}


def _problem(kind, title, detail, target, target_id):
    return {"kind": kind, "label": LABELS[kind], "colour": COLOURS[kind], "title": title,
            "detail": detail, "target": target, "id": target_id}


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def attention_list(products, credits, today_iso, window, limit=8):
    """products: dicts with id, name, quantity, reorder_level, expiry_date.
    credits: overdue dicts with customer_id, name, balance, days, state.
    Returns (the `limit` most urgent problems, how many problems there are in total)."""
    pairs = []
    for p in products:
        name = p["name"]
        if p.get("expiry_date"):
            days = rules.days_until(p["expiry_date"], today_iso)
            status = rules.expiry_status(days, window)
            if status == "expired":
                pairs.append(((0, days, name.lower()), _problem(
                    "expired", name, f"Expired {_plural(-days, 'day')} ago. Remove from sale.", "product", p["id"])))
            elif status == "soon":
                when = "today" if days == 0 else f"in {_plural(days, 'day')}"
                pairs.append(((2, days, name.lower()), _problem("soon", name, f"Expires {when}.", "product", p["id"])))
        stock = rules.stock_status(p["quantity"], p["reorder_level"])
        if stock == "out":
            pairs.append(((3, 0, name.lower()), _problem("out", name, "None left. Reorder.", "product", p["id"])))
        elif stock == "low":
            pairs.append(((4, p["quantity"], name.lower()), _problem(
                "low", name, f"{p['quantity']} left (reorder at {p['reorder_level']}).", "product", p["id"])))
    for c in credits:
        pairs.append(((1, -c["days"], c["name"].lower()), _problem(
            "overdue", c["name"], f"{c['state']}: owes ₹{c['balance']:,.0f}, {_plural(c['days'], 'day')} overdue.",
            "customer", c["customer_id"])))
    heap = MinHeap.from_pairs(pairs)
    top = [heap.pop()[1] for _ in range(min(limit, len(heap)))]
    return top, len(pairs)
