# Explanation 043: runs of pairs

**Commit explained:** `8efbe2e` "Let runs hold pairs as well as bytes" (commit 113).
- **`dagrun/shm.py`:** `cuts` takes a `size` function.
- **`dagrun/shuffle.py`:** `write_run` takes one and passes it on.
- **`tests/test_shuffle.py`:** one new test.

## Why it exists

**Milestone 3's last piece is the combiner.** For each key it keeps a partial aggregate (a count, a sum,
a minimum or a maximum), and when it spills it writes `(key, partial)` pairs.
- The reduce task adds or compares those partials as numbers.
- Runs could hold only bytes, because `cuts` measured each record with `len`.

**`len` of a pair is 2, whatever it holds.** Given pairs, `cuts` would misjudge every block. Run on the
test's pairs before this commit, it cut a first block of 9,361 pairs.
- It thought the block was 65,532 bytes.
- `marshal` made it 318,279, 4.9× over the 64 KiB limit.

## A concrete input, traced

```python
pairs = [(b"/api/items/1", 3), (b"/api/orders/2", 5)]
write_run("work/pairs-trace-run", pairs, lambda pair: len(pair[0]) + 10)
```

**1. `write_run` calls `cuts(pairs, size)`,** which starts at `start = 0, count = 1`.
- **The first guess:** `end = min(0 + 1, 2) = 1`.
- **Its length:** `PREFIX * (1 - 0 + 1) + size(pairs[0])` = 5 × 2 + (12 + 10) = 32.
  - The `PREFIX` count is one more than the records, because the list itself has a 5-byte header.
- **The growing loop checks one more pair:** 32 + 5 + (13 + 10) = 60 ≤ 65,536. So `length = 60` and
  `end = 2`, the end of the list.
- **The shrinking loop does not run,** since 60 ≤ `BLOCK`.
- **`cuts` yields `(0, 2, 60)`.**

**2. `marshal.dumps(pairs[0:2], 2)` makes exactly 60 bytes,** the number `cuts` predicted:

```
5b 02 00 00 00                     '[' a list of 2
28 02 00 00 00                     '(' a tuple of 2
73 0c 00 00 00 2f 61 70 69 ... 31  's' 12 bytes: /api/items/1
69 03 00 00 00                     'i' a 32-bit int: 3
28 02 00 00 00                     '(' a tuple of 2
73 0d 00 00 00 2f 61 70 69 ... 32  's' 13 bytes: /api/orders/2
69 05 00 00 00                     'i' a 32-bit int: 5
```

**Each item is a type byte and four bytes, then its contents.** So a pair costs 5 for its tuple, 5 for
its key's header, the key, and 5 for its int: the key plus 15.
- `cuts` counts one `PREFIX` per record itself.
- So `size` returns the rest: the key plus 10.

**3. zlib compresses the 60 bytes to 50.** `write_run` writes the 4-byte length (`32 00 00 00`, 50),
the 50 bytes, then `END`, four zero bytes. `strace` shows one buffered `write` of the 58 bytes:

```
openat(AT_FDCWD, "work/pairs-trace-run", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666) = 3
write(3, "2\0\0\0x\1\213fb``\320\0\21\305<@B?\261 S?\263$5\267X\3370\223\31"..., 58) = 58
close(3)                                = 0
```

- **`"2\0\0\0"` is the length 50,** since byte 0x32 is the character `2`.
- **`x\1` is zlib's header for level 1.**
- **`O_EXCL` comes from mode `"xb"`** (explanation 035).

**4. `read_run` gives back `[(b'/api/items/1', 3), (b'/api/orders/2', 5)]`.** It needed no change,
since `marshal.loads` rebuilds whatever was dumped.

## The code, line by line

```python
def cuts(records, size=len):
    """Yield (start, end, length) for consecutive slices of records, each the most that one block holds.

    size(record) is a record's marshalled length less PREFIX: len for bytes, as BlockWriter needs.
    """
```

**A default value is evaluated once, when `def` runs, and stored on the function:**

```
>>> cuts.__defaults__
(<built-in function len>,)
```

- **Callers that pass nothing get the builtin `len`.** `BlockWriter.write` (explanation 030) and the
  sort's map tasks (explanation 039) pass bytes, so they are unchanged.
- **A function is a value in Python,** so `len` and a lambda can be passed alike.
- **The docstring states the contract.** `size` must give marshal format 2's length less the
  5 bytes `cuts` adds.

```python
        length = PREFIX * (end - start + 1) + sum(map(size, records[start:end]))
        while end < len(records) and length + PREFIX + size(records[end]) <= BLOCK:
            length += PREFIX + size(records[end])
...
            length -= PREFIX + size(records[end])
```

**These are the three places `cuts` measured a record, each now with `size` instead of `len`.**
- The first guess, as many records as the last block held.
- The growing loop.
- The shrinking loop.

The algorithm is explanation 030's.

**`dis` shows the cost for bytes is unchanged.**
- **`LOAD_GLOBAL len` became `LOAD_FAST_BORROW size`.** It reads a slot in the frame instead of looking
  `len` up through the builtins.
