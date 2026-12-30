"""Engine 2: the business rules, written as small pure functions.

They never touch the database or the web. Engine 3 (the routes) asks a question, Engine 2 answers,
and Engine 1 (the database) stores the result. All dates are ISO text such as 2026-12-16.
"""
from datetime import date


def days_until(iso_date, today_iso):
    """Days from today to iso_date. Negative means the date has passed."""
    return (date.fromisoformat(iso_date) - date.fromisoformat(today_iso)).days


def days_overdue(due_iso, today_iso):
    """Days past the due date. Positive means late."""
    return (date.fromisoformat(today_iso) - date.fromisoformat(due_iso)).days


def stock_status(quantity, reorder_level):
    """'out' at 0, 'low' at or below the reorder level, otherwise 'ok'."""
    if quantity <= 0:
        return "out"
    if quantity <= reorder_level:
        return "low"
    return "ok"


def expiry_status(days_left, window):
    """'expired' before today, 'soon' within the window (today counts), otherwise 'ok'."""
    if days_left < 0:
        return "expired"
    if days_left <= window:
        return "soon"
    return "ok"


def credit_state(amount, paid):
    """'paid', 'partly paid' or 'not paid' for one credit record."""
    if paid >= amount - 0.001:
        return "paid"
    return "partly paid" if paid > 0 else "not paid"


def check_payment(amount, already_paid, payment):
    """None when the payment is allowed, otherwise the message to show."""
    if payment <= 0 or payment > amount - already_paid + 0.001:
        return "Payment must be above 0 and not more than the balance."
    return None


def check_sale_line(name, quantity, stock, price, expiry_iso, today_iso):
    """None when this line can be sold, otherwise the message to show. Checked in this order:
    expired, price not set, not enough stock."""
    if expiry_iso and expiry_iso < today_iso:
        return f"{name} has expired and cannot be sold."
    if price <= 0:
        return f"Set a price for {name} before selling it."
    if quantity > stock:
        return f"Only {stock} of {name} in stock."
    return None
