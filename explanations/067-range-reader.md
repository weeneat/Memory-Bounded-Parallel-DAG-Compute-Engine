# Explanation 067: reading a key range of a range shuffle's runs

**Commit explained:** `2930266` "Read a key range of a range shuffle's runs" (commit 184).
- **`dagrun/shuffle.py`** adds `range_of(paths, low, high)`, and removes a third blank line before
  `merge_runs`.
- **`tests/test_shuffle.py`** adds a test in which ranges between bounds picked from the samples
  concatenate into a stable sort.

## Why it exists

**A `sort_by` stage is the reduce side of a range shuffle.**
- **The map side, explanation 065:** each map task writes its `(sort key, record)` pairs as sorted runs in
  one partition, and keeps every stride-th key as a sample.
- **The driver, still to come:** it sorts all the samples and picks P − 1 bounds at equal fractions.
- **Sort task p:** it gets the keys from bound p − 1 up to, but not including, bound p. The first task's
  range is open below, and the last task's open above.

**Each task gives its range sorted.** Written one after another, the tasks' outputs are the whole input
sorted.

**`range_of` is what a sort task reads.**

## A concrete input, traced

**Two map tasks spill into one partition with a stride of 2** (`work/range-trace-2930266.txt`).
- For the trace only, the module's `read_run` is wrapped so that it prints each pair the merge pulls
  from a run.
- `merge_pairs` looks `read_run` up in the module when it is called, so it gets the wrapper.

```
task 0: run [(1, 'a0'), (3, 'c0'), (3, 'c1'), (5, 'e0'), (6, 'f0')], sample [1, 3, 6]
task 1: run [(1, 'a1'), (2, 'b1'), (3, 'c2'), (4, 'd1')], sample [1, 3]
sorted sample [1, 1, 3, 3, 6]: the bound for 2 ranges is sample[5 * 1 // 2] = 3
range_of(paths, None, 3):
      run 0 gives (1, 'a0')
      run 1 gives (1, 'a1')
   yields 'a0'
      run 0 gives (3, 'c0')
   yields 'a1'
      run 1 gives (2, 'b1')
   yields 'b1'
      run 1 gives (3, 'c2')
   = ['a0', 'a1', 'b1']
range_of(paths, 3, None):
      run 0 gives (1, 'a0')
      run 1 gives (1, 'a1')
      run 0 gives (3, 'c0')
      run 1 gives (2, 'b1')
      run 1 gives (3, 'c2')
   yields 'c0'
      run 0 gives (3, 'c1')
   yields 'c1'
      run 0 gives (5, 'e0')
   yields 'c2'
      run 1 gives (4, 'd1')
   yields 'd1'
   yields 'e0'
      run 0 gives (6, 'f0')
   yields 'f0'
   = ['c0', 'c1', 'c2', 'd1', 'e0', 'f0']
range_of(paths, 2, 4):
      run 0 gives (1, 'a0')
      run 1 gives (1, 'a1')
      run 0 gives (3, 'c0')
      run 1 gives (2, 'b1')
   yields 'b1'
      run 1 gives (3, 'c2')
   yields 'c0'
      run 0 gives (3, 'c1')
   yields 'c1'
      run 0 gives (5, 'e0')
   yields 'c2'
      run 1 gives (4, 'd1')
   = ['b1', 'c0', 'c1', 'c2']
```

**What to see:**
1. **The two ranges together are the whole input, sorted, each pair once.** The bound 3 goes to the
   upper range: `[None, 3)` and `[3, None)`.
2. **The three pairs with key 3 stay together and keep their order:** `c0` and `c1` from task 0, then
   `c2` from task 1. That is `heapq.merge`'s tie rule (explanation 066).
3. **`heapq.merge` reads one pair ahead in each run.**
   - It starts by pulling the first pair of every run.
   - After it gives a pair, it pulls that run's next one.
   - So the lower range read `c0` and `c2` without giving them.
4. **The upper range reads the lower range's pairs too:** `a0`, `a1` and `b1` are read, merged and
   dropped. Each range reads every run from its start.
5. **`range_of(paths, 2, 4)` has both ends.** It drops what lies below 2, gives up to 4, and stops at
   `d1`.

## The code, line by line

```python
def range_of(paths, low, high):
    """The values of the sorted runs at paths whose keys k have low <= k < high, in key order, as an
    iterator; None leaves that end open. A run is read only up to its first block past high."""
    pairs = merge_pairs(paths)
```

**`merge_pairs`, from explanation 066, merges the runs by key, with ties in the order of `paths`.**
- **It returns at once without reading anything.** Every piece here is lazy.
- **The files open at the first `next()`,** when `heapq.merge` pulls each run's first pair.

```python
    if low is not None:
        pairs = itertools.dropwhile(lambda pair: pair[0] < low, pairs)
```

**`itertools.dropwhile(predicate, iterable)` discards items while `predicate` is true.**
- From the first item for which it is false, it gives that item and every later one, without testing
  again.
- On a sorted stream, that is "every pair whose key is at least `low`".

**The `lambda` reads `low` from `range_of`'s scope: a closure.** `low` never changes during the call, so
when it is read does not matter.