- **The call runs the same C function as before.**
- **Record 028 measured no difference:** 667.1–675.7 ms against 667.7–676.1 ms for the log's rows.

```python
def write_run(path, records, size=len):
    ...
        for start, end, _ in cuts(records, size):  # size, as cuts takes it, for records other than bytes
```

**`write_run` only forwards `size`.** It ignores the predicted length (`_`), because zlib changes the
length anyway.

**So for runs, a `size` that overestimates is safe.** Blocks just come out smaller.

**One that underestimates breaks the 64 KiB bound.** A reduce holds one decompressed block per run.

**`BlockWriter` is stricter.** `put` raises `TypeError` unless a block is exactly the predicted length,
which is how it refuses records that are not bytes.

**Why the combiner will need its own `size`:** format 2 writes an int outside 32 bits as a longer
`'l'` record, and a float as 9 bytes. Measured lengths:

| Pair | Bytes beyond the key |
| --- | --- |
| `(b"k", 2**31 - 1)` | 15 |
| `(b"k", 2**31)` | 21 |
| `(b"k", 1.5)` | 19 |

In `size` terms, these are 10, 16 and 14. A sum over 2 GiB of rows can pass 2³¹.

**Why format 2:** `VERSION = 2` writes every object in full, with no back-references. A record's
length is therefore the same wherever it appears. Python's default format is smaller (31 bytes for
the test's first pair, against 34), but it is not predictable.

## The test

```python
    def test_a_run_of_pairs_fills_its_blocks_by_the_size_it_is_given(self):
        pairs = ([(b"/api/orders/%07d" % i, i) for i in range(10_000)]  # 34 bytes each in marshal format 2,
                 + [(b"/api/orders/%07d/" % i + b"x" * 40, i) for i in range(10_000, 20_000)])  # then 75
        write_run(self.path, pairs, lambda pair: len(pair[0]) + 10)
        self.assertEqual(list(read_run(self.path)), pairs)
```

**The keys are already sorted:** zero-padded numbers, and the second half's keys start at 0010000.
`read_run` must give every pair back in order.

```python
        sizes = []
        with open(self.path, "rb") as f:
            while (header := f.read(LENGTH.size)) != END:
                sizes.append(len(zlib.decompress(f.read(LENGTH.unpack(header)[0]))))
```

**This walks the file's own layout:** a length header, then the compressed block, until `END`.
- **The `:=` operator assigns and tests in one expression.**
- **`decompress` restores each block's marshalled bytes,** whose length is what `cuts` bounded.

```python
        self.assertTrue(all(BLOCK - 75 < size <= BLOCK for size in sizes[:-1]))  # full, and never over
        self.assertEqual(sum(sizes), 5 * len(sizes) + (34 + 75) * 10_000)  # a list's 5 bytes, then its pairs
```

**Every block but the last must be full:** within one large pair of 64 KiB, and never over. The total
must be one 5-byte list header per block plus the pairs' bytes.

**Why two sizes of pair?** The first version used only the 34-byte pairs, and the seeded bug that
measured the shrinking loop with `len` survived it.
- With one size, every first guess is exactly a full block of 1,927 pairs (1,927 × 34 + 5 = 65,523),
  and the shrinking loop never runs.
- With the 75-byte pairs after them, the trace (`work/pairs-trace-8efbe2e.txt`) shows the loop
  running:

| Block | First guess | Kept | Steps back |
| --- | --- | --- | --- |
| starting at 9,635 | 1,927 pairs, the last block's count | 1,073: 365 of 34 bytes and 708 of 75, 65,515 bytes | 854 |
| starting at 10,708 | 1,073 pairs | 873: 873 × 75 + 5 = 65,480 bytes | 200 |

**The 17 blocks hold 1,927, 1,073, 873 or 562 pairs.** That is 1,054 steps back in all, each of which
must subtract the size that `size` gives.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle -v
python3 -c "from dagrun.shm import cuts; print(list(cuts([(b'/api/items/1', 3), (b'/api/orders/2', 5)], lambda p: len(p[0]) + 10)))"
```

The second command should print `[(0, 2, 60)]`; with no `size`, it prints `[(0, 2, 19)]`.

**Four seeded bugs were each caught by the new test:**
- `write_run` dropping `size`;
- each of the three measurements in `cuts` going back to `len`.

## How it fits the project

**`cuts` began as the shared-memory block writer's packer** (explanation 030). Runs reused it
(explanation 035), and now it serves any record whose marshalled length a caller can state.

**Record 028 shows the cost:** 185 ns a pair, half of it zlib, and 1.00–1.01× the cheapest CPython
found.

**Next is the combiner itself:** a dict of partial aggregates, charged per entry, spilled as sorted
pairs by hash partition and folded again by the reduce.

## Questions to reason through

1. A `size` that always returned 1,000 would still give a correct run. What would be wrong with it,
   and which part of the engine would pay?
2. Suppose `cuts` started each block with a count of 1 instead of the last block's count. Would the
   shrinking loop ever run? What would that cost for the 2,176,388 log rows?
3. The combiner's SUM may pass 2³¹. Write a `size` that stays exact for any int, using
   `int.bit_length` and marshal's 15-bit digits.
