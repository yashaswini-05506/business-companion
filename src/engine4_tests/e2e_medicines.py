"""Engine 4: end-to-end check of every feature using the real medicine list.
Run from the src folder:  python engine4_tests/e2e_medicines.py
Uses a temporary database, so your real business.db is never touched."""
import os, re, sqlite3, sys, tempfile, csv, io
from datetime import date, timedelta
from urllib.parse import unquote
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import app as shop

fd, DB = tempfile.mkstemp(suffix=".db"); os.close(fd)
shop.app.config["DATABASE"] = DB; shop.app.config["TESTING"] = True
shop.init_db()
iso = lambda n: (date.today() + timedelta(days=n)).isoformat()
results = []
def check(feature, name, cond):
    results.append((feature, name, bool(cond)))
def q(sql, *a):
    con = sqlite3.connect(DB); con.row_factory = sqlite3.Row; r = con.execute(sql, a).fetchall(); con.close(); return r
def x(sql, *a):
    con = sqlite3.connect(DB); con.execute(sql, a); con.commit(); con.close()
def pid(name): return q("SELECT id FROM products WHERE name=?", name)[0]["id"]
def wa(html):
    m = re.search(r'href="(https://wa\.me/[^"]+)"', html.decode()); return unquote(m.group(1).split("text=", 1)[1]) if m else ""

c = shop.app.test_client()
# ---------------- Accounts
F = "Accounts"
check(F, "register page opens", c.get("/register").status_code == 200)
check(F, "register a shopkeeper", b"Account created" in c.post("/register", data={"name": "Sindhu Hegde", "username": "sindhu", "password": "sindhu123"}, follow_redirects=True).data)
check(F, "wrong password refused", b"Wrong username" in c.post("/login", data={"username": "sindhu", "password": "nope"}).data)
check(F, "pages need login", shop.app.test_client().get("/products").status_code == 302)
c.post("/login", data={"username": "sindhu", "password": "sindhu123"})
check(F, "login opens dashboard", c.get("/dashboard").status_code == 200)

# ---------------- Medicines
F = "Medicines list"
check(F, "empty account shows the load button", b"Load items" in c.get("/products").data)
r = c.post("/products/import/medicines")
check(F, "one click loads all 77", b"77</strong> products added" in r.data and q("SELECT COUNT(*) n FROM products")[0]["n"] == 77)
check(F, "second click adds nothing", b"0</strong> products added" in c.post("/products/import/medicines").data)
p = q("SELECT * FROM products WHERE name='OROFER-CAPS'")[0]
check(F, "batch, pack, qty, expiry saved", (p["batch_no"], p["pack"], p["quantity"], p["expiry_date"]) == ("E16GK25001", "10'S", 2, "2027-08-31"))
check(F, "48 medicines have batch and expiry", q("SELECT COUNT(*) n FROM products WHERE batch_no IS NOT NULL AND expiry_date IS NOT NULL")[0]["n"] == 48)
check(F, "search by name", b"OROFER-CAPS" in c.get("/products?q=orofer").data)
check(F, "medical categories applied (Iron Supplement, Antibiotic)", (q("SELECT category FROM products WHERE name='OROFER-CAPS'")[0][0], q("SELECT category FROM products WHERE name='ODOXIL 500 TAB'")[0][0]) == ("Iron Supplement", "Antibiotic"))
check(F, "filter by a medical category (Antacid)", b"PANTOP-20MG TAB" in c.get("/products?category=Antacid").data and b"OROFER" not in c.get("/products?category=Antacid").data)
check(F, "9 products carry the Verify formulation note", q("SELECT COUNT(*) n FROM products WHERE notes='Verify formulation'")[0]["n"] == 9)
check(F, "price shows Not set", b"Not set" in c.get("/products").data)

# ---------------- Products edit/add/delete
F = "Products"
def edit(which, **ch):
    p = dict(q("SELECT * FROM products WHERE name=?", which)[0]); p.update(ch)
    return c.post(f"/products/{p['id']}/edit", data={k: ("" if p[k] is None else p[k]) for k in ("name", "category", "price", "quantity", "reorder_level", "expiry_date", "batch_no", "pack")})
