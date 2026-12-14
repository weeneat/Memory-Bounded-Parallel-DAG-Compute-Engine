# Explanation 046: folding the runs on the reduce side

**Commit explained:** `f293509` "Fold the combiner's runs on the reduce side" (commit 120).
- **`dagrun/combine.py`:** `fold_runs` and four imports.
- **`tests/test_combine.py`:** one new test.

## Why it exists

**Each map task's combiner spills `(key, partial)` runs** (explanations 044 and 045). For each
partition, the reduce receives the runs of every map task, listed in (map task, spill) order.
- **A key can appear in many of them:** once per spill of every map task that saw it.
- **The reduce must fold those partials into one value per key,** with the same fold.

**DESIGN.md adds a rule:** "Merge equal keys in (map partition, run) order, so recomputed and backup
attempts produce identical bytes, even for float sums."
- Float addition rounds at every step, so the order of the additions changes the last bits.
- An attempt that folded in a different order would write a different file.

**Merging sorted runs holds one block per run, whatever the number of keys.** That keeps the reduce
within a worker's memory, as `merge_runs` did for the sort (explanation 038).

## A concrete input, traced

Three runs, as the test writes them (`work/fold-trace-f293509.txt`):

| Run | Pairs |
| --- | --- |
| `m0-0` | `(b"a", 0.1), (b"c", 1.0)` |
| `m0-1` | `(b"a", 0.2), (b"b", 5.0)` |
| `m0-2` | `(b"a", 0.3)` |

**1. `heapq.merge(*map(read_run, paths), key=first)` interleaves them by key:**

```
[(b'a', 0.1), (b'a', 0.2), (b'a', 0.3), (b'b', 5.0), (b'c', 1.0)]
```

**All three `a` pairs compare equal by key, yet they come out in run order.** Python 3.14's own
`heapq.merge` source shows why:

```python
    for order, it in enumerate(map(iter, iterables)):
        try:
            next = it.__next__
            value = next()
            h_append([key(value), order * direction, value, next])
```

- **Each run gets a heap entry `[key, order, value, next]`,** where `order` is its position among the
  runs.
- **Lists compare item by item, so equal keys fall back to `order`:** the earlier run's entry is
  smaller.
- **When a run advances, its entry keeps its `order`,** so the tie-break holds for the whole merge.
- **`order` differs between runs, so a comparison never reaches `value` or `next`.** A function
  cannot be compared with `<`.

**2. `itertools.groupby(merged, first)` cuts the stream where the key changes:**
- `a`: three pairs
- `b`: one
- `c`: one

`groupby` only groups neighbours, which is why the merge must come first.

**3. `functools.reduce(fold, values)` folds each group from the left:**

```
a: (0.1 + 0.2) + 0.3 = 0.30000000000000004 + 0.3 = 0.6000000000000001   (0x1.3333333333334p-1)
b: 5.0
c: 1.0
```

**`fold_runs` yields `(b"a", 0.6000000000000001), (b"b", 5.0), (b"c", 1.0)`.**

**Given the runs in reverse order, the result changes:** `(0.3 + 0.2) + 0.1 = 0.5 + 0.1 = 0.6`, which
is `0x1.3333333333333p-1`.
- The two differ by one unit in the last place.
- This is why the order is fixed: the job lists runs by map task, then by spill, in every attempt.

## The code, line by line

```python
def fold_runs(paths, fold):
    """Yield (key, partial) for each key of the sorted runs at paths, in key order. A key's partials fold
    in the order of paths, so the same runs give the same result, even for a float sum."""
    first = operator.itemgetter(0)
```

**`operator.itemgetter(0)` is a C callable returning `pair[0]`.** It is faster than
`lambda pair: pair[0]`, which runs a Python frame per call. It serves both the merge and the grouping.

```python
    merged = heapq.merge(*map(read_run, paths), key=first)  # equal keys come from earlier runs first
```

**`map(read_run, paths)` makes one generator per run.** Each holds one decompressed block at a time
(explanation 035).

**`*` unpacks them as separate arguments,** and `heapq.merge` returns a lazy generator. Nothing is
read until the first value is asked for.

