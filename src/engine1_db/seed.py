"""Engine 1: seed demo data. Run from the src folder:
    python engine1_db/seed.py                      -> account demo / demo123
    python engine1_db/seed.py sindhu mypassword    -> account sindhu / mypassword
Creates the account with realistic products, customers and credit records."""
import os, sqlite3, sys
from datetime import date, timedelta
from werkzeug.security import generate_password_hash

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "..", "business.db")
username = sys.argv[1].strip().lower() if len(sys.argv) > 1 else "demo"
password = sys.argv[2] if len(sys.argv) > 2 else "demo123"
today = date.today()
d = lambda n: (today + timedelta(days=n)).isoformat()

db = sqlite3.connect(DB)
db.execute("PRAGMA foreign_keys = ON")
db.executescript(open(os.path.join(HERE, "schema.sql"), encoding="utf-8").read())
if len(password) < 6:
    raise SystemExit("Password needs at least 6 characters.")
if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
    raise SystemExit(f"User '{username}' already exists. Delete business.db to start fresh.")
uid = db.execute("INSERT INTO users (name, username, password_hash) VALUES (?,?,?)",
                 (username.capitalize(), username, generate_password_hash(password))).lastrowid
products = [  # name, category, price, qty, reorder, expiry
    ("Rice 5kg", "Groceries", 320, 40, 10, None), ("Sugar 1kg", "Groceries", 45, 4, 10, None),
    ("Milk 1L", "Dairy", 30, 3, 8, d(5)), ("Curd 500g", "Dairy", 28, 15, 5, d(-1)),
    ("Bread", "Snacks", 35, 12, 6, d(15)), ("Biscuits", "Snacks", 20, 60, 15, d(120)),
    ("Soap", "Personal Care", 38, 25, 10, None), ("Detergent 1kg", "Household", 110, 5, 8, None),
    ("Notebook", "Stationery", 40, 50, 10, None), ("Cold Drink 1L", "Beverages", 65, 30, 12, d(90)),
]
db.executemany("INSERT INTO products (user_id,name,category,price,quantity,reorder_level,expiry_date)"
               " VALUES (?,?,?,?,?,?,?)", [(uid, *p) for p in products])
custs = [("Ramesh Kumar", "9876543210", "Hubballi"), ("Sneha Patil", "9845012345", "Dharwad"),
         ("Manoj K.", "9900123456", "Hubballi"), ("Anita Rao", "9811122233", "Gadag")]
cids = [db.execute("INSERT INTO customers (user_id,name,phone,address) VALUES (?,?,?,?)",
                   (uid, *c)).lastrowid for c in custs]
credits = [(cids[0], 2400, 0, -20, -5), (cids[1], 1250, 250, -10, 2),
           (cids[2], 850, 0, -3, 12), (cids[3], 600, 600, -30, -10)]
for cid, amt, paid, given, due in credits:
    tid = db.execute("INSERT INTO credit_transactions (customer_id,amount,amount_paid,date_given,due_date,status)"
                     " VALUES (?,?,?,?,?,?)",
                     (cid, amt, paid, d(given), d(due), "paid" if paid >= amt else "pending")).lastrowid
    if paid:   # keep a payment record so a receipt exists for it
        db.execute("INSERT INTO payments (transaction_id, amount, paid_on) VALUES (?,?,?)",
                   (tid, paid, d(given + 5)))
# one demo bill with 5 items (a walk-in customer paying cash)
prices = {r[0]: (r[1], r[2]) for r in db.execute("SELECT name, id, price FROM products WHERE user_id=?", (uid,))}
bill = [("Rice 5kg", 1), ("Sugar 1kg", 2), ("Soap", 2), ("Biscuits", 3), ("Notebook", 2)]
total = sum(prices[n][1] * q for n, q in bill)
sid = db.execute("INSERT INTO sales (user_id,customer_name,sale_date,total,payment_type) VALUES (?,?,?,?,?)",
                 (uid, "Walk-in customer", d(-2), total, "cash")).lastrowid
db.executemany("INSERT INTO sale_items (sale_id,product_id,product_name,unit_price,quantity,line_total) VALUES (?,?,?,?,?,?)",
               [(sid, prices[n][0], n, prices[n][1], q, prices[n][1] * q) for n, q in bill])
db.commit()
print(f"Seeded. Log in with username '{username}' and password '{password}'.")
