# Explanation 019: the block-reader benchmark

**Commit explained:** `929d0ea` "Benchmark the block reader" (commit 49). It extended `bench/shm.py`
and `tests/test_bench_shm.py`.

## What it measures, and against what

[018](018-block-reader.md)'s `read_block` maps one block and returns its records. This commit times it
the way [015](015-writer-benchmark.md) timed the writer: on the same 2,176,388 log rows, against the
fastest CPython found for the same work, with a test that both return the same thing.

That baseline is `pread_block`. It reads the block with one `os.pread` into a `bytes` object and runs
`read_block`'s loop on that. It reads only the block's own bytes, so it meets DESIGN.md's constraint
for capped workers just as mapping a window does.

## The code

```python
def pread_block(block):  # the fastest CPython found: one pread into bytes, then read_block's loop
    name, offset, length = block
    fd = os.open(os.path.join(SHM, name), os.O_RDONLY)
    try:
        data = os.pread(fd, length, offset)
    finally:
        os.close(fd)
    records, pos = [], 0
    while pos < length:
        (size,) = UNPACK(data, pos)
        pos += HEAD
        records.append(data[pos:pos + size])
        pos += size
    return records


def read_all(read, blocks):  # what each timed read does: every block, dropping its rows as a reducer would
    for block in blocks:
        read(block)
```

and, at the end of the main block:

```python
    try:  # one segment, written once, for the readers
        blocks = block_writer(records)
        for fn in (read_block, pread_block):
            bench(fn.__name__, lambda fn=fn: read_all(fn, blocks), 7, payload)
    finally:
        os.unlink(PATH)
```

`block_writer` now returns `writer.close()`, the descriptors, instead of nothing.

## A concrete input, traced

### One block through `pread_block`

`work/one_pread_929d0ea.py` writes the single record `b"/api/orders,503"`, which gives the block
`(name, 0, 19)`. It reads that block twice and traces the second read:

```
openat(AT_FDCWD, "/dev/shm/dagrun-2385478-bench", O_RDONLY|O_CLOEXEC) = 3
pread64(3, "\0\0\0\17/api/orders,503", 19, 0) = 19
close(3)                                = 0
```

1. **`os.open`** opens the segment read-only: descriptor 3.
2. **`os.pread(3, 19, 0)`** copies the block's 19 bytes from the segment's pages into a new 19-byte
   `bytes` object, `data`.
3. **`os.close(3)`.** Nothing keeps a descriptor or a mapping after this point.
4. **The loop** runs on `data`. `UNPACK(data, 0)` gives `(15,)`, then `data[4:19]` copies out
   `b"/api/orders,503"`, and `pos` reaches 19, the length.

That is three system calls, against `read_block`'s seven ([018](018-block-reader.md)). `pread_block`
needs no `fstat` and no duplicate descriptor from CPython's `mmap`, no `mmap` and no `munmap`. The
price is one extra copy: every block passes through `data` before its records are sliced out.

### The whole run

- **`block_writer(records)`** writes the 2,176,388 rows into one segment once, untimed, and returns
  1,701 descriptors.
- **`read_all(read_block, blocks)`** calls `read_block` on every block and drops each list of records
  at once. This happens 7 times, timed by `bench()`.
- **`read_all(pread_block, blocks)`** does the same with the baseline.
- **The `finally`** deletes the segment even if a reader fails.

Run 1 at `929d0ea` printed:

```
read_block               median   360.850 ms  min   359.990 ms  max   362.525 ms     271.4 MiB/s
pread_block              median   330.675 ms  min   329.004 ms  max   331.840 ms     296.1 MiB/s
```

That is 165.8 ns a row for `read_block` and 151.9 ns for `pread_block`: the baseline is 9% faster,
although it copies every block once more.

## Why each block's rows are dropped

A first version of the timing kept every row in one list, as the writer's benchmark keeps its input
alive. `work/shm_read_variants_0f3739a.py` measured that, and every variant took about 46,000 minor
page faults per call, with or without `mmap`:

