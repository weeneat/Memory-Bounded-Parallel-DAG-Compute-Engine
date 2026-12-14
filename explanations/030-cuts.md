# Explanation 030: cutting a list of records into blocks

**Commit explained:** `b3f5872` "Cut a list of records into blocks" (commit 76). It added `cuts` to
`dagrun/shm.py` and a `CutsTest` class to `tests/test_shm.py`.

## What it is for

[Perf record 016](../perf/016-marshal-blocks.md) left the writer as the slow side of a transfer.
- **`BlockWriter.write(record)` runs 30 bytecode instructions for every row,** about 90 ns a row of
  Python (an estimate by subtraction), before `marshal.dumps` does any packing.
- **The remedy is to pass the writer whole lists.** It then calls `marshal.dumps` once per block, on a
  slice of the list. To do that, it must know where each block ends: the most records whose
  marshalled size, 5 + Σ(5 + len), stays within `BLOCK`.

`cuts(records)` answers that question: it yields `(start, end, length)` for each block. The next commit
makes `write(records)` use it.

[Record 015](../perf/015-transfer.md) timed five ways to find those cuts:

| Way | ns a row |
| --- | --- |
| A Python loop over every row | 62.5 |
| Cumulative sums, then `bisect` | 42.4 |
| `itertools.accumulate` of the lengths | 53.1 |
| An `array('q')` of cumulative sums | 57.9 |
| **Guess and step** | **20.0** |

This commit is the last of these.

## A concrete input, traced

`work/cuts_trace_b3f5872.py` runs `cuts` on 13 records whose sizes take it down every path:
- seven of 20,000 bytes (`A`);
- three of 30,000 (`B`);
- one of 100,000 (`C`), too long for any block;
- two of 1,000 (`D`).

The list is a subclass that prints every record `cuts` looks up on its own. The trace's output
(`work/cuts-trace-b3f5872.txt`):

```
13 records; BLOCK = 65,536
    looks up records[1]: 20,000 bytes
    looks up records[1]: 20,000 bytes
    looks up records[2]: 20,000 bytes
    looks up records[2]: 20,000 bytes
    looks up records[3]: 20,000 bytes
yield (0, 3, 60,020): records 0-2, marshal makes 60,020 bytes
    looks up records[6]: 20,000 bytes
yield (3, 6, 60,020): records 3-5, marshal makes 60,020 bytes
    looks up records[9]: 30,000 bytes
    looks up records[8]: 30,000 bytes
yield (6, 8, 50,015): records 6-7, marshal makes 50,015 bytes
    looks up records[10]: 100,000 bytes
yield (8, 10, 60,015): records 8-9, marshal makes 60,015 bytes
    looks up records[12]: 1,000 bytes
    looks up records[11]: 1,000 bytes
yield (10, 11, 100,010): records 10-10, marshal makes 100,010 bytes
    looks up records[12]: 1,000 bytes
    looks up records[12]: 1,000 bytes
yield (11, 13, 2,015): records 11-12, marshal makes 2,015 bytes
```

### Block 1: growing from one record

- **The first guess is one record.** `start = 0`, `count = 1`, so `end = 1` and `length` = 5 × 2 +
  20,000 = 20,010: the list's prefix, one record's prefix and its bytes.
- **The grow loop steps forward while the next record fits.**
  - Record 1: 20,010 + 5 + 20,000 = 40,015 ≤ 65,536, so `end` becomes 2.
  - Record 2: 60,020 fits, so `end` becomes 3.
  - Record 3 would make 80,025, so the loop stops.
- **Each step looks the record up twice,** once in the test and once to add it, which is why
  `records[1]` and `records[2]` appear twice. The failed test looks up `records[3]` once.
- **The block is `(0, 3, 60,020)`.** Marshal makes exactly 60,020 bytes from records 0–2.

### Block 2: the guess stands

- **The guess is three records,** since block 1 held three: `end` = 3 + 3 = 6.
- **One `sum(map(len, records[3:6]))` sizes them in C:** 5 × 4 + 60,000 = 60,020.
- **One look at the next record:** `records[6]` would make 80,025. The guess stands.

One guess and one lookup cover all three records. On the log rows, where a block holds about 1,255
rows, this is the common case.

### Block 3: shrinking a guess that is too long

- **The guess is three records again:** records 6, 7 and 8, an `A` and two `B`s. That is 5 × 4 + 20,000
  + 60,000 = 80,020, more than a block.
- **The grow loop looks at `records[9]` and stops at once.**
- **The shrink loop drops record 8:** 80,020 − 30,005 = 50,015, which fits.
- **The block is `(6, 8, 50,015)`.** Record 8 does not fit after it, since 50,015 + 30,005 = 80,020.

