# AI Usage Log

Rule: AI is allowed only if the student can explain every line. The "Changed / Verified by Student"
column must be filled in by the member who reviewed the work. Update before every Gate.

| Date | Member (Engine) | Tool Used | What Was Asked | What Was Changed / Verified by Student | File Affected |
| --- | --- | --- | --- | --- | --- |
| 2026-12-10 | Team | Claude (Anthropic) | Starter Flask + SQLite app from the Gate 1 requirements: login, products, low-stock alerts | TODO: describe what you reviewed and understood | src/app.py |
| 2026-12-10 | Team | Claude (Anthropic) | Customer credit ledger, due dates, payment reminders, reports with CSV export | TODO | src/app.py, src/engine3_web/templates/ |
| 2026-12-10 | Team (Engine 3) | Claude (Anthropic) | Dashboard redesign, expiry tracker (15-day window), login pop-up, profile page | TODO | src/engine3_web/ |
| 2026-12-11 | Sindhu (Engine 1) | Claude (Anthropic) | Move schema to schema.sql, add CHECK/FK/UNIQUE constraints, indexes, cascade delete, seed script, direct-DB bypass proof | TODO: run bypass_proof.py and explain each constraint | src/engine1_db/ |
| 2026-12-11 | Yashaswini (Engine 4) | Claude (Anthropic) | Automated tests for boundaries, failure modes and data isolation | TODO | src/engine4_tests/test_app.py |
| 2026-12-12 | Sindhu (Engine 1) | Claude (Anthropic) | Payments table, overpayment trigger, receipts | TODO: describe what you checked | src/engine1_db/schema.sql, src/app.py |
| 2026-12-13 | Sindhu (Engine 1) | Claude (Anthropic) | Live MongoDB copy of the data (mongo_sync.py) | TODO: describe what you checked | src/engine1_db/mongo_sync.py |
| 2026-12-14 | Team (Engine 3) | Claude (Anthropic) | Shop assistant that answers from the shop's own data | TODO: describe what you checked | src/app.py |
| 2026-12-15 | Sindhu (Engine 1) | Claude (Anthropic) | Billing tables (sales, sale_items) and 17-case bypass proof | TODO: describe what you checked | src/engine1_db/ |
| 2026-12-15 | Team (Engine 3) | Claude (Anthropic) | Customer ID, search by ID, purchase history, WhatsApp bill layout | TODO: describe what you checked | src/app.py, src/engine3_web/ |
| 2026-12-15 | Sindhu (Engine 1) | Claude (Anthropic) | Batch and pack columns, CSV import, medicine list typed from supplier bill photos | TODO: describe what you checked | src/engine1_db/, src/app.py |
| 2026-12-16 | Sindhu (Engine 1) | Claude (Anthropic) | Notes column, and applying the medical categories from the Word list to the medicines | TODO: compare the categories with the Word list and the packs | src/engine1_db/schema.sql, data/medicines_from_invoices.csv |
| 2026-12-16 | Team (Engine 3) | Claude (Anthropic) | Use the medical category list automatically when a product is added or imported | TODO: explain how the name lookup works | src/app.py, src/engine3_web/templates/product_form.html |
| 2026-12-16 | Soumya (Engine 2) | Claude (Anthropic) | Hand-built min-heap, rule engine, priority list and design document | TODO: explain sift-up and sift-down line by line | src/engine2_logic/ |
| 2026-12-16 | Team (Engine 3) | Claude (Anthropic) | WhatsApp panel on bills and receipts: exact message, any number, copy button | TODO | src/engine3_web/templates/_whatsapp.html |
