# Explanation 034: testing the writer's short-write check

**Commit explained:** `5a07669` "Test the writer's short-write check" (commit 87). It adds one test to
`tests/test_shm.py`, and the import of `unittest.mock`.

## What it is for

`BlockWriter.put` checks what `os.pwrite` returns:

```python
        if os.pwrite(self.fd, block, self.offset) != length:
            raise OSError(f"short write to {SHM}/{self.name}")
```

**`pwrite` returns the number of bytes it wrote, which can be fewer than asked.** On tmpfs, that happens
when `/dev/shm` fills during the write: the kernel writes what fits and returns that count. Only the
next call fails with `ENOSPC`.

**Without the check, the writer would record a descriptor for a block that is only partly there.** A
reader would then map garbage, or zeros, past the short end.

**No test reached the check.** Explanation 031's seeded bug that removed it survived. A real short write
needs a full `/dev/shm`, which would take RAM from the whole host. This commit fakes one instead.

## A concrete input, traced

`work/short_write_trace_5a07669.py` writes `[b"abc"]` with `os.pwrite` replaced by a stub that
returns 3 (`work/short-write-trace-5a07669.txt`):

```
cuts: [(0, 1, 13)]
inside the patch, os.pwrite is MagicMock and shm.os is os: True
OSError: short write to /dev/shm/dagrun-2526175-short
the stub was called with: call(3, b'[\x01\x00\x00\x00s\x03\x00\x00\x00abc', 0)
after the patch, os.pwrite is <built-in function pwrite>
blocks recorded: [] close() returns: []
segment size: 0
```

1. **`cuts` makes one slice:** 5 bytes for the list, 5 for the record, 3 of data, 13 in all.
2. **`write` marshals it:**
   - `[`, then a count of 1, little-endian;
   - `s`, then a length of 3;
   - `abc`.

   `put` finds the 13 bytes it expected, so the size check passes.
3. **`put` calls `os.pwrite(self.fd, block, self.offset)`, which is now the stub.** It records the call,
   `(3, the block, 0)`, and returns 3, which is not 13.
4. **`put` raises `OSError` before recording a descriptor,** so `writer.blocks` stays empty and
   `close()` returns `[]`.
5. **The segment is 0 bytes long:** the real `pwrite` never ran.
6. **When the `with` block ends, `mock.patch` puts the real `os.pwrite` back.**

## The test, line by line

```python
from unittest import mock
```

`unittest.mock` is the standard library's module for test doubles.
- **A `MagicMock` accepts any call and returns what it is told to.** Here that is
  `return_value=3`.
- **It remembers how it was called:** `call_args`, `call_count`.

```python
    def test_a_short_write_raises_and_records_no_block(self):
        writer = self.writer("short")
```

**`self.writer` creates a new segment** and registers its deletion with `addCleanup`. The segment is
removed even if the test fails, as AGENTS.md requires.

```python
        with mock.patch("os.pwrite", return_value=3), self.assertRaisesRegex(OSError, "short write"):
            writer.write([b"abc"])  # a 13-byte block, of which the stub reports 3 bytes written
        self.assertEqual(writer.close(), [])
```

**`mock.patch("os.pwrite", ...)` replaces the attribute `pwrite` of the `os` module object** with a
`MagicMock` for the duration of the `with` block, then restores it.
- **This works because `dagrun/shm.py` looks `pwrite` up on `os` at each call.** `os.pwrite(...)`
  compiles to `LOAD_GLOBAL os` and then `LOAD_ATTR pwrite`, and `shm.os` is the same module object
  the test patched.
- **Had `dagrun/shm.py` imported the function itself,** with `from os import pwrite`, it would hold its
  own reference to the original function. Patching `os.pwrite` would not touch it, and the test would
  have to patch `dagrun.shm.pwrite` instead. The rule is to patch where the name is looked up.

**`self.assertRaisesRegex(OSError, "short write")`** passes only if the block raises an `OSError` whose
message matches. A different `OSError`, a failed `open` for instance, would not pass.

**`writer.close()` must return `[]`:** no descriptor was recorded for the block that failed. It also
closes the real descriptor, which the stub never touched.

## Seeded bugs

| Bug | Caught by |
| --- | --- |
| The check removed: `os.pwrite(...)` without comparing its result | the new test: no `OSError` |
| The descriptor recorded before the write and its check | the new test: `close()` returns one descriptor |

The first is the bug that survived in commit 79 (explanation 031).

## Why not a real short write

There were two other ways to make `pwrite` write short.
- **Fill `/dev/shm`.** It holds 3.9 GiB and shares RAM with everything else. Filling it would slow the
  whole host, and a test that failed halfway might leave it full. Explanation 030's runaway seeded bug
  did just that.
- **Lower `RLIMIT_FSIZE`.** A write that crosses the file-size limit is cut at the limit and returns
  the shorter count. The next write gets SIGXFSZ, which kills the process unless it is ignored. And
  the limit applies to the whole test process, every file it writes included, until it is raised
  again.

The stub tests exactly the writer's reaction to a short count, and nothing else changes.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm.BlockWriterTest.test_a_short_write_raises_and_records_no_block -v
python3 work/short_write_trace_5a07669.py
```

## How it fits the project

- **Every check in `BlockWriter.put` is now tested:**
  - the size check by the `str` record;
  - the short write by this stub;
  - the alignment by every reading test.
- **What a short write means for the engine.** In the engine, a short write means `/dev/shm` is full.
  - DESIGN.md's step 4 already plans for that: past the host-wide shared-memory budget, a map task
    writes one more run file to disk instead.
  - Milestone 3 builds those run files.

## A question to reason through

On a real short write, the first `pwrite` returns, say, 40,960 of 65,525 bytes, and `put` raises.
1. What is in the segment at that block's offset?
2. Suppose `put` retried the remaining bytes instead of raising. What would the retry most likely get
   on a full tmpfs?
3. Why is raising, and letting the coordinator fall back to a run file on disk, the better reaction?