### Blocks 4 and 5: a record too long for any block

- **Block 4** guesses two records, 8 and 9, at 60,015 bytes. `C` does not fit after them, so the
  block ends there.
- **Block 5** guesses `C` and the first `D`: 5 × 3 + 100,000 + 1,000 = 101,015.
  - The shrink loop drops the `D`: 100,010 bytes.
  - It stops at one record, though 100,010 is still more than `BLOCK`.
  - The block is `(10, 11, 100,010)`, and `C` gets a block of its own, as before this commit.

### Block 6: the end of the list

- **The guess is one record,** since block 5 held one: `D` at 1,010 bytes.
- **The grow loop adds record 12:** 2,015 bytes.
- **It stops because `end` reached the list's length,** not because a record failed to fit.
- **`start` becomes 13,** the outer loop ends, and the generator is exhausted.

## The code, line by line

```python
def cuts(records):
    """Yield (start, end, length) for consecutive slices of records, each the most that one block holds."""
```

**A function whose body contains `yield` is a generator function.**
- Calling `cuts(records)` runs none of its body. It returns a generator object, whose frame holds
  `start`, `count`, `end` and `length`.
- Each `next()`, which a `for` loop makes for you, runs the body to the next `yield` and suspends it
  there.
- The bytecode shows this: `RETURN_GENERATOR` first, then `YIELD_VALUE` at line 31
  (`work/dis-cuts-b3f5872.txt`).
- The caller gets one block at a time. `cuts` never builds a list of all the cuts, and the writer can
  write each block before the next is cut.

```python
    start, count = 0, 1
    while start < len(records):
```

- **`start` is the first record of the next block.**
- **`count` is how many records the last block held: the next guess.** It begins at 1, the smallest
  guess that is never empty.
- **The loop runs until every record is in a block.** An empty list yields nothing.

```python
        end = min(start + count, len(records))  # first guess: as many records as the last block held
```

- **The guess is a half-open range,** `records[start:end]`.
- **`min` caps it at the list's end:** the last block may hold fewer records than the one before.
  Without the cap, the seeded bug `guess_not_capped` counts records that do not exist.

```python
        length = PREFIX * (end - start + 1) + sum(map(len, records[start:end]))
```

This is the block's size by the formula of explanation 029: a 5-byte prefix for the list, plus 5 bytes
and the bytes of each record.
- **`records[start:end]` builds a new list of the guessed records' pointers.**
- **`map(len, ...)` calls `len` on each, lazily.**
- **`sum` adds them up.** All three run in C, with no bytecode per record. `len` of a row under 257
  bytes returns a cached small `int`, so nothing is allocated per row either.
- **The `+ 1` counts the list's own prefix.** The seeded bug `list_prefix_missing` drops it, and every
  size comes out 5 bytes short.

```python
        while end < len(records) and length + PREFIX + len(records[end]) <= BLOCK:
            length += PREFIX + len(records[end])
            end += 1
```

**Grow: while the next record fits, take it.**
- **`and` stops at the first false operand,** so `records[end]` is never evaluated once `end` reaches
  the list's length. That guard is what ends block 6.
- **`<=`, not `<`: a block may be exactly `BLOCK` bytes.** The test's first two records, 32,761 and
  32,760 bytes, make 5 + 32,766 + 32,765 = 65,536. The seeded bug `exact_fit_refused` writes `<` and
  splits them.

```python
        while length > BLOCK and end - start > 1:  # too many: drop records, keeping at least one
            end -= 1
            length -= PREFIX + len(records[end])
```

**Shrink: while the guess is too long, drop its last record.**
- **`end - start > 1` keeps at least one record,** so a record longer than `BLOCK` still gets a block,
  as block 5 did.
- **The seeded bug `shrink_to_nothing` writes `> 0`.** It drops even that record, yields an empty
  slice, and with `count` then 0 yields it forever. See the tests below.

At most one of the two loops does any work on a block. A guess that was too short only grows, and one
that was too long only shrinks. Either way, the grow test then fails or the list has ended, and the
slice is full.

```python
        yield start, end, length
        start, count = end, end - start
```

- **`yield` hands the caller a tuple and suspends the generator.**
- **The next block starts where this one ended,** with this block's count as its guess.
- **Python evaluates the whole right side before it assigns anything,** so `end - start` uses the old
  `start`. In the bytecode, line 32 is:

  ```
  LOAD_FAST_LOAD_FAST     51 (end, end)
  LOAD_FAST_BORROW         1 (start)
  BINARY_OP_SUBTRACT_INT  10 (-)
  STORE_FAST_STORE_FAST   33 (count, start)
  ```

  Both values are on the stack before the single `STORE_FAST_STORE_FAST` stores them.

