# Explanation 064: charging a shuffle buffer's pairs in batches

**Commit explained:** `486940a` "Charge a shuffle buffer's pairs in batches" (commit 175).
- **`dagrun/shuffle.py`** changes `ShuffleBuffer.extend` and adds `VALUE` and `BATCH`.
- **`tests/test_shuffle.py`** feeds the exact-spill test 100 pairs a call, and adds a test of one large
  call.

## Why it exists

**Record 046 found `extend` taking 250 ns a pair,** a third of the buffer's 73 ms on the reference job's
map output. For every pair it ran about forty bytecode instructions (`dis` counts 38 on the path
that does not spill):
- two calls of `getsizeof`;
- three attribute reads to test the limit;
- an append and an addition.

**`SpillBuffer` (explanation 037) avoids this by charging a whole list of records at once with
`sum(map(len, records))`.** C then loops over the list, not bytecode.

**This commit does the same for the shuffle buffer.**

## A concrete input, traced

**One call with an iterator of 2,500 pairs, under a limit that holds 1,000**
(`work/batch-trace-486940a.txt`):

```
each pair costs 53 + 28 + 96 = 177; limit 177,000, 1,000 pairs; BATCH 1024
batch of 1,024: charge 181,248; held 0 + 181,248 = 181,248, > limit, but nothing is held to spill
batch of 1,024: charge 181,248; held 181,248 + 181,248 = 362,496, > limit, and pairs are held: spill first
   spill 1,024 pairs, charged 181,248
batch of 452: charge 80,004; held 181,248 + 80,004 = 261,252, > limit, and pairs are held: spill first
   spill 1,024 pairs, charged 181,248
   spill 452 pairs, charged 80,004
runs: [1024, 1024, 452] pairs
islice on an iterator, twice: [0, 1, 2, 3] [4, 5, 6, 7]
islice on a list, twice:      [0, 1, 2, 3] [0, 1, 2, 3]
```

**Step by step:**
1. **The first batch alone passes the limit:** 181,248 of 177,000. With nothing held, the buffer takes it
   anyway, as before a single oversized pair was taken.
2. **The second batch would double that,** so the buffer spills the first batch, then holds the second.
3. **The last 452 pairs force a second spill;** the final `spill()` writes them.

**So the buffer can hold up to one batch more than its limit,** 4,248 bytes over here. With the
reference job's pairs and the default 64 MiB budget, a batch is about 180 KB of a 53.7 MB limit.

## The code, line by line

```python
KEY, VALUE = operator.itemgetter(0), operator.itemgetter(1)
BATCH = 1024  # pairs charged at once, in C: the most by which a buffer can pass its limit
```

**`VALUE` gets `pair[1]`, as `KEY` gets `pair[0]`.** Both are C callables.

**`BATCH` sets two things:**
- **How much work moves from bytecode to C.** A batch of 1,024 runs one round of bytecode per 1,024
  pairs.
- **How far past the limit a buffer can go.**

```python
    def extend(self, pairs):
        """Hold pairs, charged in batches of BATCH, first spilling if a batch would take the charge past the
        limit. A key or value is charged its own size, not that of the objects it holds."""
        pairs = iter(pairs)  # islice below must resume where the last batch stopped, not restart
```

**`iter(pairs)` makes sure `pairs` is an iterator.**
- **An iterator remembers how far it has been read.** A list does not: each `islice` over a list starts
  again from item 0. The trace's last two lines show it.
- **Without this line a list argument would loop forever,** taking its first 1,024 items again and again.
  A seeded bug that removed it hung the test suite.
- **`iter` of an iterator returns the iterator itself,** so a stage's lazy output passes through
  unchanged.

```python
        while batch := list(itertools.islice(pairs, BATCH)):
```

**`itertools.islice(pairs, BATCH)` takes the next 1,024 items, or fewer at the end.** `list(...)` holds
them.

**`:=` is an assignment expression (Python 3.8+).** It binds `batch` and gives its value to the `while`.
An empty list is false, so the loop ends when the iterator is exhausted.

**`write_lines` (explanation 038) cuts its records into batches the same way.**

```python
            cost = sum(map(getsizeof, map(KEY, batch))) + sum(map(getsizeof, map(VALUE, batch)))
            cost += HELD * len(batch)
```

**`map(KEY, batch)` is an iterator that calls `KEY` on each pair.** `map(getsizeof, ...)` calls
`getsizeof` on each key, and `sum` adds the results. All three are C, so the loop over 1,024 pairs runs
without one bytecode instruction per pair.

**The charge is exactly what the old loop charged, pair for pair.** `HELD × len(batch)` adds the 96 bytes
for each pair at once.

```python
            if self.held + cost > self.limit and self.pairs:
                self.spill()
            self.pairs += batch
            self.held += cost
```

**The test and the spill are the old ones, once per batch.**

**`self.pairs += batch` is `list.extend`:** C copies 1,024 pointers into the held list, growing it in
place.

## What it saved, and what it did not

**Record 047 ran record 046's probe on both versions in turn:**
- `extend` fell from 247–255 ns a pair to 167–168;
- the buffer fell from 74.01–74.81 ms to 65.75–66.99 ms.

**The rest is `getsizeof` itself: 152.8 ns for a pair's two calls.**
- `sys.getsizeof` looks up the object's `__sizeof__` method by name and calls it, then adds the
  collector's header if the type has one.
- That is about 70 ns, where `len` takes 12.

**A charge sampled from every 128th pair would cost 2.7 ns a pair. Record 047 rejected it:**
- the charge is what keeps a worker under its memory cap;
- eight samples a batch could miss the one large value the cap is for.

## The tests

**`test_pairs_spill_by_hash_partition_sorted_by_key_in_the_order_they_came` now calls `extend` with 100
pairs at a time.**
- **Each call is one batch,** so the buffer still spills at exactly every 1,000 pairs, and the test's
  expectations stand.
- **One call with all 10,000 would spill at batch boundaries instead.**

**`test_one_call_charges_its_pairs_in_batches_and_spills_between_them` is the trace above:**
- **2,500 pairs, from an iterator,** with one partition.
- **The runs must be the pairs in slices of 1,024,** each sorted by key: 1,024, 1,024 and 452.
- **Ten keys over 2,500 pairs repeat,** so the stable sort's order within a key is checked again.

**Six seeded bugs, all caught:**
- no `iter`, a hang;
- `HELD` not charged;
- values not charged;
- the batch held before the limit test;
- batches of 1,000;
- `self.pairs = batch`.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.ShuffleBufferTest -v
CODE=work/code-486940a python3 work/batch_trace_486940a.py     # the trace above
python3 -m timeit -s "import sys; k = '/api/orders'" "sys.getsizeof(k)"   # about 70 ns
python3 -m timeit -s "k = '/api/orders'" "len(k)"                         # about 12 ns
```

## How it fits the project

**A stage's map side is now as fast as this design allows without weakening the memory bound.**

**Next is the reduce side:**
- merge a partition's runs from every map task;
- group each key's values in the order they came;
- join two sides key by key;
- read one key range for a sort.

## Questions to reason through

1. A stage yields pairs whose values grow, the 1,000th a thousand times larger than the first. Is the
   batched charge still exact? Would a sampled charge be?
2. Why does a buffer's peak memory grow by up to a batch's charge, and not by a batch's pairs alone? What
   else does `list(itertools.islice(...))` allocate?
3. With a 1 MiB budget, record 047 counted 100 runs where there had been 88. Explain the difference from
   the trace, and say when it would not matter.