prices = {"OROFER-CAPS": (95, 2), "CZ-3 TAB": (40, 4), "CYRA-20MG TAB": (150, 6), "NOBEL SPAS TAB": (80, 3),
          "AMLONG-5MG TAB": (60, 2), "RABEKIND-DSR CAP": (110, 6), "IMOL SUSP": (45, 4), "PANTOP-20MG TAB": (70, 4)}
for n, (pr, qt) in prices.items(): edit(n, price=pr, quantity=qt)
check(F, "edit price and quantity", q("SELECT price, quantity FROM products WHERE name='CZ-3 TAB'")[0][:] == (40.0, 4))
check(F, "rename a product", (edit("ZEROMITE 5% CREAM", name="ZEROMITE 5% CREAM 30GM"), q("SELECT COUNT(*) n FROM products WHERE name='ZEROMITE 5% CREAM 30GM'")[0]["n"] == 1)[1])
c.post("/products/add", data={"name": "Test Syrup", "category": "Medicines", "price": "55", "quantity": "9", "reorder_level": "2", "expiry_date": "", "batch_no": "TS1", "pack": "100ML"})
check(F, "add a product with batch and pack", q("SELECT batch_no, pack FROM products WHERE name='Test Syrup'")[0][:] == ("TS1", "100ML"))
c.post("/products/add", data={"name": "TELMA H", "category": "", "price": "30", "quantity": "5", "reorder_level": "2", "expiry_date": "", "batch_no": "", "pack": "", "notes": ""})
check(F, "a name from the medical list gets its category on Add", q("SELECT category FROM products WHERE name='TELMA H'")[0][0] == "Blood Pressure Medicine")
check(F, "negative price refused", b"non-negative" in c.post("/products/add", data={"name": "Bad", "category": "Medicines", "price": "-5", "quantity": "1", "reorder_level": "1", "expiry_date": ""}).data)
c.post(f"/products/{pid('Test Syrup')}/delete")
check(F, "delete a product", q("SELECT COUNT(*) n FROM products WHERE name='Test Syrup'")[0]["n"] == 0)

# ---------------- Customers
F = "Customers and IDs"
r = c.post("/customers/add", data={"name": "Ramesh Kumar", "phone": "9876543210", "address": "Athani"}, follow_redirects=True)
check(F, "customer gets an ID", b"CUST-0001" in r.data)
for term in ("CUST-0001", "cust1", "1"):
    check(F, f"search '{term}' opens the customer", b"Purchase history" in c.get("/customers", query_string={"q": term}, follow_redirects=True).data)
check(F, "search by name", b"Ramesh" in c.get("/customers?q=ramesh").data)
check(F, "search by phone", b"Ramesh" in c.get("/customers?q=9876543210").data)

# ---------------- Billing (7 medicines on one bill)
F = "Billing"
items = [("OROFER-CAPS", 1), ("CZ-3 TAB", 2), ("CYRA-20MG TAB", 1), ("NOBEL SPAS TAB", 1), ("AMLONG-5MG TAB", 1), ("RABEKIND-DSR CAP", 2), ("IMOL SUSP", 1)]
total = sum(prices[n][0] * k for n, k in items)
r = c.post("/sales/new", data={"customer_id": "1", "payment_type": "cash", "due_date": "", "product_id": [str(pid(n)) for n, _ in items], "quantity": [str(k) for _, k in items]}, follow_redirects=True)
check(F, "7-item bill is created", b"BILL-00001" in r.data and all(n.encode() in r.data for n, _ in items))
check(F, f"total is correct (Rs {total})", f"{total:.2f}".encode() in r.data)
check(F, "stock reduced for every item", all(q("SELECT quantity FROM products WHERE name=?", n)[0]["quantity"] == prices[n][1] - k for n, k in items))
text = wa(r.data)
check(F, "WhatsApp bill has one line per item", text.count("\n") >= 12 and "1. OROFER-CAPS: 1 x ₹95 = ₹95" in text and f"*Total: ₹{total}*" in text)
check(F, "bill shows customer ID", b"CUST-0001" in r.data)
check(F, "bills list shows it", b"BILL-00001" in c.get("/sales").data)
check(F, "customer page shows purchase history", b"CZ-3 TAB x2" in c.get("/customers/1").data)
check(F, "'new sale' opens with the customer chosen", b'value="1" selected' in c.get("/sales/new?customer=1").data)
check(F, "cannot sell more than stock", b"Only" in c.post("/sales/new", data={"customer_id": "", "payment_type": "cash", "due_date": "", "product_id": [str(pid("AMLONG-5MG TAB"))], "quantity": ["99"]}, follow_redirects=True).data)
check(F, "medicine without a price cannot be sold", b"Set a price" in c.post("/sales/new", data={"customer_id": "", "payment_type": "cash", "due_date": "", "product_id": [str(pid("ASTHARID-PLUS TAB"))], "quantity": ["1"]}, follow_redirects=True).data)
edit("CYCLOPAM DROPS", price=50, quantity=2, expiry_date=iso(-1))
check(F, "expired medicine cannot be sold", b"has expired" in c.post("/sales/new", data={"customer_id": "", "payment_type": "cash", "due_date": "", "product_id": [str(pid("CYCLOPAM DROPS"))], "quantity": ["1"]}, follow_redirects=True).data)
check(F, "failed sale saves nothing", q("SELECT COUNT(*) n FROM sales")[0]["n"] == 1)

