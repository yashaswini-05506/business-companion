"""Shows which database file the app uses and what is inside it.
Run it from the same folder as app.py:   python check_database.py"""
import os, sqlite3

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "business.db")
print("The app reads this database file:\n  ", path)
if not os.path.exists(path):
    print("\nNOT FOUND. Put business.db in the folder that contains app.py (this folder), then run this again.")
    others = [f for f in os.listdir(os.path.dirname(path)) if f.lower().endswith(".db")]
    if others:
        print("Other .db files here:", ", ".join(others), "-> rename the right one to exactly business.db")
    raise SystemExit
print(f"Found it ({os.path.getsize(path):,} bytes).\n")
con = sqlite3.connect(path)
try:
    users = con.execute("SELECT id, username FROM users ORDER BY id").fetchall()
    print("Accounts in this file:", ", ".join(f"{u} (id {i})" for i, u in users) or "none")
    for uid, name in users:
        n = con.execute("SELECT COUNT(*) FROM products WHERE user_id=?", (uid,)).fetchone()[0]
        print(f"  {name}: {n} products")
except sqlite3.Error as e:
    print("This file is not a Business Companion database:", e)
    raise SystemExit
print("\nLog in with one of the accounts above. An account with 0 products shows an empty Products page.")
