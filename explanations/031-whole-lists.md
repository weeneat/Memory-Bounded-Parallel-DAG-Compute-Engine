# Explanation 031: writing whole lists of records

**Commit explained:** `9ac3414` "Write whole lists of records" (commit 79).
- **`dagrun/shm.py`:** `BlockWriter.write` now takes a list, and `flush` is gone.
- **The callers:** `bench/shm.py`, `bench/transfer.py` and `tests/test_workers.py` follow.
- **`tests/test_shm.py`:** a new test checks that calls do not share blocks and that `close` frees
  the descriptor.

## What it is for

Explanation 030 built `cuts`, which finds where a list's blocks end. This commit uses it.
- **The writer now runs Python once per block,** not once per record.
- **`marshal.dumps` packs each block in C.**

[Perf record 018](../perf/018-whole-lists.md) measured the effect in one process:
- writing 100 MiB of log rows became 2.62–2.64× faster, 293 → 111 ms;
- against `ebd4160`, before the marshal format, writing is 3.5–3.6× faster;
- the descriptor transfer now beats `multiprocessing.Queue`.

## A concrete input, traced

`work/write_trace_9ac3414.py` writes:
- 10,000 records of 10 bytes and 4 of 20,000 bytes, in one call;
- `b"one more"` in a second call.

Under `strace -e trace=openat,pwrite64,close,unlink -s 4`, the output from the `cuts:` line on
(`work/write-trace-9ac3414.txt`):

```
cuts: [(0, 4368, 65525), (4368, 8736, 65525), (8736, 10002, 58975), (10002, 10004, 40015)]
openat(AT_FDCWD, "/dev/shm/dagrun-2523720-trace", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 3
pwrite64(3, "[\20\21\0"..., 65525, 0)   = 65525
pwrite64(3, "[\20\21\0"..., 65525, 65536) = 65525
pwrite64(3, "[\362\4\0"..., 58975, 131072) = 58975
pwrite64(3, "[\2\0\0"..., 40015, 192512) = 40015
after the first call: [(0, 65525), (65536, 65525), (131072, 58975), (192512, 40015)]
pwrite64(3, "[\1\0\0"..., 18, 233472)   = 18
close(3)                                = 0
descriptors: [(0, 65525), (65536, 65525), (131072, 58975), (192512, 40015), (233472, 18)]
openat(AT_FDCWD, "/dev/shm/dagrun-2523720-trace", O_RDONLY|O_CLOEXEC) = 3
close(3)                                = 0
close(4)                                = 0
...                                       (the same for the other four blocks)
rows read back: [4368, 4368, 1266, 2, 1]
segment size: 233490
unlink("/dev/shm/dagrun-2523720-trace") = 0
```

### The first call: four blocks, four system calls

**`cuts` finds four slices:**
- two full blocks of 4,368 small records, 5 + 4,368 × 15 = 65,525 bytes each;
- the last 1,266 small records with the first two large ones, 58,975 bytes;
- the last two large records, 40,015 bytes.

**Each slice becomes one `pwrite64`.** `strace -s 4` shows the first four bytes of each:
- **`[` is marshal's type code for a list.** The next bytes are its count, little-endian.
- **`\20\21`** is 0x10 and 0x11: 0x1110 = 4,368.
- **`\362\4`** is 0xF2 and 0x04: 0x04F2 = 1,266.
- **`\2` is 2.**

**The offsets are multiples of 4,096, so `mmap` can map each block:**

| Block | Length | Rounded up to | Next offset |
| --- | --- | --- | --- |
| 1 | 65,525 | 65,536 (16 pages) | 65,536 |
| 2 | 65,525 | 65,536 | 131,072 |
| 3 | 58,975 | 61,440 (15 pages) | 192,512 |
| 4 | 40,015 | 40,960 (10 pages) | 233,472 |

Before this commit the same rows took 10,004 calls of `write`. Each call ran 30 bytecode instructions,
and the same four `pwrite64`s followed.

### The second call: a block of its own

The last block holds 40,015 bytes, so `b"one more"`, at 5 + 5 + 8 = 18 bytes, would have fit.
- **It gets a new block anyway,** at 233,472: each call ends its blocks.
- **This is what the engine needs.** At task end, a map task writes each reduce partition's records
  in one call (DESIGN.md, step 4). Each reducer maps only its own partition's blocks. A block that
  held the end of partition 1 and the start of partition 2 would hand partition 2's records to the
  wrong reducer.

### `close`: one system call

