# Explanation 037: the spill buffer

**Commit explained:** `d0982fb` "Hold records and spill them sorted" (commit 95). It adds `OVERHEAD`
and the class `SpillBuffer` to `dagrun/shuffle.py`, 42 lines, and two tests.

## What it is for

**The brief's Layer 2 asks for this.** "Accumulate Map output partitions in a fixed-size memory buffer;
when usage reaches 80% of the worker's budget, sort and spill a compressed run file to local temp
storage."

**`SpillBuffer` is that buffer.**
- A map task hands it lists of records.
- Before a list would take its charge past 80% of the budget, it sorts what it holds and writes it out
  with `write_run` (explanations 035 and 036). It writes one run per range partition.
- `finish` spills the rest and returns every run as `(partition, path, size)`.

**Range partitions are what a sort needs.**
- Partition 0 gets the smallest records, partition 1 the next range, and so on.
- Each reduce task merges one partition's runs into a sorted part.
- Concatenating the parts in partition order gives the whole sorted output (DESIGN.md step 6).

## A concrete input, traced

`work/spill_trace_d0982fb.py` runs the second test's records (`work/spill-trace-d0982fb.txt`):

```
limit 838,860, bounds [b'b', b'd', None]
after extend: held 342 = 6 + 56 * 6, records [b'd', b'a', b'c', b'b', b'e', b'a']
sorted: [b'a', b'a', b'b', b'c', b'd', b'e'] bisect_left for b'b' from 0: 2 for b'd' from 2: 4 | bisect_right for b'b': 3
after spill: held 0 records []
partition 0: s0m0a0-0, 27 bytes, [b'a', b'a']
partition 1: s0m0a0-1, 28 bytes, [b'b', b'c']
partition 2: s0m0a0-2, 28 bytes, [b'd', b'e']
partition 1: s0m0a0-3, 24 bytes, [b'c']
```

1. **`SpillBuffer(prefix, 1 << 20, [b"b", b"d"])`**
   - The limit is 80% of 1,048,576 bytes, rounded down: 838,860.
   - The bounds become `[b"b", b"d", None]`. The `None` stands for "everything else", the last
     partition.
2. **`extend([b"d", b"a", b"c", b"b", b"e", b"a"])`**
   - The six one-byte records cost 6 + 56 × 6 = 342 bytes.
   - That is far under the limit, so they are held unsorted.
3. **`spill()` sorts them to `[a, a, b, c, d, e]` and walks the bounds.**

   | Partition | Bound | Where the cut falls | Records |
   | --- | --- | --- | --- |
   | 0 | `b"b"` | `bisect_left` finds the first index holding `b"b"` or more: 2 | indices 0 and 1, `[a, a]` |
   | 1 | `b"d"` | the search starts at 2 and finds 4 | `[b, c]` |
   | 2 | `None` | the end, 6 | `[d, e]` |

   Each slice is written by `write_run` to `prefix-0`, `-1` and `-2`, and the buffer is emptied.
4. **`extend([b"c"])` holds one record, which costs 57.**
5. **`finish()` spills it.**
   - Partition 0's cut is at 0, so partition 0 is empty and gets no run.
   - Partition 1 takes `[c]` as run 3.
   - Partition 2 is empty.

**The result lists four runs.** Partition 1 has two of them, one from each spill. A reduce task for
partition 1 will merge both.

**The run sizes match explanation 036's format.** `[b"a", b"a"]` is 27 bytes:
- a 4-byte length;
- a compressed block of 19 bytes;
- the 4-byte marker.

## The module, line by line

```python
# What a held record costs beyond its length, measured for log rows: 47.3 bytes of object header,
# allocator rounding and list slot, plus 8 for its slot in a partition's slice while spilling
OVERHEAD = 56
```

**DESIGN.md asks for exactly this:** "Charge each combiner entry its encoded size plus a measured
per-entry overhead." Python objects are far larger than their payload.

`work/row_overhead_probe.py` measured it (`work/row-overhead-probe.txt`). It held the 2,176,388 log rows
of the first 100 MiB in one list, as `extend` does.

| Measure | Bytes |
| --- | --- |
| `VmRSS` added | 205,582,336 |
| Per row | 94.4 |
| Per row beyond its 47.2 bytes of payload | 47.3 |

**Where the 47.3 bytes go:**

| Part | Bytes a row |
| --- | --- |
| The `bytes` header: reference count, type pointer, length, cached hash, and the trailing zero byte | 33 |
| The list's pointer to the row | 8 |
| The list's spare slots: 2,210,536 slots for 2,177,187 rows | 0.1 |
| The remainder, mostly pymalloc rounding each object up to a 16-byte size class | about 6.2 |

The size classes the probe found for the first 200,000 sorted rows were mostly 80 and 96 bytes.

**The spill needs more for a while.**
- **Sorting** peaked 6.1 bytes a row higher (`VmHWM`). Timsort's merge space, at most half a pointer a
  row, accounts for 4 of them.
- **Slicing a partition** copies its pointers: up to 8 bytes a row if one partition holds everything.

