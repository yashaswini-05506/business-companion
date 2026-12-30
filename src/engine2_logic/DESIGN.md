# Engine 2: Logic and Rules (Data Structures) - Design (Gate 2, A3)

Owner: Soumya (USN 01fe24bca003). Project: Business Companion, Theme 3 - Ledger and Money Systems.

## 1. What Engine 2 does

Engine 2 decides. It holds the shop's business rules and the data structure that ranks what the
shopkeeper should deal with first. It never reads the database and never draws a screen:
Engine 3 (web) asks, Engine 2 answers, Engine 1 (database) stores.

| File | Purpose |
| --- | --- |
| `min_heap.py` | The hand-built data structure: a binary min-heap (no `heapq`) |
| `rules.py` | Business rules as pure functions: stock, expiry, credit, payment limits, sale-line checks |
| `priority.py` | Builds the "Needs attention first" ranking using the heap |
| `heap_demo.py` | Step-by-step demo for the viva |

## 2. Interface contract (Engine 3 <-> Engine 2)

| Function | Input | Output | Empty / error response |
| --- | --- | --- | --- |
| `rules.stock_status(quantity, reorder_level)` | two numbers | `"out"`, `"low"` or `"ok"` | none, always answers |
| `rules.expiry_status(days_left, window)` | days (negative = passed), window in days | `"expired"`, `"soon"` or `"ok"` | none |
| `rules.credit_state(amount, paid)` | two amounts | `"paid"`, `"partly paid"` or `"not paid"` | none |
| `rules.check_payment(amount, already_paid, payment)` | three amounts | `None` when allowed | message text when refused |
| `rules.check_sale_line(name, qty, stock, price, expiry, today)` | one bill line | `None` when allowed | message text: expired, price not set, or not enough stock |
| `priority.attention_list(products, credits, today, window, limit)` | product dicts, overdue-credit dicts | `(top problems, total count)` | `([], 0)` when nothing needs attention |

Engine 3 turns the database rows into plain dicts before calling, so Engine 2 has no database code.
Engine 1 still enforces the same limits again with CHECK constraints and a trigger, so a bad value is refused even
if Engine 2 is skipped (see `src/engine1_db/bypass_proof.py`).

## 3. Main logic: the "Needs attention first" list (numbered steps)

1. For every product with an expiry date, get the days left. If it has passed, add a problem of tier 0 (expired).
   If it is within the warning window (15 days, today counts), add tier 2 (expiring soon).
2. For every product, check stock. 0 left is tier 3 (out of stock). At or below the reorder level is tier 4 (low stock).
3. For every overdue credit, add tier 1 (overdue payment).
4. Give each problem a key `(tier, detail, name)`. The detail is days left, minus days overdue, or the quantity left,
   so inside a tier the worst case has the smallest key.
5. Put all problems into the min-heap in one go (build-heap).
6. Pop the heap `limit` times. Each pop returns the most urgent problem left.
7. Return the popped problems and the total number found. Engine 3 shows them on the dashboard and in the assistant.

## 4. Hand-built data structure: binary min-heap

An array where the entry at index `i` has its parent at `(i-1)//2` and children at `2i+1` and `2i+2`.
The rule: a parent's key is never larger than its children's keys, so the smallest key is always at index 0.

* **push:** add at the end, then swap upward while smaller than the parent (sift-up).
* **pop:** take index 0, move the last entry to index 0, then swap downward with the smaller child (sift-down).
* **build-heap:** put everything in the array, then sift down from the last parent to the root.
* Ties are broken by a push counter, so equal keys come out in the order they went in.

| Operation | Time |
| --- | --- |
| push | O(log n) |
| pop | O(log n) |
| peek | O(1) |
| build from n items | O(n) |
| take the k most urgent from n | O(n + k log n) |

## 5. Rejected alternatives and why

| Alternative | Why it was rejected |
| --- | --- |
| Sort the whole list again with `sorted()` every time the dashboard opens | Costs O(n log n) on every request even though only the top few are shown, and it hides the data-structure idea the project needs to demonstrate. |
| A sorted array with `bisect.insort` | Each insert shifts the array, O(n). Problems change on every sale, payment and stock edit, so inserts are frequent. |
| Python's built-in `heapq` | Works, but the project requires a hand-built structure that the student can explain line by line. |

Honest note: with a few hundred products every option answers instantly. The heap is chosen because the task is
"give me the next most urgent item" repeatedly, which is exactly what a priority queue does, and because it still
scales if the shop grows. The tests prove the heap returns the same order as `sorted()`.

## 6. Rule boundaries (tested)

| Rule | Below | At the limit | Above |
| --- | --- | --- | --- |
| Low stock, reorder level 5 | 6 is ok | 5 is low | 4 is low, 0 is out |
| Expiry warning, window 15 days | 16 days is ok | 15 days is soon, today is soon | yesterday is expired |
| Payment on a 500 credit with 200 paid | 300 is allowed | 300 is the limit | 300.01 is refused, 0 and negatives are refused |
| Sale line | stock 5, ask 5 is allowed | expires today is still sellable | ask 6 is refused, expired is refused, price 0 is refused |

## 7. Evidence

* `python engine4_tests/test_engine2.py` runs 18 tests: heap order against `sorted()` on random data, heap property after every
  push and pop, empty-heap errors, equal keys, rule boundaries, and the priority order.
* `python engine2_logic/heap_demo.py` shows the heap working step by step.
* Engine 3 uses these functions for the dashboard panel, the assistant, billing and payments, and the app tests check the results.

## 8. Viva card

| Level | Likely question | Short answer |
| --- | --- | --- |
| Basic | What did you build? | A min-heap and the shop's rules. The heap ranks what needs attention first. |
| Apply | Show it working. | Run `heap_demo.py`, then open the dashboard panel. |
| Analyze | Give an input that breaks it. | Equal keys, an empty list, a product expiring today, 16 days vs 15 days. All are tested. |
| Decision | Why a heap and not a sorted list? | Repeated "next most urgent" with frequent changes: O(log n) push and pop, O(n) build. A sorted array needs O(n) per insert. |