`close(3)` is the only system call `close()` makes now.
- **Before this commit, `close` first called `flush`,** which wrote the pending block.
- **If that raised,** for a `str` record for instance, `os.close` never ran and the descriptor leaked.
- **Now every block is written inside `write`,** so `close` has nothing left that can fail before it
  closes.

### Reading back

- **`read_block` returns 4,368, 4,368, 1,266, 2 and 1 records:** 10,005 in all, the 10,004 of the
  first call and the one of the second.
- **Each read opens the segment, maps the block and closes twice.**
  - `close(3)` is `read_block`'s own `os.close`.
  - `close(4)` is the `mmap` object's private duplicate of the descriptor, closed when the `with
    window:` block ends (explanation 018).
- **The segment's size is 233,490:** the last block's offset, 233,472, plus its 18 bytes.
  - The gaps between blocks were never written.
  - Each gap lies inside a page that its block partly wrote, so no page is empty.

### Two details of the strace

- **`O_CLOEXEC` appears though the code passes only `O_WRONLY | O_CREAT | O_EXCL`.** Since Python
  3.4 (PEP 446), every descriptor Python creates is non-inheritable: `os.open` adds `O_CLOEXEC`, so an
  `exec` in a child process closes it.
- **`pwrite64` is the kernel's name for `pwrite`.** It writes at an explicit offset and leaves the
  descriptor's own file position alone. Python's `os.pwrite` calls it.

## The code, line by line

```python
    def __init__(self, name):
        self.name, self.offset, self.blocks = name, 0, []
```

- **`pending` and `size` are gone.** The writer no longer keeps records between calls.
- **What remains:**
  - the segment's name;
  - the offset of the next block;
  - the descriptors of the blocks written so far.

```python
    def write(self, records):
        """Write a list of records into as few blocks as hold them; the next call starts a new block."""
        for start, end, length in cuts(records):
            self.put(marshal.dumps(records[start:end], VERSION), length)
```

- **The loop resumes `cuts` once per block** and unpacks each `(start, end, length)` tuple.
- **`records[start:end]` builds a new list of the block's pointers.** It is the second slice of these
  rows: `cuts` made the first to size its guess. Record 018 measured this one at about 2 ns a row,
  since the block's rows, about 110 KB, are still in L2. Handing `marshal` the guess's own list
  instead gained nothing.
- **`marshal.dumps(..., VERSION)`** packs the block in C (explanation 029) and returns a new `bytes`
  object.
- **"As few blocks as hold them":** each slice is as full as it can be (explanation 030), so no other
  cut of the same list makes fewer blocks.
- **An empty list makes `cuts` yield nothing,** so `write([])` writes no block.

```python
    def put(self, block, length):
        """Write one block, which must be length bytes long, where mmap can map it from."""
        if len(block) != length:  # a record other than bytes may not take PREFIX + len() bytes
            raise TypeError(f"records must be bytes: a block of {len(block)} bytes, not {length}")
```

**`put` is the old `flush` without its pending list.**
- The block arrives already encoded, together with the length `cuts` predicted.
- The check is the same as before, and catches the same records: a `str` with a non-ASCII
  character takes more bytes than `len()` counts.
- The rest of `put` is unchanged:
  - the `pwrite` and its short-write check;
  - the descriptor;
  - the offset rounded up to 4,096.
- Because those lines kept their indentation, the diff shows them as unchanged.

**A `TypeError` stops `write` in the middle of a list.**
- The blocks before the bad one are written and recorded in `self.blocks`.
- The bad block is written nowhere, since the check comes before `pwrite`.
- The caller owns what happens next. `bench/shm.py`'s `life` deletes the segment, and the engine's
  coordinator will discard a failed attempt's segment.

```python
    def close(self):
        """Close the segment and return the descriptors of its blocks."""
        os.close(self.fd)
        return self.blocks
```

`close` no longer writes. It releases the descriptor and hands back the list of `(name, offset,
length)` tuples, which the producer sends to readers.

### The callers

```python
    writer.write(records)                          # bench/shm.py: the 100 MiB of rows, one call
            writer.write(rows)                     # bench/transfer.py: each pass's rows, one call
        writer.write([b"x" * (32 * 2**20)])        # tests/test_workers.py: two calls,
        writer.write([b"small"])                   #   so b"small" starts 32 MiB into the segment