The two never overlap, since the sort ends before the slicing starts, so 47.3 + 8 rounds up to 56.

```python
class SpillBuffer:
    """A map task's records, held until they would pass 80% of budget bytes, then sorted and spilled.

    Each spill writes one run per range partition. bounds lists the first record of each partition but
    the first, in order: partition p holds the records r with bounds[p - 1] <= r < bounds[p].
    """

    def __init__(self, prefix, budget, bounds=()):
        self.prefix, self.limit, self.bounds = prefix, budget * 4 // 5, [*bounds, None]
        self.records, self.held, self.runs = [], 0, []  # runs: (partition, path, size), in spill order
```

**`budget * 4 // 5` is 80% in integer arithmetic.** It is exact, with no float rounding: 1,048,576 × 4
= 4,194,304, and 4,194,304 // 5 = 838,860.

**`[*bounds, None]` copies the bounds into a new list and appends the sentinel.**
- It accepts any iterable: a tuple, a list, or the default `()`, which means one partition.
- The `None` lets `spill` treat the last partition like the others.

**`prefix` names this task attempt's runs.** Each run adds `-<number>`. The number counts the
attempt's runs, so no two runs of one attempt collide, and `write_run`'s `"x"` mode would catch it if
they did.

**The state is three fields:**
- `records`, the held list;
- `held`, its charge in bytes;
- `runs`, the runs written so far.

```python
    def extend(self, records):
        """Hold a list of records, first spilling what is held if they would take it past the limit."""
        cost = sum(map(len, records)) + OVERHEAD * len(records)  # the same records always cost the same
```

**`sum(map(len, records))` adds the lengths in C,** as `cuts` does (explanation 030).

**The charge is a pure function of the records.** A retried attempt that reads the same input
therefore spills at the same points and writes the same runs.
- DESIGN.md: "A fixed budget makes spill points, and therefore partial sums, repeat exactly across runs
  and attempts."
- **Measuring RSS instead would move the spill points** with allocator state, free lists and whatever
  else the worker did before.

```python
        if self.held + cost > self.limit and self.records:
            self.spill()
        self.records += records
        self.held += cost
```

**It spills before adding,** so what it holds stays at or under the limit, given lists smaller than the
limit. Map tasks pass one list per 128 KiB block, about 2,700 log rows.

**`and self.records` keeps an empty buffer from spilling.** A list whose cost alone passes the limit
is held anyway. The next call or `finish` spills it.

**`self.records += records` extends the held list in place.** In bytecode it is
`LOAD_ATTR records`, `BINARY_OP 13 (+=)` and `STORE_ATTR records` (`work/dis-extend-d0982fb.txt`).
- **For a list, `+=` calls `list.__iadd__`.** It copies the pointers into the list's own array and
  returns the same list.
- **It does not build a new list,** as `self.records = self.records + records` would.
- **The array grows by about 12.5% when full,** so appending stays cheap on average.

```python
    def spill(self):
        """Sort what is held and write each partition's share of it as a run."""
        self.records.sort()
```

**`list.sort` sorts in place with Timsort.**
- It is stable, and it costs O(n log n) comparisons, fewer on input that is partly ordered.
- **Every key is `bytes`, so CPython calls `bytes`' comparison directly.** That comparison is
  `memcmp` over the shorter length, then the shorter record first: the order of `LC_ALL=C sort`.
- **Record 022 timed it** at 758–763 ms for 2,176,388 rows in five spills, 1.31–1.32× glibc's
  `qsort` on the same groups.

```python
        start = 0
        for partition, bound in enumerate(self.bounds):
            end = len(self.records) if bound is None else bisect.bisect_left(self.records, bound, start)
```

**`bisect.bisect_left(a, x, lo)` is a binary search over the sorted list `a`, starting at index `lo`.**
- It returns the first index `i >= lo` with `a[i] >= x`, which is where the partition ending at `x`
  stops.
- **Each search costs about log₂ n comparisons:** 19 for 519,000 rows.
- **Starting from `start` skips the earlier partitions.**

**Why `_left`.** A record equal to a bound belongs to the next partition, as the docstring says:
`bounds[p - 1] <= r < bounds[p]`. In the trace, `bisect_right` would have put `b"b"` into partition 0
(index 3); a seeded bug that tried it was caught.

```python
            if start < end:
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, self.records[start:end])))
            start = end
```

**An empty partition writes nothing.** Otherwise a skewed spill would leave runs holding only a
marker.

**`self.records[start:end]` copies the slice's pointers,** which is the 8 bytes a row charged above.
`write_run` then cuts it into blocks, compresses them and writes the file (explanation 035).

```python
        self.records, self.held = [], 0
```

**A new empty list replaces the held one.** Dropping the last reference to the old list frees it.
Freeing it decrements each row's reference count, in sorted order, which jumps across memory. Record
022 attributes part of its 56–59 ms remainder to that, as an interpretation.

```python
    def finish(self):
        """Spill what is still held and return every run as (partition, path, size)."""
        if self.records:
            self.spill()
        return self.runs
```

**The last spill holds less than the limit.** In record 022 it held 98,319 rows against 519,500 for the
others.