## Why it is correct

- **Each slice is full.**
  - Lengths are never negative, so a slice's size only grows as `end` grows.
  - The grow loop stops only when the next record would not fit.
  - The shrink loop's last drop was a record that did not fit.
  - The test checks this for every slice.
- **Full slices make the fewest blocks.** Taking as many records as fit, in order, never needs more
  blocks than any other way of cutting the same sequence. A block that ended earlier only pushes
  records into later blocks.
- **The work is linear in the number of records.**
  - The guess's slice and sum cost the previous block's count, so at most every record once overall.
  - The steps cost the difference between this block's count and the last one's, plus one.

## Where guessing loses

Guessing pays when neighbouring blocks hold similar numbers of records, as log rows do.

`work/cuts_worst_b3f5872.py` builds the opposite: 100 repeats of 13,106 empty records then two of 30,000
bytes. The blocks then alternate between 2, 1,106, 12,002 and 13,106 records, and every guess is off
by thousands. Seven interleaved runs on CPU 3 (`work/cuts-worst-b3f5872.txt`):

```
1,310,800 records, 200 blocks: [2, 1106, 12002, 13106] records a block
cuts                    176.9 ms [176.0-180.0], 135.0 ns a record
a loop over every row    80.6 ms [80.0-81.4], 61.5 ns a record
```

- **Here `cuts` is 2.2× slower than a plain loop.** It looks up 3,263,625 single records, 2.5 for each
  record in the list. Each step forward runs 33 instructions, where the loop runs 18 per row.
- **On the log rows it is 3.0–3.1× faster** ([perf record 017](../perf/017-cuts.md)).

A map task's partitions hold rows of one kind, so the engine's inputs look like the log, not like
this. It is worth knowing, though.

## The tests

### Every slice, checked against marshal

```python
    def test_each_slice_is_the_most_one_block_holds_and_its_exact_size(self):
        records = [b"a" * 32_761, b"b" * 32_760]  # 5 + (5 + 32,761) + (5 + 32,760): a block exactly
        records += [b"s" * 10] * 9_000 + [b"m" * 3_000] * 60 + [b""] * 20_000  # guesses that grow and shrink
        records += [b"x" * (BLOCK + 1)] + [b"t" * 40] * 5_000  # one record too long for any block
```

**34,063 records whose sizes change abruptly, cut into 13 slices.** Printing each slice with its
guess shows every path:
- **Shrinking where the 3,000-byte records begin.** A guess of 4,368, from the full blocks of 10-byte
  records, shrinks to 284 records: 264 of 10 bytes and 20 of 3,000. The next guess, 284, shrinks to 21.
- **Growing where the empty records begin.** A guess of 21 grows to 1,706, then 1,706 grows to 13,106
  empty records: 5 + 5 × 13,106 = 65,535 bytes.
- **A guess past the list's end.** The next guess, 13,106 from index 23,855, would end at 36,961, past
  the list's 34,063 records. `min` caps it, and it shrinks back to the 5,207 records before the long
  one.
- **The long record alone.** Its guess of 5,207 shrinks to that one record. The next guess of 1 grows
  to 1,456 records of 40 bytes.

```python
        slices = list(itertools.islice(cuts(records), len(records) + 1))  # stops a cut that never ends
```

- **`itertools.islice(iterator, n)` stops after `n` items.**
- **A correct `cuts` yields at most one slice per record,** so `n + 1` never cuts its output short.
- **A `cuts` that never ends would make `list()` run until memory ran out.**
  - The seeded bug `shrink_to_nothing` did exactly that in a first run.
  - The writer's tests, which in the next commit call `cuts`, wrote empty blocks one page apart until
    `/dev/shm` held 3.1 GB.
  - With `islice`, this test instead fails at once on the coverage check.

```python
        covered = [i for start, end, _ in slices for i in range(start, end)]
        self.assertEqual(covered, list(range(len(records))))  # every record once, in order
        for start, end, length in slices:
            self.assertEqual(len(marshal.dumps(records[start:end], 2)), length)
            self.assertTrue(length <= BLOCK or end - start == 1)  # longer only to hold one longer record
            if end < len(records):
                self.assertGreater(length + PREFIX + len(records[end]), BLOCK)  # the next did not fit
        self.assertEqual(slices[0], (0, 2, BLOCK))
        self.assertIn((29_062, 29_063, BLOCK + 1 + 2 * PREFIX), slices)
        self.assertEqual(list(cuts([])), [])
```

