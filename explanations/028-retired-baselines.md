# Explanation 028: retiring the old block format's baselines

**Commit explained:** `ebd4160` "Retire the old block format's baselines" (commit 71). It removed
`one_loop` and `pread_block` from `bench/shm.py` and replaced their two tests in
`tests/test_bench_shm.py`.

## What it is for

[Perf record 015](../perf/015-transfer.md) decided to change what a block holds. Today each record is a
4-byte length and its bytes, packed and parsed by Python loops. Next, each block will be one list of
records in marshal's format 2, packed and parsed in C.

`bench/shm.py` held two functions that depend on today's format:
- **`one_loop`** wrote the same segment as `BlockWriter`, in one tight loop. It was the practical
  baseline of records [009](../perf/009-block-writer.md) and [010](../perf/010-faster-block-write.md).
- **`pread_block`** parsed a block read with `os.pread`. It was the practical baseline of record
  [011](../perf/011-block-reader.md).

Their tests checked that they wrote and read exactly what the engine does. After the format change,
both tests would fail, and the functions would measure a format the engine no longer uses. This commit
removes them first, so that the format change stays one understandable commit under the 50-line limit.
The records keep their results; the next records take practical baselines from probes in `work/`, as
record 015 did.

## A concrete input, traced

`taskset -c 3 python3 -m bench.shm`, run twice at `ebd4160` (`work/bench-shm-ebd4160.txt`):

```
commit ebd4160; cpython 3.14.4; 1 CPUs; MemAvailable 2790 MiB; swap used 14709 MiB
input: 2176388 rows of work/access-256MiB-seed7.csv, 102681169 bytes
block_writer             median   394.132 ms  min   390.594 ms  max   395.422 ms     248.5 MiB/s
read_block               median   365.519 ms  min   363.176 ms  max   368.008 ms     267.9 MiB/s
commit ebd4160; cpython 3.14.4; 1 CPUs; MemAvailable 2857 MiB; swap used 14709 MiB
input: 2176388 rows of work/access-256MiB-seed7.csv, 102681169 bytes
block_writer             median   398.521 ms  min   394.993 ms  max   403.433 ms     245.7 MiB/s
read_block               median   371.614 ms  min   367.608 ms  max   376.810 ms     263.5 MiB/s
```

How each line comes about:
1. **`machine_state()`** names the commit and interpreter. "1 CPUs" is the affinity that `taskset -c 3`
   set, which `os.sched_getaffinity` reports.
2. **The input** is the first 100 MiB of the seeded log, cut at its last newline and split into
   2,176,388 rows of 102,681,169 bytes, the newlines dropped.
3. **`block_writer`** is timed 7 times through `life(block_writer, records)`. Each call:
   - creates `/dev/shm/dagrun-<pid>-bench` with `O_EXCL`;
   - calls `writer.write(record)` 2,176,388 times;
   - writes 1,701 blocks;
   - closes the segment, and `life`'s `finally` deletes it.

   The median, 394.1 ms, is 181 ns a row, and 102,681,169 bytes ÷ 0.394 s = 248.5 MiB/s.
4. **For the reader, one segment is written once,** outside the timing. `read_all(read_block, blocks)`
   is then timed 7 times. Each call maps and parses all 1,701 blocks and drops their rows: 365.5 ms,
   168 ns a row.
5. **Both numbers are the "before" of the coming format change.** They agree with records 010
   (381.0–382.8 ms) and 011 (360.9–361.5 ms) to within 5%.

## The code, line by line

### What went

```python
-def one_loop(records):  # the fastest CPython found: the same segment from one loop over local names
-    ...
-def pread_block(block):  # the fastest CPython found: one pread into bytes, then read_block's loop
-    ...
```

- **Both loops parse or pack the 4-byte length of each record,** which is exactly the work the new
  format moves into C.
- **The imports they needed went with them:**
  - `HEADER` from `dagrun.ipc`, whose `pack` wrote the lengths;
  - `BLOCK`, `HEAD` and `UNPACK` from `dagrun.shm`.

  `BLOCK` stays in use elsewhere. `HEAD` and `UNPACK` are now used only inside `dagrun/shm.py`, which
  drops them in the next commit.

### What stayed

