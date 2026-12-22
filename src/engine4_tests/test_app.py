"""Engine 4: automated tests. Run from the src folder:  python engine4_tests/test_app.py
Uses a temporary database, so your real business.db is never touched."""
import csv, io, os, sqlite3, sys, tempfile, unittest
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import app as shop

iso = lambda n: (date.today() + timedelta(days=n)).isoformat()


class ShopTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db"); os.close(fd)
        shop.app.config["DATABASE"] = self.path
        shop.app.config["TESTING"] = True
        shop.init_db()
        self.c = shop.app.test_client()
        self.register_login(self.c, "owner")

    def tearDown(self):
        os.remove(self.path)

    def register_login(self, c, user):
        c.post("/register", data={"name": user, "username": user, "password": "secret1"})
        c.post("/login", data={"username": user, "password": "secret1"})

    def add_product(self, name="Rice", price="60", qty="10", reorder="5", expiry="", c=None):
        return (c or self.c).post("/products/add", data={
            "name": name, "category": "Groceries", "price": price, "quantity": qty,
            "reorder_level": reorder, "expiry_date": expiry}, follow_redirects=True)

    def insert_credit(self, customer_id=1, amount="500", given=-9, due=-2):
        """A credit record as a credit bill leaves it (the ledger form no longer types one in)."""
        con = sqlite3.connect(self.path)
        con.execute("INSERT INTO credit_transactions (customer_id,amount,date_given,due_date) VALUES (?,?,?,?)",
                    (customer_id, float(amount), iso(given), iso(due)))
        con.commit(); con.close()

    def add_credit(self, amount="500", given=-9, due=-2):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "98765", "address": "x"})
        self.insert_credit(1, amount, given, due)

    # --- TC-01..03 authentication (FR-01, FR-13)
    def test_login_required(self):
        r = shop.app.test_client().get("/dashboard")
        self.assertEqual(r.status_code, 302)

    def test_wrong_password_refused(self):
        c = shop.app.test_client()
        r = c.post("/login", data={"username": "owner", "password": "wrong"})
        self.assertIn(b"Wrong username or password", r.data)

    def test_duplicate_username_refused(self):
        r = shop.app.test_client().post("/register", data={"name": "x", "username": "owner", "password": "secret1"})
        self.assertIn(b"already taken", r.data)

    # --- TC-04..07 products: normal, boundary, negative (FR-02, FR-03)
    def test_add_product(self):
        self.assertIn(b"Product added", self.add_product().data)

    def test_negative_price_refused(self):
        self.assertIn(b"valid, non-negative", self.add_product(price="-1").data)

    def test_negative_quantity_refused(self):
        self.assertIn(b"valid, non-negative", self.add_product(qty="-1").data)

    def test_zero_quantity_allowed(self):
        self.assertIn(b"Product added", self.add_product(qty="0").data)

    # --- TC-08..10 low stock boundary 4 / 5 / 6 with reorder level 5 (FR-04..06)
    def test_low_stock_boundary(self):
        for name, qty in [("Four", "4"), ("Five", "5"), ("Six", "6")]:
            self.add_product(name=name, qty=qty)
        page = self.c.get("/assistant?q=low").data
        self.assertIn(b"Four", page); self.assertIn(b"Five", page); self.assertNotIn(b"Six", page)

    # --- TC-11..13 expiry boundary 14 / 15 / 16 days
    def test_expiry_boundary(self):
        for name, days in [("D14", 14), ("D15", 15), ("D16", 16)]:
            self.add_product(name=name, expiry=iso(days))
        page = self.c.get("/expiry").data
        self.assertIn(b"D14", page); self.assertIn(b"D15", page); self.assertNotIn(b"D16", page)

    # --- TC-14..18 credit ledger (FR-07..10)
    def test_credit_and_overdue_reminder(self):
        self.add_credit()
        page = self.c.get("/reminders").data
        self.assertIn(b"Not paid", page); self.assertIn(b"2 days overdue", page)
        self.assertIn(b"98765", page)

    def test_popup_shows_unpaid_customer_details(self):
        self.add_credit()
        self.c.get("/logout")
        self.c.post("/login", data={"username": "owner", "password": "secret1"})
        page = self.c.get("/dashboard").data
        self.assertIn(b"have not paid on time", page)
        self.assertIn(b"Ramesh", page); self.assertIn(b"98765", page); self.assertIn(b"Not paid", page)

    def test_partly_paid_label(self):
        self.add_credit()
        self.c.post("/transactions/1/pay", data={"payment": "200"})
        self.assertIn(b"Partly paid", self.c.get("/reminders").data)

    def test_credit_bill_refuses_a_due_date_in_the_past(self):
        self.add_product(name="Rice", price="60", qty="10")
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "98765", "address": "x"})
        page = self.sell(["1"], ["1"], ptype="credit", customer="1", due=iso(-3)).data
        self.assertIn(b"due date that is today or later", page)

    def test_partial_then_full_payment(self):
        self.add_credit()
        self.c.post("/transactions/1/pay", data={"payment": "200"})
        self.assertIn(b"300.00", self.c.get("/customers").data)
        self.c.post("/transactions/1/pay", data={"payment": "300"})
        self.assertIn(b"Paid", self.c.get("/customers/1").data)

    def test_overpayment_refused(self):
        self.add_credit()
        r = self.c.post("/transactions/1/pay", data={"payment": "999"}, follow_redirects=True)
        self.assertIn(b"not more than the balance", r.data)

    def test_delete_customer_cascades(self):
        self.add_credit()
        self.c.post("/customers/1/delete")
        with shop.app.app_context():
            n = shop.get_db().execute("SELECT COUNT(*) FROM credit_transactions").fetchone()[0]
        self.assertEqual(n, 0)

    # --- TC-19a..f receipts and paid status
    def test_payment_generates_receipt(self):
        self.add_credit()
        r = self.c.post("/transactions/1/pay", data={"payment": "200"}, follow_redirects=True)
        self.assertIn(b"RCPT-00001", r.data); self.assertIn(b"Ramesh", r.data)
        self.assertIn(b"300.00", r.data); self.assertIn(b"Partly paid", r.data)

    def test_full_payment_shows_paid_everywhere(self):
        self.add_credit()
        self.c.post("/transactions/1/pay", data={"payment": "500"})
        self.assertIn(b"Fully paid", self.c.get("/receipts/1").data)
        self.assertIn(b"Paid", self.c.get("/customers/1").data)
        self.assertIn(b"All paid", self.c.get("/customers").data)
        self.assertIn(b"Recent payments", self.c.get("/dashboard").data)

    def test_not_paid_label_on_ledger(self):
        self.add_credit()
        self.assertIn(b"Not paid, overdue", self.c.get("/customers/1").data)

    def test_whatsapp_link_only_for_valid_phone(self):
        self.c.post("/customers/add", data={"name": "Sneha", "phone": "9845012345", "address": "x"})
        self.insert_credit(1, 100, -1, 5)
        self.c.post("/transactions/1/pay", data={"payment": "40"})
        self.assertIn(b"https://wa.me/919845012345", self.c.get("/receipts/1").data)
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "98765", "address": "x"})
        self.insert_credit(2, 500, -9, -2)
        self.c.post("/transactions/2/pay", data={"payment": "50"})   # 5-digit phone: no WhatsApp link
        self.assertNotIn(b'href="https://wa.me/', self.c.get("/receipts/2").data)

    def test_other_user_cannot_open_my_receipt(self):
        self.add_credit()
        self.c.post("/transactions/1/pay", data={"payment": "100"})
        other = shop.app.test_client(); self.register_login(other, "intruder")
        self.assertEqual(other.get("/receipts/1").status_code, 302)

    def test_db_refuses_overpayment_directly(self):
        self.add_credit()
        con = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO payments (transaction_id, amount, paid_on) VALUES (1, 900, ?)", (iso(0),))
        con.close()

    # --- TC-19g assistant answers questions about the shop's own data
    def ask(self, q):
        return self.c.get("/assistant", query_string={"q": q}).data.decode()

    def test_assistant_answers_shop_questions(self):
        self.add_product(name="Milk", price="30", qty="3", reorder="5", expiry=iso(5))
        self.c.post("/products/add", data={"name": "Rice", "category": "Groceries", "price": "320",
                                           "quantity": "40", "reorder_level": "10", "expiry_date": ""})
        self.add_credit()                                   # Ramesh owes 500, overdue
        self.c.post("/transactions/1/pay", data={"payment": "200"})
        cases = {
            "how many products do I have": "2 products",
            "price of milk": "₹30",
            "how much stock does rice have": "40 in stock",
            "products in Groceries": "Rice",
            "most expensive product": "Rice",
            "which products are low": "Milk",
            "show expiry risks": "Milk",
            "total stock value": "₹12,890",
            "how much does Ramesh owe": "₹300",
            "who has not paid": "Ramesh",
            "who has overdue credit": "Ramesh",
            "who owes the most": "Ramesh",
            "total pending credit": "₹300",
            "recent payments": "RCPT-00001",
            "how many customers": "1 customers",
            "summary of my shop": "Shop summary",
            "how do I give credit": "selling on credit",
            "where are reports": "Reports",
            "how to get a receipt": "receipt",
            "what can you do": "What I can answer",
        }
        for q, expected in cases.items():
            self.assertIn(expected, self.ask(q), f"question: {q}")

    def test_assistant_lists_paid_customers(self):
        self.add_credit()
        self.c.post("/transactions/1/pay", data={"payment": "500"})
        self.assertIn("paid in full", self.ask("who has paid"))

    def test_assistant_refuses_other_topics(self):
        for q in ["tell me a joke", "what is the weather", "who is the prime minister"]:
            self.assertIn("only answer about your shop", self.ask(q), q)

    # --- TC-19h billing: one customer buys several items, one bill
    def five_products(self):
        for name, price in [("Alpha", "10"), ("Bravo", "20"), ("Charlie", "30"), ("Delta", "40"), ("Echo", "50")]:
            self.add_product(name=name, price=price, qty="10", reorder="2")

    def sell(self, ids, qtys, ptype="cash", customer="", due=""):
        return self.c.post("/sales/new", data={"customer_id": customer, "payment_type": ptype, "due_date": due,
                                               "product_id": ids, "quantity": qtys}, follow_redirects=True)

    def stock(self, pid):
        con = sqlite3.connect(self.path)
        n = con.execute("SELECT quantity FROM products WHERE id=?", (pid,)).fetchone()[0]
        con.close(); return n

    def bills(self):
        con = sqlite3.connect(self.path)
        n = con.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        con.close(); return n

    def test_five_item_bill_with_total_and_stock_reduced(self):
        self.five_products()
        r = self.sell(["1", "2", "3", "4", "5"], ["1", "2", "1", "3", "1"])
        for text in (b"BILL-00001", b"Alpha", b"Bravo", b"Charlie", b"Delta", b"Echo", b"250.00", b"Paid in cash"):
            self.assertIn(text, r.data)
        self.assertEqual([self.stock(i) for i in range(1, 6)], [9, 8, 9, 7, 9])

    def test_blank_lines_skipped_and_duplicate_products_merged(self):
        self.five_products()
        r = self.sell(["1", "", "1", ""], ["1", "", "2", ""])
        self.assertIn(b"30.00", r.data); self.assertEqual(self.stock(1), 7); self.assertEqual(r.data.count(b"<td>Alpha</td>"), 1)

    def test_not_enough_stock_refused(self):
        self.five_products()
        r = self.sell(["1"], ["99"])
        self.assertIn(b"Only 10 of Alpha", r.data); self.assertEqual(self.bills(), 0); self.assertEqual(self.stock(1), 10)

    def test_bad_line_saves_nothing(self):
        self.five_products()
        self.sell(["1", "2"], ["3", "99"])             # first line is fine, second has too much
        self.assertEqual(self.bills(), 0); self.assertEqual(self.stock(1), 10)

    def test_empty_and_invalid_bills_refused(self):
        self.five_products()
        self.assertIn(b"at least one item", self.sell([""], [""]).data)
        self.assertIn(b"whole-number quantity", self.sell(["1"], ["0"]).data)
        self.assertEqual(self.bills(), 0)

    def test_expired_product_cannot_be_sold(self):
        self.add_product(name="Old milk", expiry=iso(-1))
        self.assertIn(b"has expired", self.sell(["1"], ["1"]).data); self.assertEqual(self.bills(), 0)

    def test_credit_sale_creates_credit_record(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        r = self.sell(["2", "3"], ["2", "1"], ptype="credit", customer="1", due=iso(10))
        self.assertIn(b"On credit", r.data); self.assertIn(b"70.00", r.data); self.assertIn(b"wa.me/919876543210", r.data)
        ledger = self.c.get("/customers/1").data
        self.assertIn(b"Not paid", ledger); self.assertIn(b"70.00", ledger)

    def test_credit_sale_needs_customer_and_due_date(self):
        self.five_products()
        self.assertIn(b"needs a customer", self.sell(["1"], ["1"], ptype="credit").data)
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "98765", "address": "x"})
        self.assertIn(b"needs a customer", self.sell(["1"], ["1"], ptype="credit", customer="1", due=iso(-1)).data)
        self.assertEqual(self.bills(), 0)

    def test_bills_list_and_assistant(self):
        self.five_products()
        self.sell(["1"], ["2"])
        self.assertIn(b"BILL-00001", self.c.get("/sales").data)
        self.assertIn("BILL-00001", self.ask("total sales today"))

    def test_other_user_cannot_open_my_bill(self):
        self.five_products(); self.sell(["1"], ["1"])
        other = shop.app.test_client(); self.register_login(other, "intruder")
        self.assertEqual(other.get("/sales/1").status_code, 302)

    def test_db_refuses_negative_stock_directly(self):
        self.five_products()
        con = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("UPDATE products SET quantity = quantity - 50 WHERE id = 1")
        con.close()

    # --- TC-19i customer ID, search by ID, customer page with purchases
    def test_customer_gets_id_and_search_by_id_opens_details(self):
        r = self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "Hubballi"}, follow_redirects=True)
        self.assertIn(b"CUST-0001", r.data)
        for q in ("CUST-0001", "cust1", "1"):
            page = self.c.get("/customers", query_string={"q": q}, follow_redirects=True).data
            self.assertIn(b"Ramesh", page); self.assertIn(b"Hubballi", page); self.assertIn(b"Purchase history", page)

    def test_search_by_name_and_phone_still_work(self):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        self.assertIn(b"Ramesh", self.c.get("/customers?q=rames").data)
        self.assertIn(b"Ramesh", self.c.get("/customers?q=9876543210").data)

    def test_customer_page_lists_what_he_bought(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        page = self.c.get("/sales/new?customer=1").data
        self.assertIn(b'value="1" selected', page)
        self.sell(["1", "2", "3"], ["1", "2", "1"], customer="1")
        page = self.c.get("/customers/1").data
        for text in (b"Alpha x1", b"Bravo x2", b"Charlie x1", b"BILL-00001", b"CUST-0001", b"New sale for this customer"):
            self.assertIn(text, page)
        self.assertIn(b"CUST-0001", self.c.get("/sales/1").data)

    def test_assistant_finds_customer_by_id(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        self.sell(["1"], ["2"], customer="1")
        answer = self.ask("details of CUST-0001")
        self.assertIn("Ramesh", answer); self.assertIn("Bought 1 time", answer)

    def test_other_shopkeeper_cannot_open_my_customer_by_id(self):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        other = shop.app.test_client(); self.register_login(other, "intruder")
        page = other.get("/customers?q=CUST-0001", follow_redirects=True).data
        self.assertNotIn(b"Ramesh", page)

    # --- TC-19j WhatsApp bill and receipt are laid out line by line
    def whatsapp_text(self, page):
        import re
        from urllib.parse import unquote
        link = re.search(r'href="(https://wa\.me/[^"]+)"', page.decode()).group(1)
        return unquote(link.split("text=", 1)[1])

    def test_whatsapp_bill_is_a_proper_receipt(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        page = self.sell(["1", "2"], ["7", "1"], customer="1").data
        text = self.whatsapp_text(page)
        lines = text.split("\n")
        self.assertGreaterEqual(len(lines), 10)
        for expected in ("Bill BILL-00001", "Customer: Ramesh (CUST-0001)", "1. Alpha: 7 x ₹10 = ₹70",
                         "2. Bravo: 1 x ₹20 = ₹20", "*Total: ₹90*", "Paid in cash", "Thank you for shopping with us!"):
            self.assertIn(expected, lines, expected)
        self.assertNotIn(" from owner on ", text)

    def test_whatsapp_credit_bill_shows_pay_by_date(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        page = self.sell(["1"], ["2"], ptype="credit", customer="1", due=iso(10)).data
        self.assertIn("On credit. Please pay by", self.whatsapp_text(page))

    def test_whatsapp_payment_receipt_layout(self):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        self.insert_credit(1, 500, -9, -2)
        page = self.c.post("/transactions/1/pay", data={"payment": "200"}, follow_redirects=True).data
        lines = self.whatsapp_text(page).split("\n")
        for expected in ("Payment receipt RCPT-00001", "Received from: Ramesh (CUST-0001)", "Credit total: ₹500",
                         "*Amount received now: ₹200*", "Balance pending: ₹300"):
            self.assertIn(expected, lines, expected)

    # --- TC-19k importing a medicine stock list (CSV)
    def import_csv(self, text):
        return self.c.post("/products/import", data={"file": (io.BytesIO(text.encode()), "stock.csv")},
                           content_type="multipart/form-data")

    def db_rows(self, sql, *args):
        con = sqlite3.connect(self.path); rows = con.execute(sql, args).fetchall(); con.close(); return rows

    def test_import_reads_batch_pack_quantity_and_month_year_expiry(self):
        r = self.import_csv("name,category,batch_no,pack,quantity,price,expiry_date\n"
                            "OROFER-CAPS,Medicines,E16GK25001,10'S,2,,08/27\nCZ-3 TAB,Medicines,JC01994,10'S,4,12.5,2029-06-30\n")
        self.assertIn(b"2</strong> products added", r.data)
        self.assertEqual(self.db_rows("SELECT quantity, batch_no, pack, expiry_date, price FROM products WHERE name='OROFER-CAPS'"),
                         [(2, "E16GK25001", "10'S", "2027-08-31", 0.0)])
        self.assertEqual(self.db_rows("SELECT price FROM products WHERE name='CZ-3 TAB'"), [(12.5,)])

    def test_import_twice_skips_duplicates_and_reports_bad_rows(self):
        text = "name,quantity\nRice,5\nSugar,abc\n"
        r1 = self.import_csv(text)
        self.assertIn(b"1</strong> products added", r1.data); self.assertIn(b"Row 3 (Sugar)", r1.data)
        r2 = self.import_csv(text)
        self.assertIn(b"0</strong> products added", r2.data); self.assertIn(b"1 skipped", r2.data)
        self.assertEqual(self.db_rows("SELECT COUNT(*) FROM products"), [(1,)])

    def test_import_needs_name_column_and_csv_file(self):
        self.assertIn(b"needs a column called name", self.import_csv("price\n5\n").data)
        r = self.c.post("/products/import", data={"file": (io.BytesIO(b"x"), "stock.txt")}, content_type="multipart/form-data")
        self.assertIn(b"Choose a .csv file", r.data)

    def test_product_without_price_cannot_be_sold_until_priced(self):
        self.import_csv("name,quantity,price\nCZ-3 TAB,5,\n")
        self.assertIn(b"Not set", self.c.get("/products").data)
        self.assertIn(b"Set a price for CZ-3 TAB", self.sell(["1"], ["1"]).data)
        self.c.post("/products/1/edit", data={"name": "CZ-3 TAB", "category": "Medicines", "price": "15", "quantity": "5",
                                              "reorder_level": "2", "expiry_date": "", "batch_no": "JC01994", "pack": "10'S"})
        self.assertIn(b"BILL-00001", self.sell(["1"], ["1"]).data)

    def test_the_real_medicine_list_imports(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine1_db", "data", "medicines_from_invoices.csv")
        raw = open(path, encoding="utf-8").read()
        expected = len(list(csv.DictReader(io.StringIO(raw))))
        self.assertEqual(expected, 77)
        r = self.import_csv(raw)
        self.assertIn(f"{expected}</strong> products added".encode(), r.data)
        self.assertEqual(self.db_rows("SELECT quantity, batch_no, pack, expiry_date FROM products WHERE name='OROFER-CAPS'"),
                         [(2, "E16GK25001", "10'S", "2027-08-31")])
        self.assertEqual(self.db_rows("SELECT COUNT(*) FROM products WHERE batch_no IS NOT NULL")[0][0], 48)
        self.assertIn("batch E16GK25001", self.ask("tell me about orofer"))

    def test_old_database_gets_the_new_columns(self):
        fd, old = tempfile.mkstemp(suffix=".db"); os.close(fd)
        con = sqlite3.connect(old)
        con.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, category TEXT, price REAL, quantity INTEGER, reorder_level INTEGER, expiry_date TEXT)")
        con.commit(); con.close()
        keep = shop.app.config["DATABASE"]; shop.app.config["DATABASE"] = old
        try:
            shop.init_db()
            con = sqlite3.connect(old)
            cols = [r[1] for r in con.execute("PRAGMA table_info(products)")]; con.close()
        finally:
            shop.app.config["DATABASE"] = keep; os.remove(old)
        self.assertIn("batch_no", cols); self.assertIn("pack", cols); self.assertIn("notes", cols)

    # --- TC-19l one-click load of the bundled medicine list
    def test_one_click_loads_all_medicines(self):
        self.assertIn(b"Load items", self.c.get("/products").data)
        r = self.c.post("/products/import/medicines")
        self.assertIn(b"77</strong> products added", r.data)
        self.assertEqual(self.db_rows("SELECT COUNT(*) FROM products"), [(77,)])
        self.assertEqual(self.db_rows("SELECT quantity, batch_no, expiry_date FROM products WHERE name='CZ-3 TAB'"),
                         [(4, "JC01994", "2029-06-30")])
        self.assertIn(b"OROFER-CAPS", self.c.get("/products?category=Iron Supplement").data)

    def test_loading_medicines_twice_adds_nothing_new(self):
        self.c.post("/products/import/medicines")
        r = self.c.post("/products/import/medicines")
        self.assertIn(b"0</strong> products added", r.data); self.assertIn(b"77 skipped", r.data)
        self.assertEqual(self.db_rows("SELECT COUNT(*) FROM products"), [(77,)])

    def test_medicines_go_only_to_my_account(self):
        self.c.post("/products/import/medicines")
        other = shop.app.test_client(); self.register_login(other, "intruder")
        self.assertNotIn(b"OROFER", other.get("/products").data)

    def test_load_medicines_needs_login(self):
        self.assertEqual(shop.app.test_client().post("/products/import/medicines").status_code, 302)

    # --- TC-19m edit the details of many products on one page
    def test_bulk_page_saves_prices_and_quantities_for_many_products(self):
        self.c.post("/products/import/medicines")
        ids = [r[0] for r in self.db_rows("SELECT id FROM products ORDER BY id LIMIT 3")]
        data = {"id": [str(i) for i in ids]}
        for n, i in enumerate(ids):
            data.update({f"price_{i}": str(10 * (n + 1)), f"quantity_{i}": str(5 + n), f"reorder_{i}": "2",
                         f"expiry_{i}": "", f"batch_{i}": f"B{n}", f"pack_{i}": "10'S"})
        r = self.c.post("/products/bulk", data=data, follow_redirects=True)
        self.assertIn(b"3 products updated", r.data)
        self.assertEqual(self.db_rows("SELECT price, quantity, batch_no FROM products WHERE id=?", ids[1]), [(20.0, 6, "B1")])
        self.assertIn(b"1 product", self.c.post("/products/bulk", data={**data, f"price_{ids[0]}": "11"}, follow_redirects=True).data)

    def test_bulk_page_filters_products_without_a_price(self):
        self.c.post("/products/import/medicines")
        self.assertIn(b"OROFER-CAPS", self.c.get("/products/bulk?missing=price").data)
        pid_ = self.db_rows("SELECT id FROM products WHERE name='OROFER-CAPS'")[0][0]
        self.c.post("/products/bulk", data={"id": [str(pid_)], f"price_{pid_}": "95", f"quantity_{pid_}": "2",
                                            f"reorder_{pid_}": "2", f"expiry_{pid_}": "", f"batch_{pid_}": "", f"pack_{pid_}": ""})
        self.assertNotIn(b"OROFER-CAPS", self.c.get("/products/bulk?missing=price").data)

    def test_bulk_page_one_bad_value_saves_nothing(self):
        self.five_products()
        data = {"id": ["1", "2"]}
        for i, price in (("1", "99"), ("2", "-5")):
            data.update({f"price_{i}": price, f"quantity_{i}": "3", f"reorder_{i}": "1", f"expiry_{i}": "", f"batch_{i}": "", f"pack_{i}": ""})
        r = self.c.post("/products/bulk", data=data)
        self.assertIn(b"Nothing was saved", r.data); self.assertIn(b'value="99"', r.data)       # typed values stay on the page
        self.assertEqual(self.db_rows("SELECT price FROM products WHERE id=1"), [(10.0,)])

    def test_bulk_page_cannot_change_another_shopkeepers_product(self):
        self.five_products()
        other = shop.app.test_client(); self.register_login(other, "intruder")
        r = other.post("/products/bulk", data={"id": ["1"], "price_1": "1", "quantity_1": "1", "reorder_1": "1",
                                               "expiry_1": "", "batch_1": "", "pack_1": ""})
        self.assertIn(b"not found", r.data)
        self.assertEqual(self.db_rows("SELECT price FROM products WHERE id=1"), [(10.0,)])

    # --- TC-19n reports show every medicine detail
    def test_reports_show_batch_pack_expiry_and_have_new_csvs(self):
        self.c.post("/products/import/medicines")
        page = self.c.get("/reports").data
        for text in (b"OROFER-CAPS", b"E16GK25001", b"10&#39;S", b"2027-08-31", b"Expiry report", b"Sales report", b"77</strong> products"):
            self.assertIn(text, page)
        inv = self.c.get("/reports/inventory.csv").data.decode()
        self.assertIn("Name,Category,Pack,Batch,Price,Quantity,Reorder level,Expiry date,Stock value", inv)
        self.assertIn("OROFER-CAPS,Iron Supplement,10'S,E16GK25001,0.0,2,2,2027-08-31", inv)
        exp = self.c.get("/reports/expiry.csv").data.decode()
        self.assertIn("Name,Pack,Batch,Quantity,Expiry date,Days left,Status", exp); self.assertEqual(exp.count("\n"), 1 + 48)
        self.assertLess(exp.index("ECOSPRIN-AV 75/20 CAP"), exp.index("PANTOP-20MG TAB"))       # soonest expiry first

    def test_expiry_report_marks_expired_and_expiring_soon(self):
        self.add_product(name="Old", expiry=iso(-2)); self.add_product(name="Soon", expiry=iso(5)); self.add_product(name="Later", expiry=iso(200))
        exp = self.c.get("/reports/expiry.csv").data.decode()
        self.assertIn("Old,,,10,", exp); self.assertIn(",Expired", exp); self.assertIn(",Expiring soon", exp); self.assertIn(",OK", exp)

    def test_sales_report_and_csv(self):
        self.five_products()
        self.sell(["1", "2"], ["2", "1"])
        self.assertIn(b"BILL-00001", self.c.get("/reports").data)
        csv_text = self.c.get("/reports/sales.csv").data.decode()
        self.assertIn("Bill,Date,Customer,Items,Total,Payment", csv_text)
        self.assertIn("BILL-00001", csv_text); self.assertIn("Alpha x2; Bravo x1", csv_text); self.assertIn("40.0,cash", csv_text)

    def test_dashboard_offers_the_medicine_list_when_shop_is_empty(self):
        self.assertIn(b"Load items", self.c.get("/dashboard").data)
        self.c.post("/products/import/medicines")
        self.assertNotIn(b"Your shop has no products yet", self.c.get("/dashboard").data)

    # --- TC-19o a browser still logged in after the database was replaced
    def stale_browser(self):
        c = shop.app.test_client()
        with c.session_transaction() as s:
            s["user_id"] = 99; s["name"] = "Ghost"
        return c

    def test_stale_login_is_sent_to_the_login_page_not_a_database_error(self):
        c = self.stale_browser()
        r = c.post("/products/import/medicines", follow_redirects=True)
        self.assertNotIn(b"FOREIGN KEY", r.data); self.assertIn(b"login has expired", r.data); self.assertIn(b"Log in", r.data)
        self.assertEqual(self.stale_browser().get("/dashboard").status_code, 302)
        self.assertEqual(self.stale_browser().post("/products/add", data={"name": "x"}).status_code, 302)

    def test_login_page_forgets_a_stale_login(self):
        page = self.stale_browser().get("/login").data
        self.assertNotIn(b"Log out", page); self.assertIn(b"Create an account", page)

    def test_after_logging_in_again_the_medicines_load(self):
        c = self.stale_browser()
        c.get("/login")
        c.post("/register", data={"name": "New", "username": "fresh", "password": "secret1"})
        c.post("/login", data={"username": "fresh", "password": "secret1"})
        self.assertIn(b"77</strong> products added", c.post("/products/import/medicines").data)

    # --- TC-19p medical categories from the Word list
    def category_of(self, name):
        return self.db_rows("SELECT category, notes FROM products WHERE name=?", name)[0]

    def test_medical_categories_and_notes_are_applied_on_load(self):
        self.c.post("/products/import/medicines")
        self.assertEqual(self.category_of("OROFER-CAPS"), ("Iron Supplement", None))
        self.assertEqual(self.category_of("DOXY 1 LDR FORTE CAP"), ("Antibiotic", None))
        self.assertEqual(self.category_of("ECOSPRIN GOLD10 CAP"), ("Blood Thinner / Cholesterol", None))
        self.assertEqual(self.category_of("RESPIRA + SYRUP"), ("Respiratory Medicine", None))
        self.assertEqual(self.category_of("NUFORCE POWDER"), ("Antifungal", "Verify formulation"))
        self.assertEqual(self.category_of("CZ-3 TAB"), ("Medicines", "Verify formulation"))
        self.assertEqual(self.db_rows("SELECT COUNT(*) FROM products WHERE notes='Verify formulation'"), [(9,)])   # the 9 the Word list marks

    def test_category_filter_and_dropdown_use_the_medical_categories(self):
        self.c.post("/products/import/medicines")
        page = self.c.get("/products?category=Antacid").data
        for name in (b"PANTOP-20MG TAB", b"RACIPER D 40 MG", b"CYRA-20MG TAB", b"RABEKIND-DSR CAP"):
            self.assertIn(name, page)
        self.assertNotIn(b"OROFER-CAPS", page)
        self.assertIn(b"Blood Pressure Medicine", self.c.get("/products/add").data)
        self.assertIn(b"Verify formulation", self.c.get("/products").data)

    def test_loading_again_fills_old_categories_but_keeps_my_own(self):
        self.c.post("/products/import/medicines")
        con = sqlite3.connect(self.path)
        con.execute("UPDATE products SET category='Medicines', notes=NULL WHERE name='OROFER-CAPS'")     # an account loaded before categories existed
        con.execute("UPDATE products SET category='My shelf A' WHERE name='CZ-3 TAB'")                    # a category I chose myself
        con.commit(); con.close()
        r = self.c.post("/products/import/medicines")
        self.assertIn(b"1</strong> medicines you already had", r.data)
        self.assertEqual(self.category_of("OROFER-CAPS")[0], "Iron Supplement")
        self.assertEqual(self.category_of("CZ-3 TAB")[0], "My shelf A")
        self.assertEqual(self.category_of("CZ-3 TAB")[1], "Verify formulation")
        self.assertIn(b"My shelf A", self.c.get("/products/add").data)

    def test_note_field_saves_and_shows(self):
        self.c.post("/products/add", data={"name": "Mystery", "category": "Medicines", "price": "5", "quantity": "1",
                                           "reorder_level": "1", "expiry_date": "", "batch_no": "", "pack": "", "notes": "Check the pack"})
        self.assertEqual(self.db_rows("SELECT notes FROM products WHERE name='Mystery'"), [("Check the pack",)])
        self.assertIn(b"Check the pack", self.c.get("/products").data)

    def test_assistant_lists_products_by_medical_category(self):
        self.c.post("/products/import/medicines")
        answer = self.ask("products in Antacid")
        self.assertIn("PANTOP-20MG TAB", answer); self.assertNotIn("OROFER", answer)
        self.assertIn("note: Verify formulation", self.ask("tell me about nuforce"))

    # --- TC-19q the profile page says which database file is in use
    def test_profile_shows_database_file_and_product_count(self):
        self.c.post("/products/import/medicines")
        page = self.c.get("/profile").data
        self.assertIn(b"Database file in use", page); self.assertIn(self.path.encode(), page)
        self.assertIn(b"<strong>77</strong> products", page)

    # --- TC-19r the medical list is used when a product is added
    def add_named(self, name, category="", **extra):
        data = {"name": name, "category": category, "price": "10", "quantity": "3", "reorder_level": "1",
                "expiry_date": "", "batch_no": "", "pack": "", "notes": ""}
        data.update(extra)
        return self.c.post("/products/add", data=data, follow_redirects=True)

    def test_name_in_the_list_gets_its_category_and_note_automatically(self):
        r = self.add_named("PANTOP-20MG TAB")
        self.assertIn(b"Category set to Antacid from your medical list", r.data)
        self.assertEqual(self.category_of("PANTOP-20MG TAB"), ("Antacid", None))
        self.add_named("nuforce   powder")                       # capital letters and extra spaces do not matter
        self.assertEqual(self.category_of("nuforce   powder"), ("Antifungal", "Verify formulation"))

    def test_a_category_chosen_by_hand_is_kept(self):
        self.add_named("PANTOP-20MG TAB", category="Household")
        self.assertEqual(self.category_of("PANTOP-20MG TAB"), ("Household", None))

    def test_name_not_in_the_list_with_automatic_category_becomes_other(self):
        r = self.add_named("Brand new tonic")
        self.assertNotIn(b"medical list", r.data)
        self.assertEqual(self.category_of("Brand new tonic")[0], "Other")

    def test_add_page_offers_the_list_and_all_its_categories(self):
        page = self.c.get("/products/add").data
        for text in (b'list="known-names"', b"PANTOP-20MG TAB", b"Thyroid Medicine", b"Automatic (from your medical list", b"Antacid"):
            self.assertIn(text, page)
        self.assertNotIn(b"Thyroid Medicine", self.c.get("/products").data)      # the filter lists only categories you really use

    def test_edit_page_has_no_automatic_option(self):
        self.add_named("PANTOP-20MG TAB")
        self.assertNotIn(b"Automatic (from your medical list", self.c.get("/products/1/edit").data)

    def test_import_without_a_category_column_uses_the_list(self):
        self.import_csv("name,quantity\nTELMA H,5\nCONCOR 5 TAB,2\nUnknown thing,1\n")
        self.assertEqual(self.category_of("TELMA H")[0], "Blood Pressure Medicine")
        self.assertEqual(self.category_of("CONCOR 5 TAB")[0], "Blood Pressure Medicine")
        self.assertEqual(self.category_of("Unknown thing")[0], "Other")

    # --- TC-19s the WhatsApp panel shows the exact message and lets you type any number
    def test_bill_page_shows_the_exact_message_with_the_customer_number(self):
        self.five_products()
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        page = self.sell(["1", "2"], ["2", "1"], customer="1").data.decode()
        for text in ('id="wa-panel"', 'id="wa-msg"', 'value="9876543210"', "Items:", "1. Alpha: 2 x ₹10 = ₹20", "2. Bravo: 1 x ₹20 = ₹20",
                     "*Total: ₹40*", "Customer: Ramesh (CUST-0001)", 'id="wa-copy"', 'id="wa-send"'):
            self.assertIn(text, page)

    def test_walk_in_bill_has_the_panel_with_an_empty_number_box(self):
        self.five_products()
        page = self.sell(["1"], ["1"]).data.decode()
        self.assertIn('id="wa-msg"', page); self.assertIn('id="wa-num" value=""', page)
        self.assertIn("No mobile number is saved", page); self.assertNotIn('href="https://wa.me/', page)

    def test_payment_receipt_page_has_the_same_panel(self):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        self.insert_credit(1, 500, -9, -2)
        page = self.c.post("/transactions/1/pay", data={"payment": "200"}, follow_redirects=True).data.decode()
        for text in ('id="wa-panel"', "Payment receipt RCPT-00001", "*Amount received now: ₹200*", 'value="9876543210"', 'id="wa-copy"'):
            self.assertIn(text, page)

    # --- TC-19t Engine 2 priority list on the dashboard and in the assistant
    def test_dashboard_ranks_what_needs_attention(self):
        self.add_product(name="Out one", qty="0", reorder="2")
        self.add_product(name="Low one", qty="1", reorder="2")
        self.add_product(name="Soon one", expiry=iso(4))
        self.add_product(name="Expired one", expiry=iso(-3))
        self.add_credit()
        page = self.c.get("/dashboard").data.decode()
        self.assertIn("Needs attention first", page)
        order = [page.index(f"<strong>{name}</strong>") for name in ("Expired one", "Ramesh", "Soon one", "Out one", "Low one")]
        self.assertEqual(order, sorted(order))

    def test_dashboard_says_when_nothing_needs_attention(self):
        self.add_product(name="Fine", qty="50", reorder="2")
        self.assertIn("Nothing needs attention right now", self.c.get("/dashboard").data.decode())

    def test_assistant_lists_what_needs_attention_most_urgent_first(self):
        self.add_product(name="Low one", qty="1", reorder="2")
        self.add_product(name="Expired one", expiry=iso(-3))
        answer = self.ask("what needs attention")
        self.assertIn("Needs attention first", answer)
        self.assertLess(answer.index("Expired one"), answer.index("Low one"))

    # --- TC-19 data isolation between shopkeepers
    def test_other_user_cannot_edit_my_product(self):
        self.add_product(name="Secret")
        other = shop.app.test_client(); self.register_login(other, "intruder")
        self.assertEqual(other.get("/products/1/edit").status_code, 302)
        self.assertNotIn(b"Secret", other.get("/products").data)

    # --- TC-20 profile: change username
    def test_change_username_and_duplicate_refused(self):
        other = shop.app.test_client(); self.register_login(other, "taken")
        r = self.c.post("/profile", data={"action": "details", "name": "Owner", "username": "taken"})
        self.assertIn(b"already taken", r.data)
        self.c.post("/profile", data={"action": "details", "name": "Owner", "username": "sindhu"})
        fresh = shop.app.test_client()
        r = fresh.post("/login", data={"username": "sindhu", "password": "secret1"})
        self.assertEqual(r.status_code, 302)

    # --- TC-21 reports (FR-12)
    def test_csv_reports(self):
        self.add_product(name="Rice")
        self.assertIn(b"Rice", self.c.get("/reports/inventory.csv").data)
        self.assertIn(b"Customer", self.c.get("/reports/payments.csv").data)




class FakeCollection:
    """Stands in for a MongoDB collection so the sync logic can be tested without a server."""
    def __init__(self): self.docs = {}
    def replace_one(self, flt, doc, upsert=False): self.docs[flt["_id"]] = dict(doc)
    def delete_one(self, flt): self.docs.pop(flt["_id"], None)
    def delete_many(self, flt):
        keep = set(flt["_id"]["$nin"])
        for k in [k for k in self.docs if k not in keep]:
            del self.docs[k]


class FakeMongo(dict):
    def __missing__(self, name):
        self[name] = FakeCollection()
        return self[name]


class MongoMirrorTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db"); os.close(fd)
        shop.app.config["DATABASE"] = self.path
        shop.app.config["TESTING"] = True
        shop.init_db()
        self.mongo = FakeMongo()
        shop.mongo_sync._db = self.mongo
        shop.mongo_sync._cache.clear()
        self.c = shop.app.test_client()
        self.c.post("/register", data={"name": "o", "username": "owner", "password": "secret1"})
        self.c.post("/login", data={"username": "owner", "password": "secret1"})

    def tearDown(self):
        shop.mongo_sync._db = None
        shop.mongo_sync._cache.clear()
        os.remove(self.path)

    def insert_credit(self, customer_id=1, amount="500", given=-9, due=-2):
        con = sqlite3.connect(self.path)
        con.execute("INSERT INTO credit_transactions (customer_id,amount,date_given,due_date) VALUES (?,?,?,?)",
                    (customer_id, float(amount), iso(given), iso(due)))
        con.commit(); con.close()

    def test_user_copied_without_password(self):
        doc = self.mongo["users"].docs[1]
        self.assertEqual(doc["username"], "owner"); self.assertNotIn("password_hash", doc)

    def test_add_edit_delete_product_is_mirrored(self):
        self.c.post("/products/add", data={"name": "Rice", "category": "Groceries", "price": "60",
                                           "quantity": "10", "reorder_level": "5", "expiry_date": ""})
        self.assertEqual(self.mongo["products"].docs[1]["name"], "Rice")
        self.c.post("/products/1/edit", data={"name": "Rice 5kg", "category": "Groceries", "price": "70",
                                              "quantity": "8", "reorder_level": "5", "expiry_date": ""})
        self.assertEqual(self.mongo["products"].docs[1]["price"], 70.0)
        self.c.post("/products/1/delete")
        self.assertEqual(self.mongo["products"].docs, {})

    def test_credit_payment_and_cascade_delete_are_mirrored(self):
        self.c.post("/customers/add", data={"name": "Ramesh", "phone": "9876543210", "address": "x"})
        self.insert_credit(1, 500, -9, -2)
        self.c.post("/transactions/1/pay", data={"payment": "200"})
        self.assertEqual(self.mongo["credit_transactions"].docs[1]["amount_paid"], 200.0)
        self.assertEqual(self.mongo["payments"].docs[1]["amount"], 200.0)
        self.c.post("/customers/1/delete")
        for name in ("customers", "credit_transactions", "payments"):
            self.assertEqual(self.mongo[name].docs, {}, name)

    def test_bill_and_items_are_mirrored(self):
        self.c.post("/products/add", data={"name": "Rice", "category": "Groceries", "price": "60",
                                           "quantity": "10", "reorder_level": "5", "expiry_date": ""})
        self.c.post("/sales/new", data={"customer_id": "", "payment_type": "cash", "due_date": "",
                                        "product_id": ["1"], "quantity": ["2"]})
        self.assertEqual(self.mongo["sales"].docs[1]["total"], 120.0)
        self.assertEqual(self.mongo["sale_items"].docs[1]["quantity"], 2)
        self.assertEqual(self.mongo["products"].docs[1]["quantity"], 8)

    def test_app_keeps_working_when_mongodb_is_down(self):
        shop.mongo_sync._db = None
        shop.mongo_sync._retry_after = float("inf")      # pretend the connection just failed
        r = self.c.post("/products/add", data={"name": "Rice", "category": "Groceries", "price": "60",
                                               "quantity": "10", "reorder_level": "5", "expiry_date": ""},
                        follow_redirects=True)
        shop.mongo_sync._retry_after = 0.0
        self.assertIn(b"Product added", r.data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