- **The comprehension flattens the slices into record indices.** They must be 0, 1, 2, … in order,
  each once: no record lost, repeated or reordered.
- **Each `length` must equal what marshal actually writes,** which tests the formula rather than
  trusting it.
- **Each slice must be within a block or hold a single record,** and must be full: the next record
  must not fit.
- **The first slice must be the exact fit.**
- **The long record, at index 2 + 9,000 + 60 + 20,000 = 29,062, must be alone,** with 2 prefixes.
- **An empty list must make no slices.**

### Counting the steps

```python
    def test_each_guess_starts_from_the_last_blocks_count(self):
        class Counted(list):  # counts the records looked up one at a time, as stepping does
            steps = 0

            def __getitem__(self, i):
                Counted.steps += isinstance(i, int)
                return list.__getitem__(self, i)
```

- **A subclass of `list` can override `__getitem__`,** and `records[...]` then calls it for every
  subscript, slices included.
- **`isinstance(i, int)` is `True` for an index and `False` for a slice object.** `True` adds 1, since
  `bool` is a subclass of `int`. So only the single lookups of stepping are counted, not the guess's
  slice.
- **`steps` is a class attribute,** updated through `Counted.steps`. A fresh class is defined each
  time the test runs, so the count starts at zero.

```python
        slices = list(cuts(Counted([b"r" * 47] * 20_000)))  # 52 bytes each: 1,260 records a block
        self.assertEqual(len(slices), 16)
        self.assertLess(Counted.steps, 2_600)  # 2 a record as the first block grows, then 1 a block
```

- **Each record takes 52 bytes,** so a block holds (65,536 − 5) ÷ 52 = 1,260 of them: 65,525 bytes.
- **The first block grows from one record:** 1,259 steps of 2 lookups, plus the failed test, makes
  2,519.
- **Blocks 2–15 each guess 1,260 and look at one more record:** 14.
- **The last block, 1,100 records, ends at the list's end** and looks at none.

The total is 2,533; a run printed exactly that. The seeded bug `count_not_carried` grows every block
from one record, about 40,000 lookups, and fails here.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| No shrink loop | the slice test: a slice longer than a block |
| No grow loop | both tests |
| `count` not carried to the next guess | the step count |
| The list's prefix left out | the slice test: every size 5 bytes short |
| A block cut at `< BLOCK` | the slice test's exact fit |
| The guess not capped at the list's end | the slice test |
| Shrinking to an empty slice | the slice test, stopped by `islice` |
| Growing without the record's prefix | both tests |
| Shrinking without the record's prefix | the slice test |

Each seeded bug now runs its suite in a `systemd-run --user --scope` with `MemoryMax=2G` and no swap.
Each file is also limited to 128 MiB, so a seeded bug that never ends cannot fill the host's memory
again.

## The result

From [perf record 017](../perf/017-cuts.md), on the 2,176,388 log rows, on CPU 3:
- **`cuts` takes 43.6–45.0 ms,** 20.0–20.7 ns a row, 3.0–3.1× faster than a loop over every row.
- **It looks up 3.5 records a block,** one in 355 rows: stepping costs 0.8–2.3 ms.
- **The slice made for each block costs 15.6–17.3 ms.** Building it adds one to each row's reference
  count, which is the first touch of a row that is in no cache.
- **The floor, one `sum(map(len, rows))`, takes 25.9–27.1 ms.** `cuts` is 1.61–1.73× that, and
  3.8–3.9× an estimated 11.5 ms for a C pass that reads each row once from DRAM.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm.CutsTest -v
python3 work/cuts_trace_b3f5872.py
taskset -c 3 python3 work/cuts_probe_b3f5872.py
taskset -c 3 python3 work/cuts_worst_b3f5872.py
```

Try your own list in the trace script: a guess that is short by one record should print two lookups for
the added record and one more for the record that did not fit.

## How it fits the project

- **The writer can now cut without a per-row loop.** The next commit replaces `write(record)` with
  `write(records)`:

  ```python
  for start, end, length in cuts(records):
      put(marshal.dumps(records[start:end], VERSION), length)
  ```

  Record 016's prototype of it took 116 ms against today's 300.
- **The queue baseline in `bench/transfer.py` will cut its batches the same way,** so that milestone
  2's comparison sets two equally cut transfers side by side.

## A question to reason through

Suppose the last line of the loop were written as two statements:

```python
        start = end
        count = end - start
```

What would `count` be after the first block? What would the next guess be, and would `cuts` still
yield the right slices? Which of the two tests would notice, and why would the other not?