```python
def block_writer(records):
    writer = BlockWriter(NAME)
    for record in records:
        writer.write(record)
    return writer.close()


def read_all(read, blocks):  # what each timed read does: every block, dropping its rows as a reducer would
    for block in blocks:
        read(block)


def life(fn, records):  # what each timed call does: create, fill and delete one segment
    try:
        fn(records)
    finally:
        os.unlink(PATH)
```

- **`read_all` and `life` still take the function to time.** They now always get `read_block` and
  `block_writer`, but a baseline for the new format can be timed by the same helpers. Keeping them also
  kept the commit at 44 changed lines, under the limit.
- **`life` deletes the segment in `finally`,** so a write that raises leaves nothing behind. The next
  timed call needs that: its `O_EXCL` would fail on a leftover segment.

```python
    bench("block_writer", lambda: life(block_writer, records), 7, payload)
    try:  # one segment, written once, for the reader
        blocks = block_writer(records)
        bench("read_block", lambda: read_all(read_block, blocks), 7, payload)
    finally:
        os.unlink(PATH)
```

- **Two `bench` calls replace the two loops** over `(block_writer, one_loop)` and
  `(read_block, pread_block)`.
- **The labels are now written out,** where `fn.__name__` used to provide them.
- **The lambdas need no `fn=fn` default any more.** That idiom binds a loop variable's current value
  when the lambda is made; without it, a lambda reads the variable when it runs. Each old lambda ran
  within its own iteration anyway, so the default was a precaution. Without a loop it has nothing to
  guard against.
- **`bench`** ([002](002-benchmark-harness.md)) runs `timeit.repeat(fn, setup="gc.enable()", repeat=7,
  number=1)`. It prints the median, minimum and maximum, and MiB/s from the median.

## The tests

```python
RECORDS = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b"", b"end"]
```

Rows of many lengths, one longer than a block, an empty row and a short last one.

```python
    def test_the_timed_writer_and_reader_return_every_record(self):
        self.addCleanup(remove_segment)
        blocks = block_writer(RECORDS)
        self.assertGreater(len(blocks), 4)
        self.assertEqual([r for block in blocks for r in read_block(block)], RECORDS)
        seen = []
        read_all(seen.append, blocks)
        self.assertEqual(seen, blocks)  # every block, once, in order
```

- **`addCleanup(remove_segment)`** deletes the segment even if an assertion fails. AGENTS.md asks that
  of every test that creates `/dev/shm` segments.
- **The round trip:** the timed writer's blocks read back as every record, in order.
- **`read_all` gets `seen.append` instead of a reader.** The list then records each block it was
  given, which shows that `read_all` visits every block once, in order. Asserting only that `read_all`
  returned would not catch a loop over `blocks[:1]`, a seeded bug.

```python
    def test_a_timed_write_deletes_its_segment_even_when_it_fails(self):
        self.addCleanup(remove_segment)
        life(block_writer, RECORDS)
        self.assertFalse(os.path.exists(PATH))
        with self.assertRaises(TypeError):
            life(block_writer, RECORDS + [None])  # len(None) fails after the segment was created
        self.assertFalse(os.path.exists(PATH))
```

- **The second call fails partway:** `BlockWriter` has created the segment and written most of the
  records' blocks when `len(None)` in `write` raises `TypeError`.
- **The segment must be gone anyway.** Only `life`'s `finally` can have deleted it.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| `block_writer` returns no descriptors | the round trip |
| `read_all` reads only the first block | the round trip, through `seen` |
| `life` never deletes the segment | the deletion test |
| `life` deletes only after a write that succeeded | the deletion test's failing write |

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_shm -v
taskset -c 3 python3 -m bench.shm
git show ebd4160 --stat
```

## How it fits the project

- **Next, the format change.** `BlockWriter` will gather records into a list and write each block as
  one `marshal.dumps(..., 2)`. `read_block` will become one `marshal.loads` of the mapped block. The
  numbers above, 181 and 168 ns a row, are what that commit's perf record will compare against.
- **Then `write` will take a whole list of records per call,** cut into blocks in C.

## A question to reason through

Both tests register `remove_segment` with `addCleanup`, although `life` and the first test's own code
should leave no segment. Suppose `life` had the seeded bug that skips the deletion, and the cleanup were
missing. Which other tests in the same run would then fail, and with what error?

Hint: `PATH` is computed once, when `bench.shm` is imported, from the test process's pid.