**Why `key=first` and not a merge of whole pairs?**
- **Without a key, two `a` pairs compare by value next:** `(b"a", 0.1) < (b"a", 0.3)`. That orders
  equal keys by value, not by run.
- **Some fold order would still be fixed,** but not DESIGN.md's (map task, run) order.
- **The seeded bug that dropped `key=` was caught** by the reversed-order assertion. Its sum came out
  as `0.6000000000000001` both ways.
- **A key comparison is also cheaper:** one bytes comparison instead of a tuple's.

```python
    for key, group in itertools.groupby(merged, first):
        yield key, functools.reduce(fold, map(operator.itemgetter(1), group))
```

**`groupby` yields `(key, group)`,** where `group` is an iterator over that key's consecutive pairs.
- A group is valid only until `groupby` moves on, so it must be used at once.
- `reduce` uses it fully, before the generator yields.

**`map(operator.itemgetter(1), group)` takes the partials lazily.**
- **`functools.reduce(fold, iterable)` with no start value begins with the first partial,** then
  applies `fold(sum_so_far, next)`. That matches the map side, which stores a key's first value as
  it is.
- **Memory stays constant however many partials a key has.** Without a combiner, each of 300 keys
  arrives with about 150,000 pairs.

**`fold_runs` is a generator, so it yields one key at a time.**
- The reduce task can write each `(key, value)` as it comes, holding at most one block per run.
- With no runs, `heapq.merge()` is empty and so is the result.

## The test

```python
paths = [f"{self.prefix}-{i}" for i in range(3)]
runs = [[(b"a", 0.1), (b"c", 1.0)], [(b"a", 0.2), (b"b", 5.0)], [(b"a", 0.3)]]
```

**It writes the three runs of the trace with `write_run` and `bound`, then checks:**
- **in path order:** `[(b"a", 0.1 + 0.2 + 0.3), (b"b", 5.0), (b"c", 1.0)]`;
- **that `0.1 + 0.2 + 0.3 != 0.3 + 0.2 + 0.1`,** so the next check means something;
- **in reverse path order:** the first pair is `(b"a", 0.3 + 0.2 + 0.1)`. The runs' order decides the
  bits.
- **with `max`:** `[(b"a", 0.3), (b"b", 5.0), (b"c", 1.0)]`, so `fold` is really used;
- **with no runs:** an empty result.

**Five seeded bugs were tried:**
- **Caught:** merging whole pairs; grouping whole pairs; keeping only the last partial; merging the
  runs in sorted path order.
- **Survived:** `reduce(lambda a, b: fold(b, a), ...)`. It is equivalent. It keeps the left-to-right
  order but swaps each step's operands, and `+`, `min` and `max` are commutative. IEEE 754 addition
  is commutative even though it is not associative.

## How to verify it yourself

```sh
python3 -m unittest tests.test_combine -v
python3 -c "print((0.1 + 0.2) + 0.3, (0.3 + 0.2) + 0.1, ((0.1 + 0.2) + 0.3).hex(), ((0.3 + 0.2) + 0.1).hex())"
```

## How it fits the project

**`fold_runs` is `merge_runs`** (explanation 038) **plus a key and a fold.**
- The sort's reduce writes every record of the merge.
- The aggregate's reduce writes one record per key.

**The job lists each partition's runs by map task, then by spill,** as `external_sort` already does.
A recomputed attempt in milestone 5 therefore folds the same partials in the same order.

**Next:** a job that runs map tasks feeding `CombineBuffer` and reduce tasks writing `fold_runs`'
output, on the same pool as the sort.

## Questions to reason through

1. Two runs hold `(b"k", 1)` and `(b"k", 2)` as their only pairs, and the fold is `operator.add`. What
   does `fold_runs` yield? Could any order of those two runs give a different answer? Why do floats
   differ where ints cannot?
2. Why must `reduce` consume each group before `fold_runs` yields? What would go wrong if
   `fold_runs` yielded `(key, group)` and let the caller fold later?
3. Without a combiner, one key arrives with 150,000 pairs spread over 40 runs. How many pairs does
   `fold_runs` hold in memory at once, and what bounds it?
