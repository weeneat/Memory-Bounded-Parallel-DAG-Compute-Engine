# Explanation 045: charging the combiner's entries

**Commit explained:** `24a2ede` "Charge each combiner entry against a budget" (commit 118).
- **`dagrun/combine.py`, 14 lines added and 6 removed:** `CombineBuffer` takes a budget, charges each
  new key, and spills before 80% of it.
- **`tests/test_combine.py`:** two new tests.

## Why it exists

**Explanation 044's buffer held every key it met.** The test log has 300 paths, but a job grouping by
something finer could have millions of keys. In the measurement below, 1,000,000 keys of 19 bytes
held 138 MB, and 168 MB while spilling. One such buffer is already past a worker's 128 MiB cap, and the
worker would die with a `MemoryError`.

**DESIGN.md's rule:** "Charge each combiner entry its encoded size plus a measured per-entry overhead.
Fix the buffer budget in configuration … A fixed budget makes spill points, and therefore partial
sums, repeat exactly across runs and attempts."

**Why a fixed charge, rather than asking Linux how much memory the process uses?**
- **Reading `/proc/self/status` costs 15.8 µs** (record 026). A fold costs about 0.1 µs, so no fold can
  afford a reading.
- **Resident memory depends on the allocator's history.** Spills would then fall at different places
  in different attempts, and so would the partial sums. Float sums would then differ in their last
  bits between attempts.

## A concrete input, traced

**A budget that holds exactly two keys of 6 bytes:** `(6 + 170) × 2 × 5 ÷ 4 = 440`. The limit is
80% of it, 352 (`work/charge-trace-24a2ede.txt`).

```python
buffer = CombineBuffer("m0", 440, 4, operator.add)
for pair in [(b"000001", 1), (b"000002", 1), (b"000001", 1), (b"000003", 1)]:
    buffer.extend([pair])
buffer.spill()
```

| Pair | Test | What happens | `held` after |
| --- | --- | --- | --- |
| `(b"000001", 1)` | new: 0 + 176 ≤ 352 | stored | 176 |
| `(b"000002", 1)` | new: 176 + 176 = 352, not over 352 | stored, filling the limit exactly | 352 |
| `(b"000001", 1)` | held already | folded to 2, no charge | 352 |
| `(b"000003", 1)` | new: 352 + 176 > 352 | **spill first**, then store | 176 |

**The spill writes the two held keys** into the partitions crc32 picks: `000001` into 0 and `000002`
into 2. The final `spill()` writes `000003`, also partition 0, as a run of its own:

```
[(0, 'm0-0', [(b'000001', 2)]), (2, 'm0-1', [(b'000002', 1)]), (0, 'm0-2', [(b'000003', 1)])]
```

## The code, line by line

```python
# What a held entry costs beyond its key's length, measured at 148-168 bytes for 0.1-2 million keys: its
# dict slot, the key's object header, a float or an int below 2**60, and 28-36 bytes while it spills
ENTRY = 170
```

**How 148–168 was measured** (`work/entry_probe.py`, `work/entry-probe-keys-first.txt`):
- **Each size ran in a fresh Python process,** so no earlier allocation was left resident.
- **Keys and values were created as they arrived,** as `split` and `int` create them in a map task.
  Pre-built pairs would have been counted before the measurement began.
- **`VmRSS` was read before and after `extend`.**
- **Then `5` was written to `/proc/self/clear_refs`, which resets `VmHWM`,** the process's peak RSS,
  to its current RSS. After `spill`, `VmHWM` is the spill's own peak.

| Keys | Held, beyond a 16-byte key | Spill's peak | Held, beyond a 19-byte key | Spill's peak |
| --- | --- | --- | --- | --- |
| 100,000 | 135.6 | 165.1 | 130.9 | 166.5 |
| 350,000 | 140.6 | 168.4 | 137.6 | 167.9 |
| 500,000 | 122.5 | 150.2 | 119.5 | 149.7 |
| 1,000,000 | 122.4 | 151.1 | 119.4 | 148.9 |
| 1,400,000 | 140.4 | 168.3 | 137.4 | 165.9 |
| 2,000,000 | 122.4 | 150.7 | 119.4 | 148.1 |

**What an entry holds, from `sys.getsizeof`:**

| Part | 16-byte key | 19-byte key |
| --- | --- | --- |
| The key object, `getsizeof` | 49 bytes, rounded by Python's allocator to 64 | 52, rounded to 64 |
| The key object, beyond its length | 48 | 45 |
| An int partial: 28 bytes below 2³⁰ and 32 up to 2⁶⁰, a float 24 | 32 after rounding | 32 |
| The dict | the rest, 42–61 | 42–61 |

**The dict's share steps, which is why the rows differ.** Its hash index grows by doubling, and right
after a doubling there are more slots per entry. A likely second cause, not measured: glibc may keep
an old table's memory resident after the dict frees it.

**So `ENTRY` takes the largest value measured, 168.4, rounded up to 170,** not the mean. A charge
below the truth would let a worker pass its budget.