**`is not None`, not `if low:`.** A bound of `0` or `""` is false but is a real bound.
- The test's keys run from −5 to 4, and it splits at 0.
- The seeded bugs `if low:` and `if high:` read 0 as an open end and were caught.

```python
    if high is not None:
        pairs = itertools.takewhile(lambda pair: pair[0] < high, pairs)
```

**`itertools.takewhile` gives items while the predicate is true, and stops at the first false one.**
- **That item is taken from the stream and lost.** Here it is the first pair of the next range, which
  this task does not want.
- **Once `takewhile` stops, nothing more is pulled,** so each run is read no further than one pair past
  `high`.

**A run is read in blocks of up to 64 KiB.** So "read" means up to the end of the block that holds the
first key past `high`, as the docstring says.

```python
    return map(VALUE, pairs)
```

**The caller gets the records without their keys.** The sort key existed only to order the shuffle, and
the stage's records are the values.

### Why `[low, high)`

**Half-open ranges tile the keys exactly.** Neighbouring ranges share a bound, and each key falls in
exactly one of them, with no overlap and no gap.

**Equal keys never split, so a stable sort stays stable across tasks.**
- A sort task's own output keeps its ties in the order they came.
- Every tie lies in one task.

**A bound that repeats gives an empty range.**
- With the trace's sample `[1, 1, 3, 3, 6]` and 3 ranges, the bounds are `sample[1]` and `sample[3]`: 1
  and 3.
- So `[None, 1)` holds nothing.
- An empty range is still correct: its task gives nothing.

### When the reading stops

**A caller may stop early and drop the iterator.** CPython then frees, by reference counting:
- the `map`;
- the `takewhile` and `dropwhile`;
- `heapq.merge`'s generator;
- each `read_run` generator.

**Freeing an unfinished generator closes it:** Python raises `GeneratorExit` at its `yield`. So
`read_run`'s `with` block closes the file at once.

### The blank line

**Lines 52–54 held three blank lines before `merge_runs`.** PEP 8, Python's style guide, puts two
between top-level definitions. This commit removes the third.

## What it costs

**Record 050 timed 4 ranges of 348,218 pairs:**
- 323.08–325.67 ms in 4 runs;
- 515.98–518.79 ms in 40 runs;
- 2.44–2.55× a stable block-wise practical.

**Every range merges every run from its start.**
- The 4 ranges together merge 2.50 times the pairs.
- The last range alone reads everything, so a sort stage takes at least one whole merge, however many
  workers share it.

**The decision: before milestone 6, give each run an index of its blocks after its end marker.**
- A range can then seek to its first block.
- `range_of` keeps its arguments.

## The test

```python
records = [(f"/api/items/{i * 7 % 50}", i) for i in range(600)]
expected = sorted(records, key=lambda r: r[1] % 10)
(paths,), tasks = self.shuffle([(r[1] % 10 - 5, r) for r in records], 1, stride=16)  # keys -5 to 4
```

**The setup:**
- Three map tasks write runs of `(key, record)` pairs into one partition.
- **The keys are `i % 10 − 5`,** so each key has 60 ties, and 0 is one of them.
- **`expected` is Python's stable sort of the records by the same key.** Shifting every key by −5 keeps
  the order.

```python
sample = sorted(key for b in tasks for key in b.sample)
bounds = [sample[len(sample) * p // 4] for p in range(1, 4)]
ranges = [list(range_of(paths, low, high)) for low, high in zip([None, *bounds], [*bounds, None])]
```

**This is what the driver will do:** three bounds at the sample's quarters, then four ranges.
`zip([None, *bounds], [*bounds, None])` pairs each range's lower bound with its upper one.

**The checks:**
- the four ranges, concatenated, equal `expected`;
- each is non-empty;
- the two ranges split at 0 also concatenate to `expected`.

**Seven seeded bugs, all caught:**
- `<=` for `<` at either end;
- either end tested by truth;
- pairs given instead of values;
- `low` applied only when it is `None`;
- the runs concatenated instead of merged.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.ReadRunsTest -v
CODE=work/code-2930266 python3 work/range_trace_2930266.py    # the trace above
python3 -c "import itertools as it; s = iter([1, 2, 3, 4]); print(list(it.takewhile(lambda x: x < 3, s)), list(s))"
```

**The last line prints `[1, 2] [4]`:** `takewhile` took the 3 and lost it.

## How it fits the project

**Both shuffles' reduce sides now exist:**
- `group_runs` and `join_groups` for a hash shuffle;
- `range_of` for a range shuffle.

**Next is the stage task.** It runs a fused stage (explanation 060) over one of these readers, or over
an input split. It writes its output by the stage's shuffle, or returns it.

## Questions to reason through

1. In the trace's sample `[1, 1, 3, 3, 6]`, which bounds would 4 ranges get, and which ranges would be
   empty? Would the output still be sorted and complete?
2. `takewhile` loses the first pair that fails. Why does that not lose a record here? Where in this
   project would losing it be a bug?
3. With 8 sort tasks running in parallel on 8 workers, which task finishes last and why? How would the
   index decided in record 050 change that?
