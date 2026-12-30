import calendar, csv, io, os, re, sqlite3
from datetime import date, datetime, timedelta
from urllib.parse import quote

from engine1_db import mongo_sync       # Engine 1: mirrors the data to MongoDB
from engine2_logic import priority, rules   # Engine 2: business rules and the priority list
from functools import wraps
from flask import (Flask, render_template, request, redirect, Response,
                   url_for, session, flash, g)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCHEMA_FILE = os.path.join(BASE_DIR, "engine1_db", "schema.sql")   # Engine 1 owns the schema

app = Flask(__name__,
            template_folder=os.path.join("engine3_web", "templates"),     # Engine 3: screens
            static_folder=os.path.join("engine3_web", "static"))
app.config["DATABASE"] = os.path.join(BASE_DIR, "business.db")
app.secret_key = "change-this-secret-key"   # needed for login sessions
EXPIRY_DAYS = 15      # warn about products expiring within this many days
CATEGORIES = ["Groceries", "Dairy", "Beverages", "Snacks", "Household",
              "Personal Care", "Stationery", "Medicines", "Other"]


def expiry_info(exp):
    """Return (days_left, label, chip colour) for an expiry date string."""
    days = rules.days_until(exp, date.today().isoformat())
    if days < 0:
        return days, "Expired", "red"
    if days == 0:
        return days, "Today", "red"
    return days, f"{days} days", ("amber" if days <= 30 else "green")


@app.context_processor
def inject_globals():
    data = {"categories": CATEGORIES, "expiry_days": EXPIRY_DAYS}
    if "user_id" in session:
        db, uid, today = get_db(), session["user_id"], date.today()
        data["nav"] = {
            "products": db.execute("SELECT COUNT(*) FROM products WHERE user_id=?",
                                   (uid,)).fetchone()[0],
            "expiring": db.execute(
                "SELECT COUNT(*) FROM products WHERE user_id=? AND expiry_date IS NOT NULL "
                "AND expiry_date != '' AND expiry_date <= ?",
                (uid, (today + timedelta(days=EXPIRY_DAYS)).isoformat())).fetchone()[0],
            "low": db.execute("SELECT COUNT(*) FROM products WHERE user_id=? AND quantity <= reorder_level",
                              (uid,)).fetchone()[0],
            "reminders": db.execute(
                "SELECT COUNT(*) FROM credit_transactions t JOIN customers c "
                "ON c.id=t.customer_id WHERE c.user_id=? AND t.status='pending' "
                "AND t.due_date <= ?",
                (uid, (today + timedelta(days=3)).isoformat())).fetchone()[0]}
        used = [r[0] for r in db.execute("SELECT DISTINCT category FROM products WHERE user_id=? "
                                         "AND category IS NOT NULL AND category != '' ORDER BY category", (uid,))]
        data["categories"] = CATEGORIES + [c for c in used if c not in CATEGORIES]
        listed = sorted({v[0] for v in product_reference().values()} | set(used))
        data["form_categories"] = CATEGORIES + [c for c in listed if c not in CATEGORIES]
        data["initials"] = "".join(w[0] for w in session["name"].split()[:2]).upper()
        data["today_label"] = today.strftime("%d %b %Y")
    return data


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")   # make the database enforce foreign keys
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db:
        db.close()


@app.after_request
def mirror_to_mongodb(response):
    """After any successful save, edit or delete, copy the change to MongoDB (never breaks the app)."""
    if request.method == "POST" and request.endpoint != "login" and response.status_code < 400:
        try:
            mongo_sync.sync_all(app.config["DATABASE"])
        except Exception as e:
            print("[MongoDB] sync failed:", e)
    return response


def init_db():
    """Create the tables from engine1_db/schema.sql (the single source of truth)."""
    db = sqlite3.connect(app.config["DATABASE"])
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        db.executescript(f.read())
    cols = [r[1] for r in db.execute("PRAGMA table_info(products)")]
    for col in ("batch_no", "pack", "notes"):             # upgrade databases made before these columns existed
        if col not in cols:
            db.execute(f"ALTER TABLE products ADD COLUMN {col} TEXT")
    db.commit()
    db.close()


