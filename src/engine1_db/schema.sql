-- Engine 1: Data & Integrity (DBMS). Single source of truth for the database.
-- Integrity rules live HERE, so bad data is refused even if the web layer is bypassed.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL CHECK (length(trim(name)) > 0),
    username      TEXT NOT NULL UNIQUE CHECK (length(trim(username)) > 0),
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name          TEXT NOT NULL CHECK (length(trim(name)) > 0),
    category      TEXT,
    price         REAL NOT NULL CHECK (price >= 0),
    quantity      INTEGER NOT NULL CHECK (quantity >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 5 CHECK (reorder_level >= 0),
    expiry_date   TEXT CHECK (expiry_date IS NULL OR date(expiry_date) IS NOT NULL),
    batch_no      TEXT,      -- medicine batch number printed on the pack
    pack          TEXT,      -- pack size, for example 10'S or 60ML
    notes         TEXT       -- free note, for example: Verify formulation
);

CREATE TABLE IF NOT EXISTS customers (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name    TEXT NOT NULL CHECK (length(trim(name)) > 0),
    phone   TEXT,
    address TEXT
);

CREATE TABLE IF NOT EXISTS credit_transactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    amount      REAL NOT NULL CHECK (amount > 0),
    amount_paid REAL NOT NULL DEFAULT 0 CHECK (amount_paid >= 0 AND amount_paid <= amount),
    date_given  TEXT NOT NULL CHECK (date(date_given) IS NOT NULL),
    due_date    TEXT NOT NULL CHECK (date(due_date) IS NOT NULL),
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid')),
    CHECK (due_date >= date_given)
);

-- Every payment is stored, so a receipt can be generated and the history is never lost
CREATE TABLE IF NOT EXISTS payments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id INTEGER NOT NULL REFERENCES credit_transactions(id) ON DELETE CASCADE,
    amount         REAL NOT NULL CHECK (amount > 0),
    paid_on        TEXT NOT NULL CHECK (date(paid_on) IS NOT NULL)
);

-- The database itself refuses payments that add up to more than the credit given
CREATE TRIGGER IF NOT EXISTS trg_payment_not_over_credit
BEFORE INSERT ON payments
WHEN (SELECT COALESCE(SUM(amount), 0) FROM payments WHERE transaction_id = NEW.transaction_id) + NEW.amount
     > (SELECT amount FROM credit_transactions WHERE id = NEW.transaction_id) + 0.001
BEGIN
    SELECT RAISE(ABORT, 'payments exceed the credit given');
END;

-- A bill: one customer buys several items at once
CREATE TABLE IF NOT EXISTS sales (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id               INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    customer_id           INTEGER REFERENCES customers(id) ON DELETE SET NULL,   -- empty for a walk-in customer
    customer_name         TEXT NOT NULL,                                          -- kept so old bills stay readable
    credit_transaction_id INTEGER REFERENCES credit_transactions(id) ON DELETE SET NULL,
    sale_date             TEXT NOT NULL CHECK (date(sale_date) IS NOT NULL),
    total                 REAL NOT NULL CHECK (total > 0),
    payment_type          TEXT NOT NULL CHECK (payment_type IN ('cash', 'credit'))
);

-- The items on a bill (price and name are copied, so a later price change does not alter old bills)
CREATE TABLE IF NOT EXISTS sale_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id      INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    product_id   INTEGER REFERENCES products(id) ON DELETE SET NULL,
    product_name TEXT NOT NULL,
    unit_price   REAL NOT NULL CHECK (unit_price >= 0),
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    line_total   REAL NOT NULL CHECK (line_total >= 0)
);

-- Indexes for the columns the app searches and joins on most
CREATE INDEX IF NOT EXISTS idx_products_user      ON products(user_id);
CREATE INDEX IF NOT EXISTS idx_products_expiry    ON products(user_id, expiry_date);
CREATE INDEX IF NOT EXISTS idx_customers_user     ON customers(user_id);
CREATE INDEX IF NOT EXISTS idx_credit_cust_status ON credit_transactions(customer_id, status, due_date);
CREATE INDEX IF NOT EXISTS idx_payments_txn       ON payments(transaction_id);
CREATE INDEX IF NOT EXISTS idx_sales_user_date    ON sales(user_id, sale_date);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale    ON sale_items(sale_id);
