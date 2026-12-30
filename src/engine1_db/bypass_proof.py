"""Engine 1: Direct-DB bypass proof (Gate 3, A2).
Tries to insert bad data straight into the database, skipping the web app.
Every attempt must be REFUSED by a constraint. Run:  python engine1_db/bypass_proof.py
Take a screenshot of the output for the Gate 3 document."""
import os, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
db = sqlite3.connect(":memory:")
db.execute("PRAGMA foreign_keys = ON")
db.executescript(open(os.path.join(HERE, "schema.sql"), encoding="utf-8").read())
db.execute("INSERT INTO users (name, username, password_hash) VALUES ('A','a','x')")
db.execute("INSERT INTO customers (user_id, name) VALUES (1, 'Ravi')")
db.execute("INSERT INTO products (user_id, name, price, quantity) VALUES (1, 'Soap', 38, 5)")
db.execute("INSERT INTO sales (user_id, customer_name, sale_date, total, payment_type) VALUES (1, 'Ravi', '2026-12-10', 38, 'cash')")
db.execute("INSERT INTO credit_transactions (customer_id, amount, date_given, due_date)"
           " VALUES (1, 500, '2026-12-01', '2026-12-10')")

attempts = [
    ("Negative price (CHECK)", "INSERT INTO products (user_id,name,price,quantity) VALUES (1,'Rice',-5,10)"),
    ("Negative quantity (CHECK)", "INSERT INTO products (user_id,name,price,quantity) VALUES (1,'Rice',50,-1)"),
    ("Blank product name (CHECK)", "INSERT INTO products (user_id,name,price,quantity) VALUES (1,'  ',50,1)"),
    ("Product for missing user (FK)", "INSERT INTO products (user_id,name,price,quantity) VALUES (99,'Rice',50,1)"),
    ("Credit for missing customer (FK)", "INSERT INTO credit_transactions (customer_id,amount,date_given,due_date) VALUES (99,100,'2026-12-01','2026-12-05')"),
    ("Invalid status (CHECK)", "UPDATE credit_transactions SET status='maybe' WHERE id=1"),
    ("Overpayment (CHECK)", "UPDATE credit_transactions SET amount_paid=900 WHERE id=1"),
    ("Due date before given date (CHECK)", "INSERT INTO credit_transactions (customer_id,amount,date_given,due_date) VALUES (1,100,'2026-12-10','2026-12-01')"),
    ("Invalid expiry date (CHECK)", "INSERT INTO products (user_id,name,price,quantity,expiry_date) VALUES (1,'Milk',30,1,'not-a-date')"),
    ("Duplicate username (UNIQUE)", "INSERT INTO users (name, username, password_hash) VALUES ('B','a','y')"),
    ("Zero payment (CHECK)", "INSERT INTO payments (transaction_id, amount, paid_on) VALUES (1, 0, '2026-12-05')"),
    ("Payment for missing credit (FK)", "INSERT INTO payments (transaction_id, amount, paid_on) VALUES (99, 50, '2026-12-05')"),
    ("Payment above the credit given (TRIGGER)", "INSERT INTO payments (transaction_id, amount, paid_on) VALUES (1, 900, '2026-12-05')"),
    ("Selling more than the stock (CHECK)", "UPDATE products SET quantity = quantity - 10 WHERE id = 1"),
    ("Bill item with zero quantity (CHECK)", "INSERT INTO sale_items (sale_id, product_id, product_name, unit_price, quantity, line_total) VALUES (1, 1, 'Soap', 38, 0, 0)"),
    ("Bill item for a missing bill (FK)", "INSERT INTO sale_items (sale_id, product_id, product_name, unit_price, quantity, line_total) VALUES (99, 1, 'Soap', 38, 1, 38)"),
    ("Invalid payment type on a bill (CHECK)", "INSERT INTO sales (user_id, customer_name, sale_date, total, payment_type) VALUES (1, 'Ravi', '2026-12-10', 38, 'barter')"),
]
ok = True
for label, sql in attempts:
    try:
        db.execute(sql)
        print(f"FAIL     {label}: bad data was ACCEPTED"); ok = False
    except sqlite3.IntegrityError as e:
        print(f"REFUSED  {label}: {e}")
db.execute("DELETE FROM customers WHERE id=1")
left = db.execute("SELECT COUNT(*) FROM credit_transactions").fetchone()[0]
print(f"\nCASCADE  deleting a customer also removed their credit records (left: {left})")
print("\nRESULT:", "all bad inserts refused" if ok and left == 0 else "CHECK FAILURES ABOVE")