# ---------- Login protection (FR-01, FR-13) ----------
def user_exists(uid):
    return uid is not None and get_db().execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone() is not None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        uid = session.get("user_id")
        if not user_exists(uid):
            if uid is not None:        # the browser says logged in, but this user is not in the database
                session.clear()
                flash("Your login has expired. Please log in again, or create an account.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        username = request.form["username"].strip()
        password = request.form["password"]
        if not name or not username or len(password) < 6:
            flash("Fill all fields. Password needs at least 6 characters.")
        else:
            try:
                get_db().execute(
                    "INSERT INTO users (name, username, password_hash) VALUES (?,?,?)",
                    (name, username, generate_password_hash(password)))
                get_db().commit()
                flash("Account created. Please log in.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.")
    return render_template("register.html")


@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session and not user_exists(session["user_id"]):
        session.clear()                # forget a login that belongs to a deleted or replaced database
    if request.method == "POST":
        user = get_db().execute("SELECT * FROM users WHERE username=?",
                                (request.form["username"].strip(),)).fetchone()
        if user and check_password_hash(user["password_hash"], request.form["password"]):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["popup"] = True          # show the alert pop-up once after login
            return redirect(url_for("dashboard"))
        flash("Wrong username or password.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("login"))


def payment_followups(db, uid, today, overdue_only=False, soon_days=3):
    """Unpaid credits with the customer's details. days > 0 means the payment is late."""
    limit = today.isoformat() if overdue_only else (today + timedelta(days=soon_days)).isoformat()
    op = "<" if overdue_only else "<="
    rows = db.execute(
        "SELECT t.customer_id, t.amount, t.amount_paid, t.date_given, t.due_date, c.name, c.phone "
        "FROM credit_transactions t JOIN customers c ON c.id = t.customer_id "
        f"WHERE c.user_id=? AND t.status='pending' AND t.due_date {op} ? "
        "ORDER BY t.due_date", (uid, limit)).fetchall()
    return [{"customer_id": r["customer_id"], "name": r["name"],
             "phone": r["phone"] or "No phone saved", "amount": r["amount"],
             "paid": r["amount_paid"], "balance": r["amount"] - r["amount_paid"],
             "date_given": r["date_given"], "due_date": r["due_date"],
             "days": (today - date.fromisoformat(r["due_date"])).days,
             "state": rules.credit_state(r["amount"], r["amount_paid"]).capitalize()}
            for r in rows]


# ---------- Dashboard (overview) ----------
@app.route("/dashboard")
@login_required
def dashboard():
    db, uid, today = get_db(), session["user_id"], date.today()
    t_iso = today.isoformat()
    d30 = (today + timedelta(days=EXPIRY_DAYS)).isoformat()
    d90 = (today + timedelta(days=EXPIRY_DAYS)).isoformat()
    has_exp = "expiry_date IS NOT NULL AND expiry_date != ''"

    total = db.execute("SELECT COUNT(*) FROM products WHERE user_id=?", (uid,)).fetchone()[0]
    low_count = db.execute("SELECT COUNT(*) FROM products WHERE user_id=? "
                           "AND quantity <= reorder_level", (uid,)).fetchone()[0]
    watch = db.execute("SELECT * FROM products WHERE user_id=? AND quantity <= reorder_level*1.25 "
                       "ORDER BY quantity - reorder_level LIMIT 5", (uid,)).fetchall()

    exp90 = db.execute(f"SELECT COUNT(*) FROM products WHERE user_id=? AND {has_exp} "
                       "AND expiry_date <= ?", (uid, d90)).fetchone()[0]
    exp30 = db.execute(f"SELECT COUNT(*) FROM products WHERE user_id=? AND {has_exp} "
                       "AND expiry_date <= ?", (uid, d30)).fetchone()[0]
    expiring = []
    for r in db.execute(f"SELECT * FROM products WHERE user_id=? AND {has_exp} "
                        "AND expiry_date <= ? ORDER BY expiry_date LIMIT 4", (uid, d90)):
        _, label, colour = expiry_info(r["expiry_date"])
        expiring.append({"p": r, "date": date.fromisoformat(r["expiry_date"]),
                         "label": label, "colour": colour})

    credit = []
    cust_rows = db.execute(
        "SELECT c.id, c.name, c.phone, SUM(t.amount - t.amount_paid) AS bal, MIN(t.due_date) AS due "
        "FROM customers c JOIN credit_transactions t ON t.customer_id=c.id "
        "WHERE c.user_id=? AND t.status='pending' GROUP BY c.id ORDER BY due", (uid,)).fetchall()
    for r in cust_rows[:4]:
        if r["due"] < t_iso:
            label, colour = "Overdue", "red"
        elif r["due"] <= (today + timedelta(days=3)).isoformat():
            label, colour = "Due soon", "amber"
        else:
            label, colour = "On track", "green"
        credit.append({"r": r, "label": label, "colour": colour})
    pending = sum(r["bal"] for r in cust_rows)
    overdue_amt = db.execute(
        "SELECT COALESCE(SUM(t.amount - t.amount_paid),0) FROM credit_transactions t "
        "JOIN customers c ON c.id=t.customer_id WHERE c.user_id=? AND t.status='pending' "
        "AND t.due_date < ?", (uid, t_iso)).fetchone()[0]

    popup = None
    if session.pop("popup", False):
        late = payment_followups(db, uid, today, overdue_only=True)
        soon, expired = [], []
        for r in db.execute(f"SELECT * FROM products WHERE user_id=? AND {has_exp} "
                            "AND expiry_date <= ? ORDER BY expiry_date", (uid, d30)):
            days, label, _ = expiry_info(r["expiry_date"])
            (expired if days < 0 else soon).append({"name": r["name"], "label": label})
        if late or low_count or expired or soon:
            low_items = [dict(r) for r in db.execute(
                "SELECT name, quantity, reorder_level FROM products WHERE user_id=? AND quantity <= reorder_level "
                "ORDER BY quantity, name LIMIT 5", (uid,))]
            popup = {"late": late, "low": low_count, "low_items": low_items, "expired": expired, "soon": soon}

    recent = db.execute(
        "SELECT p.id, p.amount, p.paid_on, c.name FROM payments p "
        "JOIN credit_transactions t ON t.id = p.transaction_id "
        "JOIN customers c ON c.id = t.customer_id WHERE c.user_id=? "
        "ORDER BY p.id DESC LIMIT 4", (uid,)).fetchall()

    attention, attention_total = priority.attention_list(
        [dict(r) for r in db.execute("SELECT id, name, quantity, reorder_level, expiry_date FROM products WHERE user_id=?", (uid,))],
        payment_followups(db, uid, today, overdue_only=True), t_iso, EXPIRY_DAYS, limit=8)

    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    return render_template("dashboard.html", greeting=greeting, total=total,
                           low_count=low_count, watch=watch, exp90=exp90, exp30=exp30,
                           expiring=expiring, credit=credit, pending=pending,
                           cust_count=len(cust_rows), overdue_amt=overdue_amt, popup=popup, recent=recent, medicine_count=medicine_count(),
                           attention=attention, attention_total=attention_total)


# ---------- Reference list: product name -> medical category (from the project's Word list) ----------
REFERENCE_FILE = os.path.join(BASE_DIR, "engine1_db", "data", "product_categories.csv")
_reference = None


def norm_name(name):
    return re.sub(r"\s+", " ", (name or "").strip().upper())


def product_reference():
    """{NORMALISED NAME: (category, note, name as written)}, read once from the CSV."""
    global _reference
    if _reference is None:
        _reference = {}
        try:
            with open(REFERENCE_FILE, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    _reference[norm_name(r["name"])] = (r["category"], r.get("notes") or "", r["name"])
        except OSError:
            pass
    return _reference


# ---------- Product management (FR-02, FR-03, FR-11) ----------
@app.route("/products")
@login_required
def products():
    q = request.args.get("q", "").strip()
    cat = request.args.get("category", "").strip()
    sql = "SELECT * FROM products WHERE user_id=?"
    args = [session["user_id"]]
    if cat:
        sql += " AND category = ?"
        args.append(cat)
    if q:
        sql += " AND (name LIKE ? OR category LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    rows = get_db().execute(sql + " ORDER BY name", args).fetchall()
    return render_template("products.html", products=rows, q=q, cat=cat, medicine_count=medicine_count())


def read_product_form():
    try:
        expiry = request.form.get("expiry_date", "").strip()
        if expiry:
            date.fromisoformat(expiry)
        return (request.form["name"].strip(), request.form["category"].strip(),
                float(request.form["price"]), int(request.form["quantity"]),
                int(request.form["reorder_level"]), expiry or None,
                request.form.get("batch_no", "").strip() or None, request.form.get("pack", "").strip() or None,
                request.form.get("notes", "").strip() or None)
    except ValueError:
        return None


def reference_for_form():
    ref = product_reference()
    return {"reference": {k: [v[0], v[1]] for k, v in ref.items()}, "reference_names": sorted(v[2] for v in ref.values())}


@app.route("/products/add", methods=["GET", "POST"])
@login_required
def add_product():
    if request.method == "POST":
        data = read_product_form()
        if not data or not data[0] or min(data[2:5]) < 0:
            flash("Enter a name and valid, non-negative numbers.")
        else:
            data, hit = list(data), product_reference().get(norm_name(data[0]))
            from_list = not data[1] and hit is not None            # category left on Automatic and the name is in the list
            if not data[1]:
                data[1] = hit[0] if hit else "Other"
            if hit and hit[1] and not data[8]:
                data[8] = hit[1]
            get_db().execute(
                "INSERT INTO products (user_id,name,category,price,quantity,reorder_level,"
                "expiry_date,batch_no,pack,notes) VALUES (?,?,?,?,?,?,?,?,?,?)", (session["user_id"], *data))
            get_db().commit()
            flash(f"Product added. Category set to {data[1]} from your medical list." if from_list else "Product added.")
            return redirect(url_for("products"))
    return render_template("product_form.html", product=None, **reference_for_form())


@app.route("/products/<int:pid>/edit", methods=["GET", "POST"])
@login_required
def edit_product(pid):
    db = get_db()
    product = db.execute("SELECT * FROM products WHERE id=? AND user_id=?",
                         (pid, session["user_id"])).fetchone()
    if not product:
        return redirect(url_for("products"))
    if request.method == "POST":
        data = read_product_form()
        if not data or not data[0] or min(data[2:5]) < 0:
            flash("Enter a name and valid, non-negative numbers.")
        else:
            db.execute("UPDATE products SET name=?, category=?, price=?, quantity=?, "
                       "reorder_level=?, expiry_date=?, batch_no=?, pack=?, notes=? WHERE id=?", (*data, pid))
            db.commit()
            flash("Product updated.")
            return redirect(url_for("products"))
    return render_template("product_form.html", product=product, **reference_for_form())




# ---------- Edit the details of many products on one page ----------
@app.route("/products/bulk", methods=["GET", "POST"])
@login_required
def bulk_edit():
    db, uid = get_db(), session["user_id"]
    src = request.form if request.method == "POST" else request.args
    q, cat, missing = src.get("q", "").strip(), src.get("category", "").strip(), src.get("missing", "").strip()
    typed = None
    if request.method == "POST":
        updates, error = [], None
        for sid in request.form.getlist("id"):
            p = db.execute("SELECT * FROM products WHERE id=? AND user_id=?",
                           (int(sid), uid)).fetchone() if sid.isdigit() else None
            if not p:
                error = "A product on this page was not found."
                break
            f = request.form
            try:
                price = float(f.get(f"price_{sid}", "").strip() or 0)
                qty = int(float(f.get(f"quantity_{sid}", "").strip() or 0))
                reorder = int(float(f.get(f"reorder_{sid}", "").strip() or 0))
                expiry = f.get(f"expiry_{sid}", "").strip()
                if expiry:
                    date.fromisoformat(expiry)
                if min(price, qty, reorder) < 0:
                    raise ValueError
            except ValueError:
                error = f"Check the price, quantity, reorder level and expiry date of {p['name']}. Nothing was saved."
                break
            new = (price, qty, reorder, expiry or None, f.get(f"batch_{sid}", "").strip() or None,
                   f.get(f"pack_{sid}", "").strip() or None)
            if new != (p["price"], p["quantity"], p["reorder_level"], p["expiry_date"], p["batch_no"], p["pack"]):
                updates.append((*new, p["id"]))
        if not error:
            try:        # every change is saved together, or none
                db.executemany("UPDATE products SET price=?, quantity=?, reorder_level=?, expiry_date=?, "
                               "batch_no=?, pack=? WHERE id=?", updates)
                db.commit()
            except sqlite3.IntegrityError as e:
                db.rollback()
                error = f"The database refused the change: {e}"
        if not error:
            flash(f"{len(updates)} product{'s' if len(updates) != 1 else ''} updated.")
            return redirect(url_for("bulk_edit", q=q, category=cat, missing=missing))
        flash(error)
        typed = request.form          # show what was typed, so nothing has to be typed again
    sql, args = "SELECT * FROM products WHERE user_id=?", [uid]
    if q:
        sql += " AND (name LIKE ? OR batch_no LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if cat:
        sql += " AND category = ?"
        args.append(cat)
    if missing == "price":
        sql += " AND price = 0"
    elif missing == "quantity":
        sql += " AND quantity = 0"
    rows = db.execute(sql + " ORDER BY name", args).fetchall()
    counts = db.execute("SELECT COALESCE(SUM(price = 0),0), COALESCE(SUM(quantity = 0),0) FROM products "
                        "WHERE user_id=?", (uid,)).fetchone()
    return render_template("bulk_edit.html", products=rows, q=q, cat=cat, missing=missing,
                           typed=typed, no_price=counts[0], no_qty=counts[1])


# ---------- Import products from a CSV file (for example a medicine stock list) ----------
IMPORT_COLUMNS = {
    "name": ("name", "product", "product name", "product_name"), "category": ("category",),
    "batch_no": ("batch_no", "batch", "batch no"), "pack": ("pack",), "notes": ("notes", "note", "remarks"),
    "quantity": ("quantity", "qty"), "price": ("price", "mrp", "rate"),
    "expiry_date": ("expiry_date", "expiry", "exp", "ex.dt", "expiry date"),
    "reorder_level": ("reorder_level", "reorder level", "reorder"),
}


def parse_expiry(text):
    """2027-08-31, 31/08/2027 and 31-08-2027 are exact dates. 08/27 or 08/2027 means the last day of that month."""
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    nums = [int(p) for p in re.split(r"[/-]", text)]       # a non-number raises ValueError
    nums = [n + 2000 if n < 100 and i == len(nums) - 1 else n for i, n in enumerate(nums)]
    if len(nums) == 2:
        month, year = nums
        return date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    if len(nums) == 3:
        day, month, year = nums
        return date(year, month, day).isoformat()
    raise ValueError("bad date")


def run_import(raw):
    db, uid = get_db(), session["user_id"]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    field = {h: next((k for k, names in IMPORT_COLUMNS.items() if h.strip().lower() in names), None)
             for h in (reader.fieldnames or [])}
    if "name" not in field.values():
        return {"error": "The file needs a column called name (or Product Name)."}
    existing = {(r["name"].lower(), (r["batch_no"] or "").lower()): (r["id"], r["category"], r["notes"])
                for r in db.execute("SELECT id, name, batch_no, category, notes FROM products WHERE user_id=?", (uid,))}
    to_add, to_update, duplicates, problems, no_price, no_qty = [], [], 0, [], 0, 0
    for n, row in enumerate(reader, start=2):
        v = {field[h]: (val or "").strip() for h, val in row.items() if field.get(h)}
        if not v.get("name"):
            continue
        try:
            price = float(v["price"]) if v.get("price") else 0.0
            qty = int(float(v["quantity"])) if v.get("quantity") else 0
            reorder = int(float(v["reorder_level"])) if v.get("reorder_level") else 2
            expiry = parse_expiry(v.get("expiry_date", ""))
            if min(price, qty, reorder) < 0:
                raise ValueError
        except ValueError:
            problems.append(f"Row {n} ({v['name']}): check the price, quantity, reorder level or expiry date.")
            continue
        batch = v.get("batch_no") or None
        key = (v["name"].lower(), (batch or "").lower())
        hit = product_reference().get(norm_name(v["name"]))
        new_cat = v.get("category") or (hit[0] if hit else None)
        new_note = v.get("notes") or (hit[1] if hit and hit[1] else None)
        if key in existing:
            pid_, cur_cat, cur_note = existing[key]
            use_cat = bool(new_cat) and cur_cat in (None, "", "Medicines", "Other") and new_cat != cur_cat   # never overwrite a category you chose
            use_note = bool(new_note) and not cur_note
            if pid_ is not None and (use_cat or use_note):
                to_update.append((new_cat if use_cat else cur_cat, new_note if use_note else cur_note, pid_))
                existing[key] = (pid_, new_cat if use_cat else cur_cat, new_note if use_note else cur_note)
            else:
                duplicates += 1
            continue
        existing[key] = (None, new_cat, new_note)
        no_price += price == 0
        no_qty += qty == 0
        to_add.append((uid, v["name"], new_cat or "Other", price, qty, reorder, expiry, batch, v.get("pack") or None, new_note))
    try:               # all rows are saved together, or none
        db.executemany("INSERT INTO products (user_id,name,category,price,quantity,reorder_level,"
                       "expiry_date,batch_no,pack,notes) VALUES (?,?,?,?,?,?,?,?,?,?)", to_add)
        db.executemany("UPDATE products SET category=?, notes=? WHERE id=?", to_update)
        db.commit()
    except sqlite3.IntegrityError as e:
        db.rollback()
        return {"error": f"The database refused the file: {e}"}
    return {"added": len(to_add), "updated": len(to_update), "duplicates": duplicates, "problems": problems[:10],
            "problem_count": len(problems), "no_price": no_price, "no_qty": no_qty}


MEDICINE_FILE = os.path.join(BASE_DIR, "engine1_db", "data", "medicines_from_invoices.csv")


def medicine_count():
    try:
        with open(MEDICINE_FILE, encoding="utf-8") as f:
            return sum(1 for _ in csv.DictReader(f))
    except OSError:
        return 0


@app.route("/products/import/medicines", methods=["POST"])
@login_required
def load_medicines():
    """One click: add the bundled medicine list (typed from the supplier bills) to this account."""
    try:
        with open(MEDICINE_FILE, "rb") as f:
            result = run_import(f.read())
    except OSError:
        result = {"error": "The medicine list file was not found in src/engine1_db/data."}
    return render_template("import_products.html", result=result, medicine_count=medicine_count())


@app.route("/products/import", methods=["GET", "POST"])
@login_required
def import_products():
    result = None
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".csv"):
            flash("Choose a .csv file.")
        else:
            raw = f.read(1_000_001)
            if len(raw) > 1_000_000:
                flash("That file is too large. The limit is 1 MB.")
            else:
                result = run_import(raw)
    return render_template("import_products.html", result=result, medicine_count=medicine_count())


@app.route("/products/<int:pid>/delete", methods=["POST"])
@login_required
def delete_product(pid):
    get_db().execute("DELETE FROM products WHERE id=? AND user_id=?",
                     (pid, session["user_id"]))
    get_db().commit()
    flash("Product deleted.")
    return redirect(url_for("products"))


# ---------- Customers (FR-07, FR-11) ----------
def get_customer(cid):
    return get_db().execute("SELECT * FROM customers WHERE id=? AND user_id=?",
                            (cid, session["user_id"])).fetchone()


CUSTOMER_ID_RE = re.compile(r"^(?:cust-?)?0*(\d{1,6})$", re.I)    # CUST-0001, cust1, or just 1


@app.template_filter("ccode")
def customer_code(cid):
    return f"CUST-{int(cid):04d}"


@app.route("/customers")
@login_required
def customers():
    q = request.args.get("q", "").strip()
    m = CUSTOMER_ID_RE.match(q) if q else None
    if m and get_customer(int(m.group(1))):          # an ID was typed: open that customer directly
        return redirect(url_for("ledger", cid=int(m.group(1))))
    sql = ("SELECT c.*, COALESCE(SUM(CASE WHEN t.status='pending' "
           "THEN t.amount - t.amount_paid END),0) AS outstanding, "
           "COUNT(t.id) AS credits, "
           "COALESCE(SUM(CASE WHEN t.status='pending' AND t.due_date < ? THEN 1 END),0) AS overdue "
           "FROM customers c LEFT JOIN credit_transactions t ON t.customer_id=c.id "
           "WHERE c.user_id=?")
    args = [date.today().isoformat(), session["user_id"]]
    if q:
        sql += " AND (c.name LIKE ? OR c.phone LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    rows = get_db().execute(sql + " GROUP BY c.id ORDER BY c.name", args).fetchall()
    return render_template("customers.html", customers=rows, q=q)


@app.route("/customers/add", methods=["GET", "POST"])
@login_required
def add_customer():
    if request.method == "POST":
        name = request.form["name"].strip()
        if not name:
            flash("Customer name is required.")
        else:
            cur = get_db().execute(
                "INSERT INTO customers (user_id,name,phone,address) VALUES (?,?,?,?)",
                (session["user_id"], name, request.form["phone"].strip(),
                 request.form["address"].strip()))
            get_db().commit()
            flash(f"Customer added. Their ID is {customer_code(cur.lastrowid)}. Search this ID any time to open their details.")
            return redirect(url_for("customers"))
    return render_template("customer_form.html", customer=None)


@app.route("/customers/<int:cid>/edit", methods=["GET", "POST"])
@login_required
def edit_customer(cid):
    customer = get_customer(cid)
    if not customer:
        return redirect(url_for("customers"))
    if request.method == "POST":
        name = request.form["name"].strip()
        if not name:
            flash("Customer name is required.")
        else:
            get_db().execute("UPDATE customers SET name=?, phone=?, address=? WHERE id=?",
                             (name, request.form["phone"].strip(),
                              request.form["address"].strip(), cid))
            get_db().commit()
            flash("Customer updated.")
            return redirect(url_for("customers"))
    return render_template("customer_form.html", customer=customer)


@app.route("/customers/<int:cid>/delete", methods=["POST"])
@login_required
def delete_customer(cid):
    if get_customer(cid):
        get_db().execute("DELETE FROM customers WHERE id=?", (cid,))
        get_db().commit()
        flash("Customer and their credit records deleted.")
    return redirect(url_for("customers"))


# ---------- Credit ledger (FR-08, FR-09) ----------
@app.route("/customers/<int:cid>", methods=["GET", "POST"])
@login_required
def ledger(cid):
    customer = get_customer(cid)
    if not customer:
        return redirect(url_for("customers"))
    db = get_db()
    today = date.today().isoformat()
    if request.method == "POST":
        try:
            amount = float(request.form["amount"])
            date_given = request.form["date_given"]
            due_date = request.form["due_date"]
            date.fromisoformat(date_given)
            date.fromisoformat(due_date)
            if amount <= 0 or due_date < date_given:
                raise ValueError
        except ValueError:
            flash("Enter an amount above 0 and a due date on or after the date given.")
        else:
            db.execute("INSERT INTO credit_transactions "
                       "(customer_id,amount,date_given,due_date) VALUES (?,?,?,?)",
                       (cid, amount, date_given, due_date))
            db.commit()
            flash("Credit recorded.")
            return redirect(url_for("ledger", cid=cid))
    txns = db.execute("SELECT * FROM credit_transactions WHERE customer_id=? "
                      "ORDER BY status DESC, due_date", (cid,)).fetchall()
    outstanding = sum(t["amount"] - t["amount_paid"] for t in txns if t["status"] == "pending")
    pays = {}
    for p in db.execute("SELECT p.* FROM payments p JOIN credit_transactions t "
                        "ON t.id=p.transaction_id WHERE t.customer_id=? ORDER BY p.id", (cid,)):
        pays.setdefault(p["transaction_id"], []).append(p)
    bills = db.execute(
        f"SELECT s.*, {PAY_LABEL_SQL} AS pay_label, (SELECT group_concat(i.product_name || ' x' || i.quantity, ', ') "
        f"FROM sale_items i WHERE i.sale_id=s.id) AS items_text "
        f"FROM sales s WHERE s.customer_id=? ORDER BY s.id DESC", (cid,)).fetchall()
    return render_template("ledger.html", customer=customer, txns=txns, pays=pays,
                           outstanding=outstanding, today=today, bills=bills,
                           spent=sum(b["total"] for b in bills))


@app.route("/transactions/<int:tid>/pay", methods=["POST"])
@login_required
def record_payment(tid):
    db = get_db()
    t = db.execute("SELECT t.* FROM credit_transactions t JOIN customers c "
                   "ON c.id=t.customer_id WHERE t.id=? AND c.user_id=?",
                   (tid, session["user_id"])).fetchone()
    if not t:
        return redirect(url_for("customers"))
    try:
        paid = float(request.form["payment"])
    except ValueError:
        paid = 0.0
    error = rules.check_payment(t["amount"], t["amount_paid"], paid)       # Engine 2 decides
    if error:
        flash(error)
    else:
        new_paid = min(t["amount_paid"] + paid, t["amount"])
        status = "paid" if new_paid >= t["amount"] - 0.001 else "pending"
        try:        # the payment record and the updated balance are saved together or not at all
            cur = db.execute("INSERT INTO payments (transaction_id, amount, paid_on) VALUES (?,?,?)",
                             (tid, paid, date.today().isoformat()))
            db.execute("UPDATE credit_transactions SET amount_paid=?, status=? WHERE id=?",
                       (new_paid, status, tid))
            db.commit()
        except sqlite3.IntegrityError as e:
            db.rollback()
            flash(f"Payment refused by the database: {e}")
        else:
            flash("Payment recorded. Receipt generated.")
            return redirect(url_for("receipt", pid=cur.lastrowid))
    return redirect(url_for("ledger", cid=t["customer_id"]))



# ---------- Receipts ----------
def whatsapp_link(phone, text):
    """Link that opens WhatsApp with the message ready. None if the phone number is not valid."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits           # Indian mobile number without country code
    elif not 11 <= len(digits) <= 15:
        return None
    return f"https://wa.me/{digits}?text={quote(text)}"


@app.route("/receipts/<int:pid>")
@login_required
def receipt(pid):
    db = get_db()
    r = db.execute(
        "SELECT p.id, p.amount AS paid_now, p.paid_on, t.id AS txn_id, t.amount, t.amount_paid, "
        "t.date_given, t.due_date, c.id AS customer_id, c.name, c.phone, u.name AS shop "
        "FROM payments p JOIN credit_transactions t ON t.id = p.transaction_id "
        "JOIN customers c ON c.id = t.customer_id JOIN users u ON u.id = c.user_id "
        "WHERE p.id=? AND c.user_id=?", (pid, session["user_id"])).fetchone()
    if not r:
        return redirect(url_for("customers"))
    later = db.execute("SELECT COALESCE(SUM(amount),0) FROM payments "
                       "WHERE transaction_id=? AND id>?", (r["txn_id"], pid)).fetchone()[0]
    paid_after = round(r["amount_paid"] - later, 2)
    balance_after = max(round(r["amount"] - paid_after, 2), 0)
    number = f"RCPT-{r['id']:05d}"
    text = payment_text(r, number, balance_after, paid_after)
    return render_template("receipt.html", r=r, number=number, paid_after=paid_after,
                           balance_after=balance_after, wa=whatsapp_link(r["phone"], text),
                           message=text, phone=r["phone"])



def nice_date(iso):
    return date.fromisoformat(iso).strftime("%d %b %Y")


def bill_text(s, items, number):
    """The bill as a WhatsApp message: one line per item, then the total."""
    who = s["customer_name"] + (f" ({customer_code(s['customer_id'])})" if s["customer_id"] else "")
    lines = [f"*{s['shop']}*", f"Bill {number}", f"Date: {nice_date(s['sale_date'])}", f"Customer: {who}", "",
             "Items:"]
    lines += [f"{n}. {i['product_name']}: {i['quantity']} x {inr(i['unit_price'])} = {inr(i['line_total'])}"
              for n, i in enumerate(items, 1)]
    lines += ["", f"*Total: {inr(s['total'])}*",
              "Paid in cash" if s["payment_type"] == "cash" else f"On credit. Please pay by {nice_date(s['due_date'])}",
              "", "Thank you for shopping with us!"]
    return "\n".join(lines)


def payment_text(r, number, balance_after, paid_after):
    """A payment receipt as a WhatsApp message."""
    lines = [f"*{r['shop']}*", f"Payment receipt {number}", f"Date: {nice_date(r['paid_on'])}",
             f"Received from: {r['name']} ({customer_code(r['customer_id'])})", "",
             f"Credit total: {inr(r['amount'])}", f"*Amount received now: {inr(r['paid_now'])}*",
             f"Total paid so far: {inr(paid_after)}",
             f"Balance pending: {inr(balance_after)}" if balance_after > 0 else "Balance pending: Nil (fully paid)",
             "", "Thank you!"]
    return "\n".join(lines)


# The label shown for each bill: paid in cash now, or on credit
PAY_LABEL_SQL = "CASE WHEN s.payment_type='credit' THEN 'On credit' ELSE 'Paid' END"


# ---------- Billing: one customer buys several items, one bill ----------
@app.route("/sales")
@login_required
def sales():
    db, uid, today = get_db(), session["user_id"], date.today()
    rows = db.execute(f"SELECT s.*, {PAY_LABEL_SQL} AS pay_label, (SELECT COUNT(*) FROM sale_items i WHERE i.sale_id=s.id) AS items "
                      f"FROM sales s WHERE s.user_id=? ORDER BY s.id DESC", (uid,)).fetchall()
    sums = db.execute("SELECT COALESCE(SUM(CASE WHEN sale_date=? THEN total END),0), "
                      "COALESCE(SUM(CASE WHEN sale_date>=? THEN total END),0) FROM sales WHERE user_id=?",
                      (today.isoformat(), today.replace(day=1).isoformat(), uid)).fetchone()
    return render_template("sales.html", rows=rows, today_total=sums[0], month_total=sums[1])


@app.route("/sales/new", methods=["GET", "POST"])
@login_required
def new_sale():
    db, uid, t_iso = get_db(), session["user_id"], date.today().isoformat()
    sellable = db.execute("SELECT * FROM products WHERE user_id=? AND quantity>0 "
                          "AND (expiry_date IS NULL OR expiry_date >= ?) ORDER BY name", (uid, t_iso)).fetchall()
    customers_list = db.execute("SELECT * FROM customers WHERE user_id=? ORDER BY name", (uid,)).fetchall()
    form = {"customer_id": request.args.get("customer", ""), "payment_type": "cash", "due_date": ""}
    rows = [("", "")] * 5
    if request.method == "POST":
        ids, qtys = request.form.getlist("product_id"), request.form.getlist("quantity")
        form = {k: request.form.get(k, v) for k, v in form.items()}
        rows = list(zip(ids, qtys)) or rows
        error, items, customer = None, {}, None
        for pid_s, qty_s in zip(ids, qtys):
            if not pid_s and not qty_s.strip():
                continue                                    # blank line, skip it
            try:
                pid, qty = int(pid_s), int(qty_s)
                if qty <= 0:
                    raise ValueError
            except ValueError:
                error = "Each line needs a product and a whole-number quantity above 0."
                break
            items[pid] = items.get(pid, 0) + qty            # same product twice becomes one line
        if not error and not items:
            error = "Add at least one item to the bill."
        if not error and form["payment_type"] not in ("cash", "credit"):
            error = "Choose how the customer pays."
        if not error and form["customer_id"]:
            customer = get_customer(int(form["customer_id"])) if form["customer_id"].isdigit() else None
            if not customer:
                error = "Customer not found."
        if not error and form["payment_type"] == "credit":
            try:
                if not customer or date.fromisoformat(form["due_date"]).isoformat() < t_iso:
                    raise ValueError
            except ValueError:
                error = "Credit needs a customer and a due date that is today or later."
        lines = []
        if not error:
            for pid, qty in items.items():
                p = db.execute("SELECT * FROM products WHERE id=? AND user_id=?", (pid, uid)).fetchone()
                error = ("A selected product was not found." if not p else
                         rules.check_sale_line(p["name"], qty, p["quantity"], p["price"], p["expiry_date"], t_iso))   # Engine 2 decides
                if error:
                    break
                lines.append((p, qty))
        if not error:
            total = round(sum(p["price"] * qty for p, qty in lines), 2)
            try:       # the bill, its items, the stock change and any credit are saved together or not at all
                credit_id = None
                if form["payment_type"] == "credit":
                    credit_id = db.execute("INSERT INTO credit_transactions (customer_id,amount,date_given,due_date) "
                                           "VALUES (?,?,?,?)", (customer["id"], total, t_iso, form["due_date"])).lastrowid
                sid = db.execute("INSERT INTO sales (user_id,customer_id,customer_name,credit_transaction_id,sale_date,"
                                 "total,payment_type) VALUES (?,?,?,?,?,?,?)",
                                 (uid, customer["id"] if customer else None,
                                  customer["name"] if customer else "Walk-in customer",
                                  credit_id, t_iso, total, form["payment_type"])).lastrowid
                for p, qty in lines:
                    db.execute("INSERT INTO sale_items (sale_id,product_id,product_name,unit_price,quantity,line_total) "
                               "VALUES (?,?,?,?,?,?)", (sid, p["id"], p["name"], p["price"], qty, round(p["price"] * qty, 2)))
                    db.execute("UPDATE products SET quantity = quantity - ? WHERE id=?", (qty, p["id"]))
                db.commit()
            except sqlite3.IntegrityError as e:
                db.rollback()
                error = f"The database refused this sale: {e}"
            else:
                flash("Sale saved. Bill generated.")
                return redirect(url_for("bill", sid=sid))
        flash(error)
    return render_template("new_sale.html", products=sellable, customers=customers_list,
                           form=form, rows=rows, today=t_iso)


@app.route("/sales/<int:sid>")
@login_required
def bill(sid):
    db = get_db()
    s = db.execute("SELECT s.*, u.name AS shop, c.phone, ct.due_date FROM sales s JOIN users u ON u.id=s.user_id "
                   "LEFT JOIN customers c ON c.id=s.customer_id "
                   "LEFT JOIN credit_transactions ct ON ct.id=s.credit_transaction_id "
                   "WHERE s.id=? AND s.user_id=?", (sid, session["user_id"])).fetchone()
    if not s:
        return redirect(url_for("sales"))
    items = db.execute("SELECT * FROM sale_items WHERE sale_id=? ORDER BY id", (sid,)).fetchall()
    number = f"BILL-{sid:05d}"
    text = bill_text(s, items, number)
    return render_template("bill.html", s=s, items=items, number=number,
                           wa=whatsapp_link(s["phone"], text) if s["phone"] else None,
                           message=text, phone=s["phone"])


# ---------- Payment reminders (FR-10) ----------
@app.route("/reminders")
@login_required
def reminders():
    today = date.today()
    rows = payment_followups(get_db(), session["user_id"], today)
    return render_template("reminders.html", rows=rows)


# ---------- Reports (FR-12) ----------
def inventory_rows():
    return get_db().execute(
        "SELECT name, category, pack, batch_no, price, quantity, reorder_level, expiry_date, "
        "price*quantity AS value FROM products WHERE user_id=? ORDER BY category, name",
        (session["user_id"],)).fetchall()


def expiry_rows():
    """Every product that has an expiry date, soonest first, with the days left."""
    rows = get_db().execute(
        "SELECT name, pack, batch_no, quantity, expiry_date FROM products WHERE user_id=? "
        "AND expiry_date IS NOT NULL AND expiry_date != '' ORDER BY expiry_date, name",
        (session["user_id"],)).fetchall()
    out = []
    for r in rows:
        days = expiry_info(r["expiry_date"])[0]
        out.append({"name": r["name"], "pack": r["pack"] or "", "batch": r["batch_no"] or "", "quantity": r["quantity"],
                    "expiry": r["expiry_date"], "days": days,
                    "status": {"expired": "Expired", "soon": "Expiring soon", "ok": "OK"}[rules.expiry_status(days, EXPIRY_DAYS)]})
    return out


def sales_rows():
    return get_db().execute(
        f"SELECT s.id, s.sale_date, s.customer_name, (SELECT group_concat(i.product_name || ' x' || i.quantity, '; ') "
        f"FROM sale_items i WHERE i.sale_id=s.id) AS items, s.total, s.payment_type, {PAY_LABEL_SQL} AS pay_label "
        f"FROM sales s WHERE s.user_id=? ORDER BY s.id DESC", (session["user_id"],)).fetchall()


def payment_rows():
    return get_db().execute(
        "SELECT c.name, c.phone, t.date_given, t.due_date, t.amount, t.amount_paid, "
        "t.amount - t.amount_paid AS balance FROM credit_transactions t "
        "JOIN customers c ON c.id=t.customer_id "
        "WHERE c.user_id=? AND t.status='pending' ORDER BY t.due_date",
        (session["user_id"],)).fetchall()


def csv_response(filename, header, rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    for r in rows:
        w.writerow(list(r))
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.route("/reports")
@login_required
def reports():
    inv, pay, exp, sales_list = inventory_rows(), payment_rows(), expiry_rows(), sales_rows()
    t_iso = date.today().isoformat()
    return render_template(
        "reports.html", inv=inv, pay=pay, exp=exp, sales_list=sales_list, today=t_iso,
        stock_value=sum(r["value"] for r in inv),
        low_count=sum(1 for r in inv if r["quantity"] <= r["reorder_level"]),
        no_price=sum(1 for r in inv if r["price"] == 0),
        expiring=sum(1 for e in exp if e["status"] != "OK"),
        sales_total=sum(r["total"] for r in sales_list),
        pending_total=sum(r["balance"] for r in pay),
        overdue_count=sum(1 for r in pay if r["due_date"] < t_iso))


@app.route("/reports/inventory.csv")
@login_required
def inventory_csv():
    return csv_response("inventory_report.csv",
                        ["Name", "Category", "Pack", "Batch", "Price", "Quantity", "Reorder level", "Expiry date", "Stock value"],
                        inventory_rows())


@app.route("/reports/expiry.csv")
@login_required
def expiry_csv():
    return csv_response("expiry_report.csv", ["Name", "Pack", "Batch", "Quantity", "Expiry date", "Days left", "Status"],
                        [(e["name"], e["pack"], e["batch"], e["quantity"], e["expiry"], e["days"], e["status"]) for e in expiry_rows()])


@app.route("/reports/sales.csv")
@login_required
def sales_csv():
    return csv_response("sales_report.csv", ["Bill", "Date", "Customer", "Items", "Total", "Payment"],
                        [(f"BILL-{r['id']:05d}", r["sale_date"], r["customer_name"], r["items"], r["total"], r["payment_type"])
                         for r in sales_rows()])


@app.route("/reports/payments.csv")
@login_required
def payments_csv():
    return csv_response("pending_payments_report.csv",
                        ["Customer", "Phone", "Date given", "Due date", "Amount", "Paid", "Balance"],
                        payment_rows())


# ---------- Low stock: every product at or below its reorder level ----------
def low_stock_rows(q="", cat=""):
    sql, args = "SELECT * FROM products WHERE user_id=? AND quantity <= reorder_level", [session["user_id"]]
    if q:
        sql += " AND (name LIKE ? OR batch_no LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if cat:
        sql += " AND category = ?"
        args.append(cat)
    return get_db().execute(sql + " ORDER BY quantity, name", args).fetchall()


@app.route("/low-stock")
@login_required
def low_stock():
    q, cat = request.args.get("q", "").strip(), request.args.get("category", "").strip()
    rows = low_stock_rows(q, cat)
    out = [r for r in rows if rules.stock_status(r["quantity"], r["reorder_level"]) == "out"]
    low = [r for r in rows if rules.stock_status(r["quantity"], r["reorder_level"]) == "low"]
    return render_template("low_stock.html", out=out, low=low, q=q, cat=cat)


@app.route("/low-stock.csv")
@login_required
def low_stock_csv():
    return csv_response("reorder_list.csv", ["Name", "Category", "Pack", "Batch", "In stock", "Reorder level", "Status"],
                        [(r["name"], r["category"], r["pack"] or "", r["batch_no"] or "", r["quantity"], r["reorder_level"],
                          "Out of stock" if rules.stock_status(r["quantity"], r["reorder_level"]) == "out" else "Low stock")
                         for r in low_stock_rows(request.args.get("q", "").strip(), request.args.get("category", "").strip())])


# ---------- Expiry tracker ----------
@app.route("/expiry")
@login_required
def expiry():
    rows = get_db().execute(
        "SELECT * FROM products WHERE user_id=? AND expiry_date IS NOT NULL "
        "AND expiry_date != '' AND expiry_date <= ? ORDER BY expiry_date",
        (session["user_id"], (date.today() + timedelta(days=EXPIRY_DAYS)).isoformat())).fetchall()
    items = []
    for r in rows:
        _, label, colour = expiry_info(r["expiry_date"])
        items.append({"p": r, "label": label, "colour": colour})
    return render_template("expiry.html", items=items)


# ---------- Shop assistant (rule-based: answers only from this shop's own data) ----------
def inr(x):
    return f"₹{x:,.0f}" if abs(x - round(x)) < 0.005 else f"₹{x:,.2f}"


def find_matches(q, rows):
    """Rows whose name, or one main word of the name, appears in the question."""
    exact = [r for r in rows if r["name"].lower() in q]
    if exact:
        return exact
    q_words = set(re.findall(r"[a-z0-9]+", q))
    return [r for r in rows if any(len(w) >= 3 and w in q_words
                                   for w in re.findall(r"[a-z0-9]+", r["name"].lower()))]


def product_line(p):
    bits = [f"{p['quantity']} in stock", inr(p["price"]) if p["price"] > 0 else "price not set",
            p["category"] or "no category", f"reorder at {p['reorder_level']}"]
    if p["pack"]:
        bits.append(f"pack {p['pack']}")
    if p["batch_no"]:
        bits.append(f"batch {p['batch_no']}")
    if p["notes"]:
        bits.append(f"note: {p['notes']}")
    status = rules.stock_status(p["quantity"], p["reorder_level"])
    if status == "out":
        bits.append("OUT OF STOCK")
    elif status == "low":
        bits.append("LOW STOCK")
    if p["expiry_date"]:
        days, label, _ = expiry_info(p["expiry_date"])
        bits.append("EXPIRED" if days < 0 else f"expires {p['expiry_date']} ({label})")
    return f"{p['name']}: " + ", ".join(bits)


def credit_line(t, today):
    """One pending credit, with its status in plain words."""
    days = (today - date.fromisoformat(t["due_date"])).days
    when = (f"{days} day{'s' if days != 1 else ''} overdue" if days > 0
            else "due today" if days == 0 else f"due in {-days} day{'s' if days != -1 else ''}")
    state = "Not paid" if t["amount_paid"] == 0 else "Partly paid"
    return (f"{state}: owes {inr(t['amount'] - t['amount_paid'])} of {inr(t['amount'])}, "
            f"due {t['due_date']} ({when})")


HOW_TO = [  # (words that pick the topic, answer)
    (("bill", "billing", "sale", "sell"), "Open Billing and click New sale. Choose the customer (or leave walk-in), pick cash or credit, then choose each item and its quantity. "
                                           "Use Add another item for more lines. Save, and one bill with every item and the total opens. Stock reduces automatically."),
    (("receipt", "pay"), "In Customer credit, open the customer's ledger, type the amount next to a pending credit and click Pay. "
                         "A receipt opens straight away. You can print it, save it as PDF, or send it on WhatsApp. "
                         "Old receipts are linked in the ledger and under Recent payments on the dashboard."),
    (("reminder", "pop"), "Payment reminders (left menu) lists customers who are overdue or due within 3 days. "
                          "A pop-up with the same details also appears once after you log in."),
    (("credit", "ledger", "give"), "Open Customer credit, click the customer's name, then use Give credit: amount, date given and due date."),
    (("customer",), "Open Customer credit and click Add customer. Enter the name and a mobile number so reminders and WhatsApp receipts work."),
    (("expiry", "expire"), f"Set an expiry date when you add or edit a product. The Expiry tracker shows products that are expired or expire within {EXPIRY_DAYS} days."),
    (("report", "csv", "download", "print", "export"), "Open Reports. It has an inventory report and a pending payments report, each with a Download CSV button, and a Print button."),
    (("password", "username", "profile", "account"), "Click the circle with your initials at the top right to open My profile. You can change your name, username and password there."),
    (("login", "log in", "register", "sign up"), "On the first page, click Create an account to register, then log in with your username and password."),
    (("logout", "log out"), "Click Log out at the bottom of the left menu."),
    (("product", "stock", "item", "reorder", "category"), "Open Products and click Add product. Fill the name, category, price, quantity, reorder level and an optional expiry date. "
                                                          "When the quantity is at or below the reorder level, the product shows as low stock on the dashboard."),
]


def assistant_answer(q, uid):
    q = q.lower().strip()
    words = set(re.findall(r"[a-z0-9']+", q))
    has = lambda *keys: any(k in q for k in keys)        # phrase anywhere in the question
    hasw = lambda *keys: any(k in words for k in keys)   # whole word in the question
    db, today = get_db(), date.today()
    t_iso = today.isoformat()
    Q = lambda sql, *args: db.execute(sql, args).fetchall()

    products = Q("SELECT * FROM products WHERE user_id=? ORDER BY name", uid)
    customers = Q("SELECT * FROM customers WHERE user_id=? ORDER BY name", uid)
    pending = Q("SELECT t.*, c.name, c.phone FROM credit_transactions t JOIN customers c "
                "ON c.id=t.customer_id WHERE c.user_id=? AND t.status='pending' "
                "ORDER BY t.due_date", uid)
    pay_sum = lambda extra="", *a: db.execute(
        "SELECT COALESCE(SUM(p.amount),0) FROM payments p JOIN credit_transactions t ON t.id=p.transaction_id "
        "JOIN customers c ON c.id=t.customer_id WHERE c.user_id=? " + extra, (uid, *a)).fetchone()[0]
    owed = sum(t["amount"] - t["amount_paid"] for t in pending)

    # --- greeting and help
    if hasw("hi", "hello", "hey", "help") or has("what can you", "what do you"):
        return "What I can answer", [
            "Products: stock, price, category, expiry, low or out of stock, most expensive.",
            "Customers: what each one owes, who has not paid, who is overdue, who has paid.",
            "Payments: recent payments, totals received, receipts.",
            "Shop: a summary, stock value, how many products or customers.",
            "Using the website: for example 'How do I give credit?'"]

    # --- how to use the website
    if has("how do", "how to", "how can", "how should", "where do", "where can", "where is", "where are", "where to", "steps to", "way to"):
        for keys, answer in HOW_TO:
            if has(*keys):
                return "How to do it", [answer]

    # --- what to deal with first (Engine 2's priority list)
    if has("needs attention", "need attention", "priority", "urgent", "what should i do", "what to do first", "most important"):
        items, total = priority.attention_list([dict(p) for p in products],
                                               payment_followups(db, uid, today, overdue_only=True), t_iso, EXPIRY_DAYS, limit=10)
        return "Needs attention first", [f"{i['label']}: {i['title']}. {i['detail']}" for i in items] + (
            [f"Showing the {len(items)} most urgent of {total}."] if total > len(items) else []) or ["Nothing needs attention right now."]

    # --- a category, a product or a customer named in the question
    categories = sorted({p["category"] for p in products if p["category"]})
    for cat in categories:
        if cat.lower() in q:
            rows = [p for p in products if p["category"] == cat]
            return f"Products in {cat}", [product_line(p) for p in rows]
    mp, mc = find_matches(q, products), find_matches(q, customers)
    id_match = re.search(r"cust-?0*(\d+)", q)
    if id_match:
        mc = [c for c in customers if c["id"] == int(id_match.group(1))] or mc
    if mp or mc:
        lines = [product_line(p) for p in mp]
        for c in mc:
            txns = Q("SELECT * FROM credit_transactions WHERE customer_id=? ORDER BY due_date", c["id"])
            lines.append(f"{c['name']} ({customer_code(c['id'])}): phone {c['phone'] or 'not saved'}, address {c['address'] or 'not saved'}")
            b = Q("SELECT COUNT(*) AS n, COALESCE(SUM(total),0) AS s FROM sales WHERE customer_id=?", c["id"])[0]
            if b["n"]:
                lines.append(f"Bought {b['n']} time{'s' if b['n'] != 1 else ''}, {inr(b['s'])} in total.")
            if not txns:
                lines.append("No credit given to this customer yet.")
            open_t = [t for t in txns if t["status"] == "pending"]
            lines.append(f"Owes {inr(sum(t['amount'] - t['amount_paid'] for t in open_t))}" if open_t
                         else "Has paid everything. Nothing pending." if txns else "")
            lines += [credit_line(t, today) for t in open_t]
            paid = sum(t["amount_paid"] for t in txns)
            if paid:
                lines.append(f"Total paid so far: {inr(paid)}")
        return "About " + ", ".join([p["name"] for p in mp] + [c["name"] for c in mc]), [l for l in lines if l]

    # --- shop summary and values
    if has("summary", "overview", "dashboard", "everything", "my shop"):
        low = sum(1 for p in products if p["quantity"] <= p["reorder_level"])
        late = sum(1 for t in pending if t["due_date"] < t_iso)
        return "Shop summary", [
            f"{len(products)} products, {low} at or below the reorder level.",
            f"{len(customers)} customers, {inr(owed)} pending, {late} overdue credit{'s' if late != 1 else ''}.",
            f"Received so far: {inr(pay_sum())}. This month: {inr(pay_sum('AND p.paid_on >= ?', today.replace(day=1).isoformat()))}."]
    if has("stock value", "worth", "inventory value", "total value", "value of"):
        total = sum(p["price"] * p["quantity"] for p in products)
        top = sorted(products, key=lambda p: -p["price"] * p["quantity"])[:3]
        return "Stock value", [f"Total stock is worth {inr(total)}."] + [
            f"{p['name']}: {inr(p['price'] * p['quantity'])}" for p in top]

    # --- products: extremes, out of stock, low stock, expiry
    for keys, label, key, rev in [(("most expensive", "costliest", "highest price", "priciest"), "Most expensive", lambda p: p["price"], True),
                                  (("cheapest", "lowest price"), "Cheapest", lambda p: p["price"], False),
                                  (("most stock", "highest stock", "most quantity"), "Highest stock", lambda p: p["quantity"], True),
                                  (("least stock", "lowest stock"), "Lowest stock", lambda p: p["quantity"], False)]:
        if has(*keys) and products:
            return label + " product", [product_line(sorted(products, key=key, reverse=rev)[0])]
    if has("out of stock", "zero stock", "no stock", "sold out", "finished"):
        rows = [p for p in products if p["quantity"] == 0]
        return "Out of stock", [product_line(p) for p in rows] or ["No product is out of stock."]
    if hasw("low", "reorder", "restock") or has("running out", "buy more", "order more", "need to buy"):
        rows = sorted([p for p in products if p["quantity"] <= p["reorder_level"]], key=lambda p: p["quantity"])
        return "Low-stock products", [f"{p['name']}: {p['quantity']} left (reorder at {p['reorder_level']})" for p in rows] \
            or ["All products are above their reorder level."]
    if has("expir"):
        cutoff = (today + timedelta(days=EXPIRY_DAYS)).isoformat()
        rows = [p for p in products if p["expiry_date"] and p["expiry_date"] <= cutoff]
        rows.sort(key=lambda p: p["expiry_date"])
        return "Expiry risks", [product_line(p) for p in rows] or [f"No product is expired or expires within {EXPIRY_DAYS} days."]

    # --- customers, credit and payments
    if has("due today", "due soon", "this week", "upcoming", "next few days"):
        rows = [f for f in payment_followups(db, uid, today) if f["days"] <= 0]
        return "Payments due soon", [f"{f['name']} ({f['phone']}): {inr(f['balance'])}, due {f['due_date']}" for f in rows] \
            or ["No payment is due in the next 3 days."]
    if hasw("overdue", "late", "defaulters", "defaulter"):
        rows = payment_followups(db, uid, today, overdue_only=True)
        return "Overdue credit", [f"{f['name']} ({f['phone']}): {f['state']}, owes {inr(f['balance'])}, {f['days']} day{'s' if f['days'] != 1 else ''} overdue" for f in rows] \
            or ["Nothing is overdue. All payments are on track."]
    if has("not paid", "unpaid", "haven't paid", "havent paid", "did not pay", "didn't pay", "not yet paid", "not pay"):
        return "Customers who have not paid", [f"{t['name']} ({t['phone'] or 'no phone'}): " + credit_line(t, today) for t in pending] \
            or ["Every customer has paid. Nothing pending."]
    if has("who paid", "who has paid", "who have paid", "have paid", "has paid", "paid customers", "customers who paid", "paid in full", "fully paid", "cleared", "paid everything", "paid up", "settled"):
        rows = Q("SELECT c.name, COALESCE(SUM(p.amount),0) AS total FROM customers c "
                 "JOIN credit_transactions t ON t.customer_id=c.id LEFT JOIN payments p ON p.transaction_id=t.id "
                 "WHERE c.user_id=? GROUP BY c.id HAVING SUM(CASE WHEN t.status='pending' THEN 1 ELSE 0 END)=0 "
                 "ORDER BY c.name", uid)
        return "Customers who have paid", [f"{r['name']}: paid in full ({inr(r['total'])} received)" for r in rows] \
            or ["No customer has fully paid yet."]
    if has("owes the most", "owes most", "highest due", "biggest due", "owes more"):
        by = {}
        for t in pending:
            by[t["name"]] = by.get(t["name"], 0) + t["amount"] - t["amount_paid"]
        top = sorted(by.items(), key=lambda kv: -kv[1])[:3]
        return "Who owes the most", [f"{n}: {inr(v)}" for n, v in top] or ["Nobody owes anything."]
    if has("sales", "bills", "billing", "revenue", "turnover", "sold") or hasw("sale", "bill"):
        tot = Q("SELECT COALESCE(SUM(CASE WHEN sale_date=? THEN total END),0) AS d, COALESCE(SUM(CASE WHEN sale_date>=? THEN total END),0) AS m, "
                "COUNT(CASE WHEN sale_date=? THEN 1 END) AS n FROM sales WHERE user_id=?", t_iso, today.replace(day=1).isoformat(), t_iso, uid)[0]
        rows = Q(f"SELECT s.*, {PAY_LABEL_SQL} AS pay_label FROM sales s WHERE s.user_id=? ORDER BY s.id DESC LIMIT 5", uid)
        return "Sales", [f"Today: {inr(tot['d'])} from {tot['n']} bill{'s' if tot['n'] != 1 else ''}. This month: {inr(tot['m'])}."] + [
            f"BILL-{r['id']:05d}: {r['customer_name']}, {inr(r['total'])}, {r['pay_label']}, {r['sale_date']}" for r in rows]
    if has("payment", "received", "receipt", "collection", "collected", "paid today"):
        rows = Q("SELECT p.id, p.amount, p.paid_on, c.name FROM payments p JOIN credit_transactions t ON t.id=p.transaction_id "
                 "JOIN customers c ON c.id=t.customer_id WHERE c.user_id=? ORDER BY p.id DESC LIMIT 5", uid)
        return "Payments received", [
            f"Today: {inr(pay_sum('AND p.paid_on = ?', t_iso))}. This month: {inr(pay_sum('AND p.paid_on >= ?', today.replace(day=1).isoformat()))}. All time: {inr(pay_sum())}."] + [
            f"RCPT-{r['id']:05d}: {r['name']} paid {inr(r['amount'])} on {r['paid_on']}" for r in rows]
    if has("credit", "pending", "owe", "dues", "due", "balance", "udhar"):
        by = {}
        for t in pending:
            by[t["name"]] = by.get(t["name"], 0) + t["amount"] - t["amount_paid"]
        return "Pending credit", [f"Total pending: {inr(owed)}"] + [f"{n}: {inr(v)}" for n, v in by.items()] \
            if pending else ["No pending credit. All customers have paid."]

    # --- counts and lists
    if has("how many", "number of", "count"):
        if hasw("customers", "customer"):
            return "Customers", [f"You have {len(customers)} customers, {len({t['customer_id'] for t in pending})} of them with pending credit."]
        if has("categor"):
            return "Categories", [f"{len(categories)} categories: " + ", ".join(categories)]
        return "Products", [f"You have {len(products)} products in {len(categories)} categories."]
    if hasw("customers", "customer"):
        owes = {}
        for t in pending:
            owes[t["customer_id"]] = owes.get(t["customer_id"], 0) + t["amount"] - t["amount_paid"]
        return "Your customers", [f"{c['name']} ({c['phone'] or 'no phone'}): " + (f"owes {inr(owes[c['id']])}" if c["id"] in owes else "nothing pending")
                                  for c in customers] or ["No customers added yet."]
    if hasw("products", "items", "inventory", "stock", "product"):
        return "Your products", [f"{p['name']}: {p['quantity']} in stock, {inr(p['price'])}" for p in products[:20]] \
            or ["No products added yet."]

    return "I can only answer about your shop", [
        "Ask about your products and stock, expiry dates, customers, credit, payments, receipts or reports.",
        "Examples: 'Price of milk', 'How much does Ramesh owe?', 'Who has not paid?', 'How do I give credit?'"]


@app.route("/assistant")
@login_required
def assistant():
    q = request.args.get("q", "").strip()
    title, lines = assistant_answer(q, session["user_id"]) if q else (None, [])
    return render_template("assistant.html", q=q, title=title, lines=lines)


# ---------- Profile ----------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db, uid = get_db(), session["user_id"]
    user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if request.method == "POST":
        if request.form.get("action") == "details":
            name = request.form["name"].strip()
            username = request.form["username"].strip()
            if not name or not username:
                flash("Name and username cannot be empty.")
            else:
                try:
                    db.execute("UPDATE users SET name=?, username=? WHERE id=?",
                               (name, username, uid))
                    db.commit()
                    session["name"] = name
                    flash("Profile updated. Use the new username next time you log in.")
                    return redirect(url_for("profile"))
                except sqlite3.IntegrityError:
                    flash("That username is already taken.")
        else:
            current, new = request.form["current"], request.form["new"]
            if not check_password_hash(user["password_hash"], current):
                flash("Current password is wrong.")
            elif len(new) < 6:
                flash("New password needs at least 6 characters.")
            else:
                db.execute("UPDATE users SET password_hash=? WHERE id=?",
                           (generate_password_hash(new), uid))
                db.commit()
                flash("Password changed.")
                return redirect(url_for("profile"))
    stats = {
        "products": db.execute("SELECT COUNT(*) FROM products WHERE user_id=?", (uid,)).fetchone()[0],
        "customers": db.execute("SELECT COUNT(*) FROM customers WHERE user_id=?", (uid,)).fetchone()[0],
        "pending": db.execute(
            "SELECT COALESCE(SUM(t.amount - t.amount_paid),0) FROM credit_transactions t "
            "JOIN customers c ON c.id=t.customer_id WHERE c.user_id=? AND t.status='pending'",
            (uid,)).fetchone()[0]}
    return render_template("profile.html", user=user, stats=stats, db_path=app.config["DATABASE"])


if __name__ == "__main__":
    init_db()
    print("[Database] using", app.config["DATABASE"])
    app.run(debug=True)
