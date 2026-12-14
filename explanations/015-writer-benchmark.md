# Explanation 015: the block-writer benchmark

**Commit explained:** `f59cbbe` "Benchmark the block writer" (commit 40). It added `bench/shm.py` and
`tests/test_bench_shm.py`.

## What it measures, and against what

Commit 38's `BlockWriter` ([014](014-block-writer.md)) packs records into blocks of a `/dev/shm`
segment. AGENTS.md asks for two comparisons, so the benchmark measures it twice over:

- **An ideal**, from the host's limits: perf record 009 adds a C program for it.
- **A practical time**, from the cheapest CPython code that does the same work: this commit provides
  `one_loop` for it.

Both functions write the same rows into the same segment, byte for byte, so their times differ only
by how the code works.

The rows come from the seeded access log, which `make_log` writes ([002](002-benchmark-harness.md)).
Rows like these are what the reference job in DESIGN.md shuffles. The first 100 MiB hold 2,176,388
rows of 47.2 bytes on average.

## A concrete input, traced

### Loading the rows

```python
with open(LOG, "rb") as f:  # whole rows, without their newlines
    records = f.read(100 * MiB).rpartition(b"\n")[0].split(b"\n")
```

- **`f.read(100 * MiB)`** returns 104,857,600 bytes. The read cuts the file in the middle of a row.
- **`.rpartition(b"\n")`** splits at the *last* newline, at byte 104,857,556, into three parts:
  everything before it, the newline, and the 43 bytes after it. The `[0]` keeps the first part and
  drops `2026-12-07T04:19:30Z,POST,/api/orders/33,30`, the partial row. So every record is a whole row.
- **`.split(b"\n")`** cuts the rest into rows without their newlines: 2,176,388 `bytes` objects. The
  first three are:
  - `2026-12-07T10:09:25Z,GET,/api/orders/37,503,1098`, 48 bytes;
  - `2026-12-07T03:23:37Z,GET,/api/items/59,200,77`, 45 bytes;
  - `2026-12-07T02:27:26Z,GET,/api/users/23,200,1129`, 47 bytes.
- **Memory.** The read and `rpartition` each make a 100 MiB object, and both are freed as soon as the
  line ends. Only the rows stay alive: 80 bytes each, as `sys.getsizeof` reports for a 47-byte row,
  so about 174 MB, plus a list of 17.4 MB.

  The first version of this file kept the 100 MiB `data` in a variable through the whole run; this
  one does not, and it is a line shorter.

### `one_loop` on those rows

```python
def one_loop(records):  # the fastest CPython found: the same segment from one loop over local names
    fd = os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    pending, offset, pack = bytearray(), 0, HEADER.pack
    for record in records:
        if len(pending) + 4 + len(record) > BLOCK:
            os.pwrite(fd, pending, offset)
            offset += len(pending) + -len(pending) % 4096
            pending = bytearray()
        pending += pack(len(record))
        pending += record
    os.pwrite(fd, pending, offset)
    os.close(fd)
```

1. **Setup.** `fd` is the new segment `/dev/shm/dagrun-<pid>-bench`. `pack = HEADER.pack` looks up the
   method once, before the loop, so the loop's body uses only local names.
2. **Row 1, 48 bytes.** The check is 0 + 4 + 48 = 52 > 65,536: false. The buffer gets `00 00 00 30` and
   the row: 52 bytes.
3. **Row 2, 45 bytes.** 52 + 4 + 45 = 101 > 65,536: false. The buffer gets `00 00 00 2d` and the row:
   101 bytes.
4. **Row 3, 47 bytes.** The buffer gets `00 00 00 2f` and the row: 152 bytes.
5. **About 1,280 rows later** the check comes out true:
   - the block goes out in one `pwrite` at offset 0;
   - `offset` moves past it to the next multiple of 4,096, which here is 65,536, because a full block
     ends within one row of 64 KiB;
   - a new buffer starts with the row that did not fit.
6. **After the last row**, one more `pwrite` writes the last, shorter block.

The whole run writes 1,701 blocks. This is `BlockWriter`'s algorithm. Only the form differs: no
method call per row, and no attributes of `self` or `HEADER` to look up.

### `life`: what each timed call does

```python
def life(fn, records):  # what each timed call does: create, fill and delete one segment
    try:
        fn(records)
    finally:
        os.unlink(PATH)
```

- **It deletes inside the timed call.** `bench()` cannot run untimed code between calls, and the next
  call's `O_EXCL` would refuse a name that still exists.
- **The deletion has a cost.** Deleting a 111 MB segment frees about 27,000 pages, which takes the
  kernel about 7 ms. That is included for both functions and for the C ideal.
- **`finally` cleans up after a failure too.** A call that fails leaves no 111 MB file in RAM-backed
  `/dev/shm`.