```python
    def __init__(self, prefix, budget, partitions, fold):
        self.prefix, self.limit, self.partitions, self.fold = prefix, budget * 4 // 5, partitions, fold
        self.entries, self.held, self.runs = {}, 0, []  # runs: (partition, path, size), in spill order
```

**`limit` is 80% of the budget,** as in `SpillBuffer` (explanation 037). The last 20% covers what the
charge leaves out:
- the batch of pairs being folded;
- `write_run`'s 64 KiB blocks and zlib's buffers.

**`held` is the charge so far, in bytes.**

```python
            if key in entries:  # a fold replaces a partial, so it charges nothing
                entries[key] = fold(entries[key], value)
                continue
```

**A fold frees the old partial as it stores the new one.**
- An int stays 32 bytes up to 2⁶⁰.
- `min` and `max` return one of the values they were given.

So memory does not grow with folds, and charging them would make the buffer spill for no reason.

```python
            if self.held + len(key) + ENTRY > self.limit and entries:
                self.spill()  # it clears entries in place, so the local name still holds the buffer
            entries[key] = value
            self.held += len(key) + ENTRY
```

**The test comes before the store.** So `held` never passes the limit, unless one key alone is larger
than the whole limit.

**`>` is strict:** an entry that brings `held` exactly to the limit is stored. The seeded bug `>=`
spilled one key early, and the spill test caught it.

**`and entries` skips a spill that would write nothing.** With an empty buffer, a key larger than the
limit is held alone.

**`spill` runs in the middle of the loop.** `entries` is a local name for `self.entries`, and `spill`
empties that same dict with `clear()`.
- **The seeded bug `self.entries = {}` instead of `clear()`** left `extend` adding keys to the old dict.
- `spill` never saw them again, and the test caught it.

**`len(key) + ENTRY` is the encoded size plus the measured overhead,** as DESIGN.md puts it. The
pair's marshalled size, key + 15, sits inside the 170.

```python
        entries.clear()
        self.held = 0
```

**After a spill nothing is held, so the charge starts again.** Without this line, every new key after
the first spill would spill at once. The seeded bug `held_not_reset` did exactly that.

## The tests

**The two existing tests now pass a budget:**
- `1 << 20` for seven pairs;
- 64 MiB for 20,000 pairs, which charge 20,000 × 177 = 3.5 MB, so they never spill.

**`test_new_keys_spill_before_they_pass_80_percent_of_the_budget_and_folds_charge_nothing`:**
- **The budget holds exactly 1,000 keys of 6 bytes:** `(6 + ENTRY) × 1,000 × 5 ÷ 4`.
- **10,000 keys arrive in batches of 100, each batch sent twice in one `extend`.** The second copy
  folds.
- **After each batch, `held` must be `(6 + ENTRY) × (i % 1,000 + 100)`:**
  - it grows by 100 keys a batch;
  - the duplicates add nothing;
  - it starts again after every tenth batch.
- **The runs must come in partitions `[0, 1, 2, 3] × 10`:** ten spills, each touching all four
  partitions.
- **Every key must come back once with 2.** Spills fall between batches, so no key's two pairs are
  split by one.

**`test_the_charge_bounds_the_memory_the_buffer_holds_and_spills`:**
- 100,000 new 16-byte keys go into an 8 MiB budget under `tracemalloc`.
- The traced peak must stay under 8 MiB. It was 5.68 MB, 68%, over 3 spills and 12 runs.

**Why 68% and not 80%:** `tracemalloc` counts the bytes Python asked for.
- It leaves out the allocator's rounding: a 49-byte key is 49 bytes to it, not 64.
- It leaves out glibc's retained memory.

So this test catches a charge far too low. With `ENTRY = 100`, each spill would hold 1.6 times as many
keys, about 9.1 MB at the same traced rate (an estimate), and that seeded bug was caught. A precise check against RSS is record 030's job.

**Nine seeded bugs were tried, and all are caught:**
- never spilling;
- charging folds;
- the whole budget as the limit;
- spilling after passing the limit, or at it;
- `held` not reset;
- the key's length not charged;
- `ENTRY = 100`;
- rebinding instead of clearing.

## How to verify it yourself

```sh
python3 -m unittest tests.test_combine -v
taskset -c 3 python3 work/entry_probe.py    # the measurement behind ENTRY, a minute or two
```

## How it fits the project

**Each buffer uses one constant from the same kind of measurement:**
- **`SpillBuffer`** (explanation 037) charges 56 bytes beyond each row.
- **`CombineBuffer`** charges 170 beyond each key.

An entry costs three times as much, because it holds a dict slot and a partial as well as the key.
The combiner pays that once per distinct key; the sort pays its 56 per row.

**The budget itself is checked against the worker's cap** before a job starts (explanation 041).

**Next:** the reduce side merges these runs by key and folds equal keys. Then the aggregate job runs
with and without the combiner.

## Questions to reason through

1. A fold that collected values into a list (`lambda a, b: a + [b]`) is associative, yet it would
   break this charge. Why, and what would the buffer have to charge instead?
2. In the trace, a fifth pair `(b"000004", 1)` arrives. What is `held` after it, and what has been
   written?
3. Why must the charge be a fixed number per entry, rather than the real size measured as the job runs,
   for two attempts at the same map task to write the same runs?