# ---------------- Credit, payments, receipts
F = "Credit and receipts"
r = c.post("/sales/new", data={"customer_id": "1", "payment_type": "credit", "due_date": iso(3), "product_id": [str(pid("PANTOP-20MG TAB"))], "quantity": ["2"]}, follow_redirects=True)
check(F, "credit bill creates a credit record", b"On credit" in r.data and q("SELECT amount FROM credit_transactions")[0]["amount"] == 140.0)
check(F, "credit bill WhatsApp says pay by date", "On credit. Please pay by" in wa(r.data))
x("UPDATE credit_transactions SET date_given=?, due_date=? WHERE id=1", iso(-10), iso(-3))
c.get("/logout"); c.post("/login", data={"username": "sindhu", "password": "sindhu123"})
d = c.get("/dashboard").data
check(F, "login pop-up lists who has not paid", b"have not paid on time" in d and b"Ramesh Kumar" in d and b"9876543210" in d and b"Not paid" in d)
check(F, "reminders show days overdue", b"3 days overdue" in c.get("/reminders").data)
check(F, "ledger shows Not paid, overdue", b"Not paid, overdue" in c.get("/customers/1").data)
r = c.post("/transactions/1/pay", data={"payment": "40"}, follow_redirects=True)
check(F, "payment creates a receipt (RCPT-00001)", b"RCPT-00001" in r.data and b"Partly paid" in r.data)
t = wa(r.data)
check(F, "WhatsApp payment receipt layout", "Balance pending: ₹100" in t and "*Amount received now: ₹40*" in t)
check(F, "overpayment refused", b"not more than the balance" in c.post("/transactions/1/pay", data={"payment": "500"}, follow_redirects=True).data)
r = c.post("/transactions/1/pay", data={"payment": "100"}, follow_redirects=True)
check(F, "full payment shows Fully paid", b"Fully paid" in r.data)
check(F, "ledger shows Paid", b"Paid" in c.get("/customers/1").data)
check(F, "dashboard lists recent payments", b"Recent payments" in c.get("/dashboard").data and b"Receipt" in c.get("/dashboard").data)

# ---------------- Expiry tracker
F = "Expiry and low stock"
edit("TAZLOC-BETA 50MG TAB", expiry_date=iso(5))
check(F, "medicine expiring in 5 days is in the tracker", b"TAZLOC-BETA" in c.get("/expiry").data)
check(F, "medicine expiring in 2027 is not in the tracker", b"CZ-3 TAB" not in c.get("/expiry").data)
check(F, "already expired medicine is in the tracker", b"CYCLOPAM DROPS" in c.get("/expiry").data)
c.get("/logout"); c.post("/login", data={"username": "sindhu", "password": "sindhu123"})
d = c.get("/dashboard").data; i = d.index(b'id="alert-popup"') if b'id="alert-popup"' in d else -1
check(F, "pop-up warns about going-to-expire medicine", i >= 0 and b"TAZLOC-BETA" in d[i:])
check(F, "low-stock medicine is flagged (OROFER has 1 left)", b"OROFER-CAPS" in c.get("/assistant?q=which products are low").data)