### `bench` and the output

```python
for fn in (block_writer, one_loop):
    bench(fn.__name__, lambda fn=fn: life(fn, records), 7, payload)
```

- **`bench()` from `bench/harness.py`** runs `timeit.repeat` with the garbage collector on, as in
  the engine: 7 repetitions of 1 call each. It prints the median, the minimum, the maximum and
  `payload / MiB / median`.
- **`lambda fn=fn:`** binds the current `fn` when the lambda is made. Without the default, the name
  would be looked up when the lambda runs ([012](012-word-count-benchmark.md) explains this late
  binding). Here each lambda runs before the loop moves on, so it would not matter, but the default
  makes it safe.

Run 1 at `f59cbbe` printed:

```
input: 2176388 rows of work/access-256MiB-seed7.csv, 102681169 bytes
block_writer             median   520.871 ms  min   519.595 ms  max   521.771 ms     188.0 MiB/s
one_loop                 median   337.487 ms  min   335.448 ms  max   338.320 ms     290.2 MiB/s
```

The writer's figure is 102,681,169 / 1,048,576 / 0.520871 = 188.0 MiB/s, or 239 ns a row.
`one_loop`'s is 155 ns a row.

## Why `one_loop` is the practical baseline

`work/shm_write_variants_7abdb39.py` timed six ways to produce the same segment, each checked
byte-identical with SHA-256, in one process on CPU 3:

| Variant | Median | Per row |
| --- | --- | --- |
| `BlockWriter` | 572.3 ms | 262.9 ns |
| **One loop with two `+=`, as `one_loop`** | **349.6 ms** | **160.6 ns** |
| The same, counting the block's bytes in a local int | 350.7 ms | 161.1 ns |
| A list of parts per block, then `b"".join` | 362.0 ms | 166.3 ns |
| Headers made by `map` inside `zip` | 391.6 ms | 179.9 ns |
| One fixed 64 KiB buffer, `pack_into` and slice assignment | 631.2 ms | 290.0 ns |
| Batch: all rows packed by `map` and `join`, cut with `bisect` | 636.6 ms | 292.5 ns |

- **The fixed buffer is slow** because it does more Python arithmetic per row. Computing
  `buf[used + 4:used + 4 + n]` builds a slice object, and `pack_into` takes three arguments.
- **The batch version runs no Python per row, yet it is the slowest.** It makes 2.2 million header
  objects, a 4.35-million-item list for `join`, a 111 MB result and two lists of 2.2 million ints. Each
  pass walks objects scattered over 174 MB.

So one streaming pass with as little Python per row as possible wins.

## The test

```python
def test_the_practical_baseline_writes_the_same_segment_as_block_writer(self):
    self.addCleanup(remove_segment)
    records = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b"", b"end"]
```

- **The records.** 5,000 short records, from 0 to 196 bytes, then a 65,537-byte record longer than a
  block, an empty record and `b"end"`. That makes 548,557 bytes of records and headers, and a
  557,067-byte segment.
- **The check.** Each function writes the segment; the test reads it back and deletes it, then
  checks that it spans more than four blocks and that both segments are equal.
- **Cleanup comes first.** `addCleanup(remove_segment)` is registered before anything is written, so
  no failure can leave the segment behind. `remove_segment` checks that the file exists, because a
  passing run has already deleted it.
- **Why a test and not an `assert` in the benchmark.** The check runs on every commit. If a later
  commit changes the block format, this test fails until `one_loop` changes too, so the baseline
  always does the same work as the writer.
- **One subtle difference.** `one_loop` does not skip an empty buffer the way `flush()` does. If the
  first row were longer than 65,532 bytes, `one_loop` would issue a `pwrite` of 0 bytes. The file would
  be the same, so the test cannot see it; it costs one system call.

## How to verify it yourself

```sh
taskset -c 3 python3 -m bench.shm
python3 -m unittest tests.test_bench_shm -v
ls /dev/shm          # no dagrun-* entries afterwards
```

## How it fits the project

- **It follows `bench/wordcount.py`** ([012](012-word-count-benchmark.md)): there too, the practical
  baseline ran inside the benchmark, with `free_running` doing the same work without the engine.
- **Perf record 009 completes it.** It adds the C ideal and finds where `write()`'s extra 84 ns a row
  go.
- **It will grow.** Later in milestone 2 the same file will time the reader, and then 100 MiB and
  500 MiB transfers against `multiprocessing.Queue`.

## A question to reason through

`life()` deletes the segment inside the timed call. Suppose it did not: the deletion moved outside the
timing and each call used a fresh name. Which of the three times (`BlockWriter`, `one_loop`, the C
ideal) would change most, in milliseconds and in proportion? What would that do to the gaps between
them? Hint: deleting takes about 7 ms, and the C ideal is about 51 ms.
