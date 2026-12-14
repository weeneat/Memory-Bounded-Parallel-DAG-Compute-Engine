# Explanation 049: holding pairs without a combiner

**Commit explained:** `4b9ff81` "Hold a map task's pairs without a combiner" (commit 126).
- **`dagrun/combine.py`:** `PAIR` and `PairBuffer`.
- **`tests/test_combine.py`:** a `block_sizes` helper and one new test.

## Why it exists

**Milestone 3's check measures the combiner against its absence:** "Record peak RSS per worker, run
count and spilled bytes, with and without the combiner." Without one, a map task must hold and spill
every pair it makes.

**Not every grouping can fold.**
- Collecting each key's values into a list, as milestone 4's `group_by_key` without a reduce will,
  has no partial smaller than its input.
- Such a job needs exactly this buffer.

## A concrete input, traced

**A budget that holds four pairs of 6-byte keys,** in two partitions (`work/pairs-trace-4b9ff81.txt`):

```
budget 830, limit 664, a 6-byte key's pair costs 166
```

| Pair | Test | What happens | `held` after |
| --- | --- | --- | --- |
| `(b"000001", 5)` | 0 + 166 ≤ 664 | held | 166 |
| `(b"000002", 7)` | 332 ≤ 664 | held | 332 |
| `(b"000001", 3)` | 498 ≤ 664 | held, **not folded** | 498 |
| `(b"000003", 1)` | 664 = limit, not over | held | 664 |
| `(b"000001", 9)` | 830 > 664 | **spill first**, then held | 166 |

**The spill.**
- **All three keys go to partition 0,** because their crc32 is even.
- **The run is sorted by key, but `000001`'s two pairs keep the order they came in:**

  ```
  (0, [(b'000001', 5), (b'000001', 3), (b'000002', 7), (b'000003', 1)])
  ```

  5 before 3, which is arrival order, not value order.
- **Partition 1 has no pairs, so it gets no run.**
- **The final `spill()` writes `(b'000001', 9)` as run `m0-1`.**

**A `CombineBuffer` would have held three entries:** `000001` at 5 + 3 = 8, then 17 after the last
pair. That is the difference being measured.

## The code, line by line

```python
# What a held unfolded pair costs beyond its key's length, measured at 125-157 bytes for 0.1-1 million
# pairs: its tuple, the key's object header, an int partial, its list slot and 8 bytes while it spills
PAIR = 160
```

**Measured as `ENTRY` was** (explanation 045) by `work/pair_probe.py`.
- **Each case ran in a fresh process,** and pairs were made as they arrived.
- **`VmRSS` was read before and after `extend`,** then `VmHWM` after `/proc/self/clear_refs` and
  `spill`.
- **This time the probe also printed `VmSwap`, which stayed 0.** Calibre's conversions had left
  1.3 GB free, and a page swapped out would have hidden part of the cost.

| Values | Held, beyond the key | Spill's peak, beyond the key |
| --- | --- | --- |
| COUNT's `1` | 117.6–123.1 | 125.5–131.8 |
| SUM's 1–1,999 | 145.6–149.8 | 153.4–157.4 |

**What a held pair is made of:**
- **a 2-tuple,** 64 bytes;
- **the key object,** 45–48 bytes beyond its length after rounding;
- **the int,** 32 bytes. CPython keeps one shared object for each int from −5 to 256, so COUNT's `1`
  costs nothing. That is the 28-byte gap between the rows;
- **the list's slot,** 8 bytes plus over-allocation.

**Unlike a dict entry, a pair's cost does not step with size:** a list grows by small fractions, not
by doubling an index. `PAIR` takes the largest value measured, 157.4, rounded up.

```python
class PairBuffer:
    def __init__(self, prefix, budget, partitions):
        self.prefix, self.limit, self.partitions = prefix, budget * 4 // 5, partitions
        self.pairs, self.held, self.runs = [], 0, []  # runs: (partition, path, size), in spill order
```

**The same shape as `CombineBuffer`:** `extend`, `spill` and `runs`. A map task can use either. It
needs no fold.

```python
    def extend(self, pairs):
        for pair in pairs:
            if self.held + len(pair[0]) + PAIR > self.limit and self.pairs:
                self.spill()
            self.pairs.append(pair)
            self.held += len(pair[0]) + PAIR
```