**The returned list is what the map task will report:**
- run count, the length of the list;
- spilled bytes, the sum of the sizes;
- each run's partition, which decides the reduce task that reads it.

## The tests, line by line

```python
class SpillBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "s0m0a0")
```

**Runs go into a new temporary directory, removed even if the test fails.** The prefix is shaped like
an attempt's name: stage 0, map task 0, attempt 0.

```python
    def test_held_records_spill_sorted_before_they_pass_80_percent_of_the_budget(self):
        rows = [b"%06d" % (i * 7919 % 10_000) for i in range(10_000)]  # 0 to 9999, shuffled
```

**7919 is prime and does not divide 10,000,** so `i * 7919 % 10_000` takes every value from 0 to 9999
exactly once. The trace's first rows are `000000`, `007919`, `005838`, `003757` and `001676`, and all
10,000 are distinct.

```python
        buffer = SpillBuffer(self.prefix, (6 + OVERHEAD) * 1_000 * 5 // 4)  # holds 1,000 such rows
        for i in range(0, len(rows), 100):
            buffer.extend(rows[i:i + 100])
            self.assertLessEqual(buffer.held, buffer.limit)
```

**The budget is computed back from the limit,** so that the limit is exactly 1,000 rows:
- (6 + 56) × 1,000 × 5 // 4 = 77,500;
- 77,500 × 4 // 5 = 62,000.

**Each list of 100 rows costs 6,200.** The trace shows `held` after each of the first 12 lists:
`6200, 12400, …, 62000, 6200, 12400`.
- After the tenth list it equals the limit, which is allowed, since the test is `>`.
- The eleventh list would pass it, so the buffer spills 1,000 rows first.

The assertion checks after every list that the charge never passes the limit.

```python
        runs = buffer.finish()
        self.assertEqual([len(list(read_run(path))) for _, path, _ in runs], [1_000] * 10)
        for _, path, size in runs:
            self.assertEqual(size, os.path.getsize(path))
            self.assertEqual(list(read_run(path)), sorted(read_run(path)))
        self.assertEqual(sorted(r for _, path, _ in runs for r in read_run(path)), sorted(rows))
```

**The checks:**
- ten runs of exactly 1,000 records: nine spills at the limit, and the tenth from `finish`;
- each reported size is the file's;
- each run is sorted;
- together, the runs hold exactly the input. The generator expression reads every run back for this.

```python
    def test_each_spill_writes_one_run_per_range_partition_that_has_records(self):
        self.assertEqual(SpillBuffer(self.prefix, 1 << 20).finish(), [])
        buffer = SpillBuffer(self.prefix, 1 << 20, [b"b", b"d"])
        ...
```

**A buffer that never held anything writes no runs.** The rest is the trace above. The expected list
pins down the partition of every run and its records, in spill order.

## Seeded bugs

Each was put into `dagrun/shuffle.py` alone, and the whole suite run against it:

| Bug | Caught by |
| --- | --- |
| The records not sorted before the cuts | both tests |
| Spilling only once the charge is already past the limit | the first test's `held <= limit` |
| `bisect_right` | the second test: `b"b"` lands in partition 0 |
| `start` never advanced | the second test: partitions overlap |
| Empty partitions written | the second test: two runs too many |
| The held records not cleared after a spill | both tests: records repeat |
| `finish` dropping what is still held | both tests |
| The whole budget as the limit | the first test: runs of 1,250 |
| No overhead charged | the first test: one run of all 10,000 rows |
| Runs named by partition, not by count | both tests: the second spill hits `FileExistsError` |

All ten are caught.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle -v
python3 work/spill_trace_d0982fb.py
taskset -c 3 python3 work/spill_probe_d0982fb.py
```

## How it fits the project

| Piece | Where it is explained |
| --- | --- |
| The runs | explanations 035 and 036 |
| Their blocks | `cuts` and marshal's format 2: explanations 029–031 |

**Record 022 measured the buffer on the 2,176,388 log rows,** with a 64 MiB budget and four partitions:
- five spills, 20 runs and 22.5 MB, in about 1.59 s;
- 1.006–1.008× the same spills written by hand;
- sorting 48% and zlib 34%.

**Next:**
1. The merge, which streams one partition's runs through `heapq.merge`.
2. The sort job, which samples bounds, runs map tasks that feed this buffer and reduce tasks that
   merge. Its workers are capped at 128 MiB.

## A question to reason through

Two attempts of the same map task read the same 128 KiB blocks. One runs in a worker that has just
started; the other runs in a worker that already ran three tasks, so its heap is fragmented.
1. Do the two attempts spill at the same points and write runs with the same records? Which line makes
   that so?
2. Suppose `extend` spilled when the worker's `VmRSS` passed 80% of its cap. What could differ between
   the attempts? Why would that matter once milestone 3 adds the combiner, which sums counts within a
   spill?
3. `OVERHEAD` was measured for 47-byte log rows. For 600-byte rows, glibc's `malloc` holds each object
   instead of pymalloc. Is 56 then too little or too much, and by roughly how much per row?
