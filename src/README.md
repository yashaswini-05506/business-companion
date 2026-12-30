# Business Companion (Theme 3 - Ledger and Money Systems)

A web app for small shops (grocery or medical): stock with low-stock alerts, expiry tracking (15-day window),
billing with itemised bills, a customer ID and purchase history for regular customers, credit with due dates,
payment receipts, reminders, reports, a shop assistant, and a MongoDB copy of the data.

KLE Technological University, BCA Semester V, Mini Project 24EBCP302.

## Run it

```
cd src
pip install -r requirements.txt
python engine1_db/seed.py sindhu mypassword     # optional demo data (any username and a 6+ character password)
python app.py
```

Open http://127.0.0.1:5000

## Main features

| Feature | Where |
| --- | --- |
| Products, categories, batch and pack, expiry date | Products |
| Low stock page: every product at or below its reorder level (out of stock first), sidebar count, reorder list as CSV, names in the login pop-up | Low stock |
| Load the medicine list in one click (with medical categories such as Antibiotic or Blood Pressure Medicine), or import any CSV | Products, Import CSV |
| Fill in price, quantity, expiry, batch and pack for many products on one page | Products, Edit all details |
| When you add a product, its medical category and note come from the reference list (`src/engine1_db/data/product_categories.csv`) | Products, Add product |
| Sell several items on one bill, stock reduces, cash or credit | Billing |
| Customer ID (CUST-0001), search by ID, purchase history | Customer credit |
| Credit, partial payments, receipts, WhatsApp message | Customer ledger |
| Overdue and due-soon reminders, login pop-up | Payment reminders |
| Dashboard panel ranking the most urgent problems (expired, overdue, expiring, out of stock, low stock) using the hand-built heap | Overview |
| Send any bill or receipt on WhatsApp: shows the exact message, any number can be typed, copy button | Bill and receipt pages |
| Inventory, expiry, sales and pending-payment reports with CSV download and print | Reports |
| Assistant answering questions from the shop's own data | Assistant |
| Live copy of all data in MongoDB (optional) | `src/engine1_db/mongo_sync.py` |

## Folder map

| Folder | Owner | Contents |
| --- | --- | --- |
| `src/engine1_db/` | Engine 1 (DBMS) | `schema.sql`, `seed.py`, `queries.sql`, `bypass_proof.py`, `mongo_sync.py`, `data/` |
| `src/engine2_logic/` | Engine 2 (DS) | hand-built min-heap, business rules, priority list, `DESIGN.md` |
| `src/engine3_web/` | Engine 3 (Web) | templates and CSS |
| `src/engine4_tests/` | Engine 4 (SE) | `test_app.py` (97 tests), `test_engine2.py` (18 tests) and an 81-check end-to-end script |
| `src/app.py` | shared | routes and business rules |
| `00_Admin_and_Logs/` ... `05_Gate4_...` | all | gate documents, roster, AI usage log |

## Tests and proofs

```
cd src
python engine4_tests/test_app.py       # 97 automated tests
python engine4_tests/test_engine2.py   # 18 tests of the heap, the rules and the priority list
python engine4_tests/e2e_medicines.py  # 81 end-to-end checks of every feature with the medicine list
python engine1_db/bypass_proof.py      # the database refuses 17 kinds of bad data directly
```

## MongoDB (optional)

Install MongoDB Community Server (`pip install pymongo` is in `requirements.txt`). The app then copies every add, edit and delete to the
database `business_companion`. SQLite stays the main database. Without MongoDB the app works normally.