**Every pair is charged: no test for an existing key, and no fold.** Otherwise it is
`CombineBuffer.extend`:
- the test comes before the append;
- `>` is strict;
- an empty buffer takes even a pair larger than the limit.

**`spill` empties `self.pairs` in place,** and the loop reads `self.pairs` afresh on every pair. A
spill in the middle of a batch is therefore safe here too.

```python
    def spill(self):
        parts = [[] for _ in range(self.partitions)]
        for pair in self.pairs:
            parts[zlib.crc32(pair[0]) % self.partitions].append(pair)
        self.pairs.clear()
```

**Pairs are dealt into partitions in the order they came.** Each partition's list is therefore in
arrival order before it is sorted.

**`self.pairs.clear()` comes before the sorts.**
- The pairs themselves survive, since the partition lists hold them.
- The 8-byte slots of the big list are freed before `sort` asks for memory of its own.
- That is why the spill adds only about 8 bytes a pair to the peak.

```python
        for partition, pairs in enumerate(parts):
            if pairs:
                pairs.sort(key=operator.itemgetter(0))  # stable: equal keys keep the order they came in
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, pairs, bound)))
        self.held = 0
```

**Python's sort, Timsort, is stable:** elements with equal keys keep their relative order.

**Sorting by key only lets that order survive.**
- Without `key=`, tuples would compare by value on ties. `(b"000001", 3)` would move before
  `(b"000001", 5)`.
- That order is deterministic too, but it is not DESIGN.md's "(map partition, run) order".
- A sort by value would also fail if one key's values could not be compared, such as `None` and an
  int.

**`key=` computes `pair[0]` once per pair** and sorts an internal array of those keys alongside the
pairs.

**`bound` sizes the blocks,** as for partials. A pair's value is an int or a float, so the same bound
holds.

## The tests

**`block_sizes(path)` walks a run's own layout:** a length header, then a compressed block, until
`END`. It yields each block's marshalled length, so two tests now share the loop the `bound` test
had.

**`test_without_a_combiner_every_pair_spills_sorted_by_key_in_the_order_it_came`:**
- **10,000 pairs `(b"%06d" % (i * 7 % 300), -i)`:** a key's values fall as the pairs come, so arrival
  order and value order disagree.
- **The budget holds exactly 1,000 pairs of 6-byte keys.** `held` is checked after every batch of 100.
- **Each of the 40 runs must equal its spill's slice of the input,** restricted to its partition and
  sorted by key with Python's stable `sorted`.
  - This is the precise specification: arrival order within a key.
  - A sort of whole tuples would reverse every key's values.
- **Then 20,000 pairs of 28 bytes in one partition must make blocks of at most 64 KiB.** This caught
  `write_run` called without `bound`. The 250-pair runs above fit in one block either way, so that
  seeded bug first survived.

**Seven seeded bugs were tried, and all are caught:**
- sorting whole pairs;
- not charging the key;
- keeping pairs after a spill;
- not resetting `held`;
- spilling after passing the limit;
- `hash()` for crc32;
- runs cut by `len`.

## How to verify it yourself

```sh
python3 -m unittest tests.test_combine -v
taskset -c 3 python3 work/pair_probe.py      # the measurement behind PAIR
```

## How it fits the project

**The next commit gives `aggregate` a `combine` switch,** so the same job can run with either buffer.
Then milestone 3's measurement can run on the 2 GiB log.

**A rough expectation for a quarter of that log** (11.1 million COUNT pairs per map task):
- **without a combiner:** 11.1 million × about 140 bytes ≈ 1.6 GB of pairs to spill in turns;
- **with one:** 300 entries of about 185 bytes, 55 KB.

## Questions to reason through

1. In the trace, which pairs would a `CombineBuffer` with the same budget have written, and in how
   many runs?
2. Why must `self.pairs.clear()` come before the sorts rather than after? What would the spill's peak
   be if it came after?
3. `PAIR` was measured with values up to 1,999, and COUNT's `1` costs 28 bytes less. Would charging
   COUNT's pairs 28 bytes less be safe? What would it gain?
