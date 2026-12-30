"""Engine 2 demo for the viva. Run from the src folder:   python engine2_logic/heap_demo.py
Shows the heap working step by step, then ranks sample shop problems the same way the dashboard does."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from engine2_logic.min_heap import MinHeap
from engine2_logic.priority import attention_list

print("1. Push five numbers, watching the smallest rise to the top")
heap = MinHeap()
for n in (40, 15, 60, 8, 25):
    heap.push(n, f"item {n}")
    print(f"   push {n:>2} -> smallest is now {heap.peek()[0]:>2} | heap array: {[e[0] for e in heap._items]} | valid: {heap.is_valid()}")

print("\n2. Pop everything: the numbers come out in order")
print("   ", [heap.pop()[0] for _ in range(len(heap))])

print("\n3. Rank sample shop problems (the dashboard 'Needs attention first' list)")
products = [
    {"id": 1, "name": "CZ-3 TAB", "quantity": 1, "reorder_level": 2, "expiry_date": "2029-06-30"},
    {"id": 2, "name": "CYCLOPAM DROPS", "quantity": 2, "reorder_level": 2, "expiry_date": "2026-12-10"},
    {"id": 3, "name": "TAZLOC-BETA 50MG TAB", "quantity": 9, "reorder_level": 2, "expiry_date": "2026-12-20"},
    {"id": 4, "name": "ORAXIN SYRUP", "quantity": 0, "reorder_level": 2, "expiry_date": None},
]
credits = [{"customer_id": 1, "name": "Ramesh Kumar", "balance": 500, "days": 7, "state": "Not paid"}]
top, total = attention_list(products, credits, "2026-12-16", 15)
for rank, p in enumerate(top, 1):
    print(f"   {rank}. [{p['label']:<12}] {p['title']}: {p['detail']}")
print(f"   ({total} problems found, most urgent first)")
