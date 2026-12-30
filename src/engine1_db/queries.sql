-- Engine 1: key queries used by the application (? = parameter)

-- Q1 Low-stock products (FR-04, FR-05)
SELECT * FROM products WHERE user_id = ? AND quantity <= reorder_level ORDER BY quantity;

-- Q2 Customer outstanding balance: JOIN + SUM + GROUP BY (FR-08)
SELECT c.name, COALESCE(SUM(t.amount - t.amount_paid), 0) AS outstanding
FROM customers c LEFT JOIN credit_transactions t
     ON t.customer_id = c.id AND t.status = 'pending'
WHERE c.user_id = ?
GROUP BY c.id ORDER BY c.name;

-- Q3 Overdue payments (FR-09, FR-10)
SELECT c.name, c.phone, t.due_date, t.amount - t.amount_paid AS balance
FROM credit_transactions t JOIN customers c ON c.id = t.customer_id
WHERE c.user_id = ? AND t.status = 'pending' AND t.due_date < date('now')
ORDER BY t.due_date;

-- Q4 Products expired or expiring within 15 days
SELECT * FROM products
WHERE user_id = ? AND expiry_date IS NOT NULL AND expiry_date <= date('now', '+15 days')
ORDER BY expiry_date;

-- Q5 Inventory report with stock value (FR-12)
SELECT name, category, price, quantity, price * quantity AS stock_value
FROM products WHERE user_id = ? ORDER BY category, name;

-- Q6 Receipt details for one payment (JOIN across 4 tables)
SELECT p.id, p.amount AS paid_now, p.paid_on, c.name, c.phone, t.amount AS credit_total, t.date_given, t.due_date
FROM payments p
JOIN credit_transactions t ON t.id = p.transaction_id
JOIN customers c ON c.id = t.customer_id
WHERE p.id = ? AND c.user_id = ?;

-- Q7 Recent payments for the dashboard
SELECT p.id, p.amount, p.paid_on, c.name
FROM payments p
JOIN credit_transactions t ON t.id = p.transaction_id
JOIN customers c ON c.id = t.customer_id
WHERE c.user_id = ? ORDER BY p.id DESC LIMIT 4;

-- Q8 Bill with all its items (JOIN)
SELECT s.id, s.sale_date, s.customer_name, s.payment_type, i.product_name, i.quantity, i.unit_price, i.line_total, s.total
FROM sales s JOIN sale_items i ON i.sale_id = s.id
WHERE s.id = ? AND s.user_id = ? ORDER BY i.id;

-- Q9 Sales total for today and this month (aggregate)
SELECT COALESCE(SUM(CASE WHEN sale_date = date('now') THEN total END), 0) AS today,
       COALESCE(SUM(CASE WHEN sale_date >= date('now', 'start of month') THEN total END), 0) AS this_month
FROM sales WHERE user_id = ?;
