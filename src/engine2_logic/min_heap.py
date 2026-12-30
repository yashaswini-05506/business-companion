"""Engine 2: a binary min-heap built by hand (it does NOT use Python's heapq).

The smallest key is always at index 0. For the entry at index i:
    parent = (i - 1) // 2     left child = 2*i + 1     right child = 2*i + 2
Every parent is smaller than or equal to its children (the "heap property").
Entries with equal keys come out in the order they were pushed (a counter breaks ties).

    push, pop         O(log n)      peek       O(1)
    from_pairs (build the whole heap at once)   O(n)
"""


class MinHeap:
    def __init__(self):
        self._items = []      # each entry is (key, order, item)
        self._order = 0       # counts pushes, so equal keys keep their order

    def __len__(self):
        return len(self._items)

    def is_empty(self):
        return not self._items

    # ---- helpers -------------------------------------------------------
    def _before(self, i, j):
        """True when the entry at i must come out before the entry at j."""
        key_i, order_i, _ = self._items[i]
        key_j, order_j, _ = self._items[j]
        return (key_i, order_i) < (key_j, order_j)

    def _swap(self, i, j):
        self._items[i], self._items[j] = self._items[j], self._items[i]

    def _sift_up(self, i):
        while i > 0:
            parent = (i - 1) // 2
            if not self._before(i, parent):
                break
            self._swap(i, parent)
            i = parent

    def _sift_down(self, i):
        size = len(self._items)
        while True:
            left, right, smallest = 2 * i + 1, 2 * i + 2, i
            if left < size and self._before(left, smallest):
                smallest = left
            if right < size and self._before(right, smallest):
                smallest = right
            if smallest == i:
                break
            self._swap(i, smallest)
            i = smallest

    # ---- public operations ---------------------------------------------
    def push(self, key, item):
        self._items.append((key, self._order, item))
        self._order += 1
        self._sift_up(len(self._items) - 1)

    def peek(self):
        if not self._items:
            raise IndexError("peek from an empty heap")
        key, _, item = self._items[0]
        return key, item

    def pop(self):
        """Remove and return (key, item) with the smallest key."""
        if not self._items:
            raise IndexError("pop from an empty heap")
        top = self._items[0]
        last = self._items.pop()
        if self._items:
            self._items[0] = last
            self._sift_down(0)
        return top[0], top[2]

    @classmethod
    def from_pairs(cls, pairs):
        """Build a heap from (key, item) pairs in O(n): fill the array, then sift down from the last parent."""
        heap = cls()
        for key, item in pairs:
            heap._items.append((key, heap._order, item))
            heap._order += 1
        for i in range(len(heap._items) // 2 - 1, -1, -1):
            heap._sift_down(i)
        return heap

    def is_valid(self):
        """Check the heap property (used by the tests and the demo)."""
        return all(not self._before(i, (i - 1) // 2) for i in range(1, len(self._items)))


def smallest(pairs, k):
    """The k entries with the smallest keys, in order: build the heap in O(n), then pop k times."""
    heap = MinHeap.from_pairs(pairs)
    return [heap.pop() for _ in range(min(k, len(heap)))]