# ---------------- Assistant
F = "Assistant"
for qn, exp in [("price of orofer", "₹95"), ("how much stock does CZ-3 have", "2 in stock"), ("details of CUST-0001", "Ramesh Kumar"),
                ("total sales today", "BILL-00001"), ("recent payments", "RCPT-00001"), ("who has paid", "paid in full"),
                ("show expiry risks", "TAZLOC"), ("how many products do I have", "78"), ("how do I make a bill", "New sale"),
                ("products in Iron Supplement", "OROFER"), ("tell me a joke", "only answer about your shop")]:
    check(F, f"'{qn}'", exp in c.get("/assistant", query_string={"q": qn}).data.decode())

# ---------------- Reports, import, profile
F = "Reports, import, profile"
check(F, "reports page", c.get("/reports").status_code == 200)
check(F, "inventory CSV has the medicines", b"OROFER-CAPS" in c.get("/reports/inventory.csv").data)
check(F, "inventory report shows batch, pack and expiry", all(t in c.get("/reports").data for t in (b"E16GK25001", b"2027-08-31", b"Expiry report")))
check(F, "expiry and sales CSVs download", b"Days left" in c.get("/reports/expiry.csv").data and b"BILL-00001" in c.get("/reports/sales.csv").data)
check(F, "payments CSV downloads", b"Customer" in c.get("/reports/payments.csv").data)
r = c.post("/products/import", data={"file": (io.BytesIO(b"name,batch_no,pack,quantity,price,expiry_date\nNEW MED,B1,10'S,5,20,09/29\n"), "x.csv")}, content_type="multipart/form-data")
check(F, "import any CSV", b"1</strong> products added" in r.data and q("SELECT expiry_date FROM products WHERE name='NEW MED'")[0][0] == "2029-09-30")
c.post("/profile", data={"action": "details", "name": "Sindhu H", "username": "sindhuh"})
check(F, "change name and username", q("SELECT username FROM users")[0][0] == "sindhuh")
c.post("/profile", data={"action": "password", "current": "sindhu123", "new": "newpass1"})
c.get("/logout")
check(F, "log in with the new username and password", c.post("/login", data={"username": "sindhuh", "password": "newpass1"}).status_code == 302)

# ---------------- Data isolation and database rules
F = "Safety"
o = shop.app.test_client(); o.post("/register", data={"name": "Other", "username": "other", "password": "secret1"}); o.post("/login", data={"username": "other", "password": "secret1"})
check(F, "another shopkeeper sees none of these medicines", b"OROFER" not in o.get("/products").data)
check(F, "another shopkeeper cannot open the bill", o.get("/sales/1").status_code == 302)
check(F, "another shopkeeper cannot open the receipt", o.get("/receipts/1").status_code == 302)
check(F, "another shopkeeper cannot open the customer ID", b"Ramesh" not in o.get("/customers?q=CUST-0001", follow_redirects=True).data)
con = sqlite3.connect(DB)
try: con.execute("UPDATE products SET quantity = -3 WHERE id = 1"); ok = False
except sqlite3.IntegrityError: ok = True
check(F, "database itself refuses negative stock", ok)
try: con.execute("INSERT INTO payments (transaction_id, amount, paid_on) VALUES (1, 9999, ?)", (iso(0),)); ok = False
except sqlite3.IntegrityError: ok = True
check(F, "database itself refuses overpayment", ok); con.close()

# ---------------- report
os.remove(DB)
feat = {}
for f, n, ok in results: feat.setdefault(f, []).append((n, ok))
bad = [(f, n) for f, n, ok in results if not ok]
for f, rows in feat.items():
    print(f"\n{f}: {sum(ok for _, ok in rows)}/{len(rows)} passed")
    for n, ok in rows:
        if not ok: print("   FAILED:", n)
print(f"\nTOTAL: {sum(ok for _, _, ok in results)}/{len(results)} checks passed")
