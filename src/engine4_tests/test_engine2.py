"""Engine 4 tests Engine 2: the hand-built heap, the rules and the priority list.
Run from the src folder:   python engine4_tests/test_engine2.py"""
import os, random, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from engine2_logic import rules
from engine2_logic.min_heap import MinHeap, smallest
from engine2_logic.priority import attention_list


class HeapTests(unittest.TestCase):
    def test_pops_come_out_in_sorted_order(self):
        random.seed(7)
        numbers = [random.randint(-50, 50) for _ in range(500)]
        heap = MinHeap()
        for n in numbers:
            heap.push(n, n)
            self.assertTrue(heap.is_valid())
        self.assertEqual([heap.pop()[0] for _ in range(len(heap))], sorted(numbers))

    def test_building_all_at_once_gives_the_same_result(self):
        random.seed(11)
        numbers = [random.randint(0, 1000) for _ in range(300)]
        heap = MinHeap.from_pairs((n, n) for n in numbers)
        self.assertTrue(heap.is_valid())
        self.assertEqual([heap.pop()[0] for _ in range(len(heap))], sorted(numbers))

    def test_mixing_pushes_and_pops_keeps_the_heap_valid(self):
        random.seed(3)
        heap, mirror = MinHeap(), []
        for _ in range(400):
            if mirror and random.random() < 0.4:
                self.assertEqual(heap.pop()[0], min(mirror)); mirror.remove(min(mirror))
            else:
                n = random.randint(0, 99); heap.push(n, n); mirror.append(n)
            self.assertTrue(heap.is_valid())
        self.assertEqual(len(heap), len(mirror))

    def test_peek_does_not_remove(self):
        heap = MinHeap(); heap.push(5, "five"); heap.push(2, "two")
        self.assertEqual(heap.peek(), (2, "two")); self.assertEqual(len(heap), 2)

    def test_empty_heap_raises(self):
        heap = MinHeap()
        self.assertTrue(heap.is_empty())
        with self.assertRaises(IndexError): heap.pop()
        with self.assertRaises(IndexError): heap.peek()

    def test_equal_keys_come_out_in_the_order_pushed(self):
        heap = MinHeap()
        for name in "abcdef": heap.push(1, name)
        self.assertEqual([heap.pop()[1] for _ in range(6)], list("abcdef"))

    def test_tuple_keys_and_items_that_cannot_be_compared(self):
        heap = MinHeap()
        heap.push((1, -5), {"x": 1}); heap.push((1, -9), {"x": 2}); heap.push((0, 0), {"x": 3})
        self.assertEqual([heap.pop()[1]["x"] for _ in range(3)], [3, 2, 1])

    def test_smallest_k_matches_sorting(self):
        random.seed(5)
        numbers = [random.randint(0, 99) for _ in range(120)]
        self.assertEqual([k for k, _ in smallest(((n, n) for n in numbers), 10)], sorted(numbers)[:10])
        self.assertEqual(len(smallest([(1, "a")], 5)), 1)


class RuleBoundaryTests(unittest.TestCase):
    def test_stock_status_around_the_reorder_level(self):
        self.assertEqual([rules.stock_status(q, 5) for q in (0, 1, 4, 5, 6)], ["out", "low", "low", "low", "ok"])

    def test_expiry_status_around_the_window(self):
        self.assertEqual([rules.expiry_status(d, 15) for d in (-1, 0, 14, 15, 16)], ["expired", "soon", "soon", "soon", "ok"])

    def test_days_until_and_overdue(self):
        self.assertEqual(rules.days_until("2026-12-20", "2026-12-16"), 4)
        self.assertEqual(rules.days_until("2026-12-10", "2026-12-16"), -6)
        self.assertEqual(rules.days_overdue("2026-12-10", "2026-12-16"), 6)

    def test_credit_state(self):
        self.assertEqual([rules.credit_state(500, p) for p in (0, 200, 499.9995, 500)], ["not paid", "partly paid", "paid", "paid"])

    def test_payment_limits(self):
        self.assertIsNotNone(rules.check_payment(500, 0, 0))
        self.assertIsNotNone(rules.check_payment(500, 0, -5))
        self.assertIsNone(rules.check_payment(500, 0, 500))
        self.assertIsNone(rules.check_payment(500, 200, 300))
        self.assertIsNotNone(rules.check_payment(500, 200, 300.01))

    def test_sale_line_checks_in_order(self):
        today = "2026-12-16"
        self.assertIn("expired", rules.check_sale_line("X", 1, 5, 0, "2026-12-15", today))      # expired wins over the missing price
        self.assertIn("Set a price", rules.check_sale_line("X", 1, 5, 0, None, today))
        self.assertEqual(rules.check_sale_line("X", 6, 5, 10, None, today), "Only 5 of X in stock.")
        self.assertIsNone(rules.check_sale_line("X", 5, 5, 10, "2026-12-16", today))             # expires today: still sellable


class PriorityTests(unittest.TestCase):
    def sample(self):
        products = [
            {"id": 1, "name": "Low A", "quantity": 1, "reorder_level": 2, "expiry_date": None},
            {"id": 2, "name": "Low B", "quantity": 2, "reorder_level": 2, "expiry_date": None},
            {"id": 3, "name": "Out", "quantity": 0, "reorder_level": 2, "expiry_date": None},
            {"id": 4, "name": "Soon", "quantity": 9, "reorder_level": 2, "expiry_date": "2026-12-20"},
            {"id": 5, "name": "Gone", "quantity": 9, "reorder_level": 2, "expiry_date": "2026-12-10"},
            {"id": 6, "name": "Fine", "quantity": 9, "reorder_level": 2, "expiry_date": "2029-01-01"},
        ]
        credits = [{"customer_id": 1, "name": "Late 3", "balance": 100, "days": 3, "state": "Not paid"},
                   {"customer_id": 2, "name": "Late 9", "balance": 50, "days": 9, "state": "Partly paid"}]
        return products, credits

    def test_order_of_tiers_and_inside_each_tier(self):
        products, credits = self.sample()
        top, total = attention_list(products, credits, "2026-12-16", 15, limit=20)
        self.assertEqual([p["title"] for p in top], ["Gone", "Late 9", "Late 3", "Soon", "Out", "Low A", "Low B"])
        self.assertEqual(total, 7)

    def test_limit_and_total(self):
        products, credits = self.sample()
        top, total = attention_list(products, credits, "2026-12-16", 15, limit=3)
        self.assertEqual([p["title"] for p in top], ["Gone", "Late 9", "Late 3"]); self.assertEqual(total, 7)

    def test_result_does_not_depend_on_input_order(self):
        products, credits = self.sample()
        a = [p["title"] for p in attention_list(products, credits, "2026-12-16", 15, 20)[0]]
        random.seed(1); random.shuffle(products); random.shuffle(credits)
        b = [p["title"] for p in attention_list(products, credits, "2026-12-16", 15, 20)[0]]
        self.assertEqual(a, b)

    def test_nothing_to_report(self):
        top, total = attention_list([{"id": 1, "name": "Fine", "quantity": 50, "reorder_level": 2, "expiry_date": None}], [], "2026-12-16", 15)
        self.assertEqual((top, total), ([], 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