- **The cause is the rows themselves.** Each call makes 2,176,388 new `bytes` objects of 80 bytes,
  174 MB in all.
- **pymalloc gets that memory from the kernel in 1 MiB arenas.** `sys._debugmallocstats()` reports
  `1048576 bytes/arena`.
- **It gives an arena back when the arena empties.** Once a call's list is dropped, its arenas go back
  to the kernel, and the next call faults about 42,500 fresh pages in again, plus about 4,250 for the
  17 MB list.

At perf/000's 1.45 µs a first touch, that is about 66 ms of every call (an estimate), and none of it is
the reader's cost. A reducer consumes a block's records and drops them, so its memory is reused.
`read_all` does the same, and then the only faults left are `read_block`'s 1,701, one per mapped
block. In the variant script, `pread_block` took none at all.

## Why `pread_block` is the baseline

From `work/shm-read-variants-0f3739a.txt`, all on CPU 3:

| Variant | Every row kept | Each block's rows dropped |
| --- | --- | --- |
| `read_block` | 401.4 ms | 370.4 ms |
| `mmap` with `trackfd=False` | 392.5 ms | 362.3 ms |
| `mmap` with `MAP_POPULATE` | 395.4 ms | |
| One `pread` per block | 366.8 ms | **329.4 ms** |
| One `pread` per block, segment opened once | 362.6 ms | |
| One mapping of the whole segment | 370.8 ms | |

- **Mapping the whole segment** is ruled out by DESIGN.md for capped workers, and it is slower than
  `pread` anyway.
- **Opening the segment once** saves about 2.5 µs a block (366.8 against 362.6 ms). But a reducer's
  blocks come from many segments, one per map task, so the baseline opens each block's segment, as
  `read_block` does.

## The test

```python
def test_the_practical_reader_returns_what_read_block_returns(self):
    self.addCleanup(remove_segment)
    blocks = block_writer([b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b""])
    self.assertGreater(len(blocks), 4)
    self.assertEqual([pread_block(block) for block in blocks], [read_block(block) for block in blocks])
```

- **The records** span more than four blocks, include a record longer than a block and end with an
  empty one, so a block's last record is empty.
- **The comparison** is block by block, so a baseline that gave the right rows in the wrong blocks
  would fail too.
- **The cleanup** is registered before anything is written, so the segment goes even if the test
  fails.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_shm -v
taskset -c 3 python3 -m bench.shm
strace python3 work/one_pread_929d0ea.py 2>&1 | sed -n '/=== start/,/=== end/p'
taskset -c 3 python3 work/shm_read_variants_0f3739a.py      # the table above
```

## How it fits the project

- **It completes the benchmark for both halves.** `bench/shm.py` now times the writer and the reader,
  each against its fastest CPython equivalent.
- **The perf record that follows** adds a C ideal for reading (`bench/shm_read.c`). It also explains
  why mapping loses to copying here: the mapping costs about 10 µs a block, and parsing records out of
  an `mmap` object is about 6% slower than out of `bytes`. Nearly all of that is in `unpack_from`; the
  slicing costs the same.
- **It is the first evidence on DESIGN.md's choice to map windows.** The choice still holds for capped
  workers. Whether a mapped window or a `pread` is the better way to read one belongs to the
  milestone's transfer benchmark against `multiprocessing.Queue`, where it can be judged end to end.

## A question to reason through

`pread_block` copies each 64 KiB block once more than `read_block` does, yet it runs 9% faster.
Use `work/shm-read-parse-0f3739a.txt`: mapping, touching and unmapping a block costs 9.9 µs; parsing
1,280 records costs 189.1 µs from the mapping and 177.4 µs from a `bytes` copy. Roughly how much
time per block does the copy itself have to cost for `pread_block` to win? Is that plausible at
perf/000's memcpy rate of 7.98 GB/s?