```

The capped reader's test needs `b"small"` in a block of its own, 32 MiB into the segment. Writing both
in one call would place it there too, since the long record fills a block alone. Two calls say so
directly.

## The tests

- **The packing and reading tests call `write(records)` once.** Their checks are unchanged: every
  record back in order, the exact block sizes, aligned offsets, full blocks.
- **The `str` test:**

  ```python
        with self.assertRaisesRegex(TypeError, "records must be bytes"):
            writer.write(["é"])  # marshal writes it as 2 bytes of UTF-8, though len() counts 1
        self.assertEqual(writer.close(), [])  # nothing was written
  ```

  - `write` raises before any `pwrite`, so the writer has no blocks.
  - `close` still works afterwards. The test no longer closes the descriptor by hand, as it had to
    when `close` would have raised first.
- **The new test:**

  ```python
    def test_each_call_starts_a_new_block_and_close_releases_the_descriptor(self):
        fds = len(os.listdir("/proc/self/fd"))
        writer = self.writer("calls")
        writer.write([b"a"])
        writer.write([])  # no records: no block
        writer.write([b"b", b"c"])
        blocks = writer.close()
        self.assertEqual(len(os.listdir("/proc/self/fd")), fds)
        self.assertEqual([read_records(*block) for block in blocks], [[b"a"], [b"b", b"c"]])
  ```

  - **`/proc/self/fd` lists this process's open descriptors,** so counting it before the writer
    exists and after `close` shows whether `close` released the segment's.
  - **Three calls make two blocks:** `[b"a"]` and `[b"b", b"c"]`. The empty call makes none, and
    `b"b"` does not join `b"a"`'s block, though it would fit.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| No size check | the `str` test |
| `marshal.dumps` in the default format | four tests, through `read_records`' check of the type bytes |
| Each block dumps the whole list | five tests, among them the transfer test |
| Each block dumps one record too many | five tests: the size check |
| Offsets not rounded up to 4,096 | five tests: `mmap` refuses the offset |
| `close` leaves the descriptor open | the new test |
| No descriptor recorded | seven tests, every one that reads a block back |
| No check for a short `pwrite` | **none: it survives** |

**The survivor:**
- **No test can make `pwrite` write short.** On tmpfs, a write comes up short only when `/dev/shm`
  fills during it.
- **The gap predates this commit.** A later commit will test the check by replacing `os.pwrite` with a
  stub that returns fewer bytes.

The seeded bug that left offsets unaligned also left a segment from `bench/transfer.py`, which the
mutation tool removed. When the consumer fails, `transfer()` returns without stopping its producer:
record 016 listed that fix as a next step.

## The result

From [perf record 018](../perf/018-whole-lists.md):
- **Writing the 2,176,388 log rows takes 110.8–111.9 ms,** 51 ns a row:

  | Part | ns a row |
  | --- | --- |
  | `cuts` | 20 |
  | The second slice | 2 |
  | `marshal.dumps` | 15 |
  | The kernel's `pwrite`s and the segment's deletion | 14 |

  That is the practical, and 2.16–2.19× the 51.2 ms C ideal.
- **The descriptor transfer takes 0.180 s for 97.9 MiB and 0.616–0.621 s for 489.6 MiB.**
  - Against the committed queue: 1.28–1.29× and 1.96–2.01× faster, with 1.80–1.85× less CPU.
  - Against a queue whose lists are cut the same way: the same wall time at 97.9 MiB, 1.56× faster at
    489.6 MiB, and 1.5× less CPU at both sizes.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm -v
strace -e trace=openat,pwrite64,close,unlink -s 4 python3 work/write_trace_9ac3414.py
taskset -c 3 python3 work/shm_compare_9ac3414.py
taskset -c 2,3 python3 -m bench.transfer
```

In the strace, count the `pwrite64` lines (one per block) and check that every offset divides by
4,096.

## How it fits the project

- **The shared-memory path no longer runs Python per record:**
  - the writer cuts and packs whole lists;
  - the reader parses whole blocks (explanation 029).
- **Milestone 2's comparison is next.** `bench/transfer.py`'s queue will cut its lists with `cuts` too,
  so that both methods carry the same batches. The producer will also be reaped when the consumer
  fails.
- **Milestone 3's map tasks will call `write` once per reduce partition.** The rule that each call
  ends its blocks keeps partitions apart.

## A question to reason through

A caller runs `writer.write([b"ok"] * 20_000 + ["é"])`. Each `b"ok"` takes 7 bytes in a block.
1. How many blocks does `cuts` find, and which one holds the `"é"`?
2. When `write` raises, what does `writer.blocks` hold, and what has been written to the segment?
3. Is the descriptor still open, and what must the caller do with the writer and the segment?
