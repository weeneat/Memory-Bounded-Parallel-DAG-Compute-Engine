# Explanation 035: sorted runs on disk

**Commit explained:** `7fc65ac` "Write and read sorted runs" (commit 89). It adds `dagrun/shuffle.py`,
33 lines, and `tests/test_shuffle.py`, four tests.

## What it is for

**Milestone 3 makes a worker survive more data than its memory cap holds.** DESIGN.md's step 3 says:
"When the buffer reaches 80% of its budget, the worker sorts it by key and writes one compressed run
per reduce partition to the spill directory." Step 5 merges the runs with `heapq.merge`.

**This commit builds the run itself:**
- **`write_run(path, records)`** writes a sorted list to a new file;
- **`read_run(path)`** gives the records back as a stream.

**The stream is the point.** A merge of 20 runs must not load 20 runs. It holds one block of each and
pulls the next block only when the last one runs out.

**Runs go to disk, not to `/dev/shm`.** On this host `/tmp` and `/dev/shm` are both tmpfs, held in RAM
(DESIGN.md, "Spill to real disk"). A spill that stays in RAM relieves nothing, so runs go under `work/`
on the ext4 root.

## A concrete input, traced

`work/runs_trace_7fc65ac.py` writes three sorted log rows and reads them back
(`work/runs-trace-7fc65ac.txt`):

```
lengths: [44, 41, 45] cuts: [(0, 3, 150)]
marshalled, 150 bytes: 5b 03 00 00 00 73 2c 00 00 00 32 30 32 36 2d ...
compressed, 93 bytes: 78 01 ... be d2 23 1d; adler32 of the marshalled bytes: bed2231d
write_run returned 97; the file's first 6 bytes: 5d 00 00 00 78 01; LENGTH.unpack: (93,); the rest is the compressed block: True
read_run returned generator and has opened nothing yet: 4 descriptors
first record: b'2026-12-07T10:00:01Z,GET,/api/orders,503,182' - now 5 descriptors
the rest: [b'2026-12-07T10:00:02Z,GET,/api/items,200,9', b'2026-12-07T10:00:03Z,POST,/api/orders,503,240']
again: FileExistsError File exists
```

The input is:

```python
[b"2026-12-07T10:00:01Z,GET,/api/orders,503,182",
 b"2026-12-07T10:00:02Z,GET,/api/items,200,9",
 b"2026-12-07T10:00:03Z,POST,/api/orders,503,240"]
```

### Writing

1. **`cuts` makes one slice, `(0, 3, 150)`.** The 150 bytes are made of:
   - 5 for the list: `[` and a 4-byte count;
   - 5 for each of the three records: `s` and a 4-byte length;
   - the records' 44 + 41 + 45 = 130 bytes.

   That is far under the 65,536-byte `BLOCK`, so all three fit (explanation 030).
2. **`marshal.dumps(records[0:3], 2)` makes the 150 bytes:**
   - `5b` is `[`;
   - `03 00 00 00` is the count 3, little-endian;
   - `73` is `s`;
   - `2c 00 00 00` is the first length, 44;
   - then `2026-…` follows.
3. **`zlib.compress(…, 1)` makes 93 bytes.**
   - **`78 01` is zlib's header:**
     - `0x78` means "deflate, with a 32 KiB window";
     - `0x01` says "fastest level", plus check bits chosen so that 0x7801 = 30,721 = 31 × 991 divides
       by 31.
   - **The deflate data follows.**
   - **The last 4 bytes, `be d2 23 1d`, are the Adler-32 checksum of the 150 input bytes,** big-endian.
     The trace computes `zlib.adler32` of the marshalled bytes and gets the same `bed2231d`.
     Decompression recomputes it, so a corrupted block raises instead of returning wrong records.
4. **`LENGTH.pack(93)` makes `5d 00 00 00`:** 93 is 0x5d, little-endian.
5. **The two `f.write` calls put 4 + 93 bytes into the file object's buffer, in user space.**
6. **`f.tell()` returns 97, the run's size.**
7. **Leaving `with` closes the file.** Closing flushes the buffer to the kernel in one `write` call.

### Reading

1. **`read_run(path)` returns a generator and runs none of its body.**
   - Nothing is opened yet.
   - `os.listdir("/proc/<pid>/fd")` sees four descriptors: 0, 1 and 2, plus the one it opened itself to
     list the directory.
2. **`next(stream)` runs the body up to its first `yield`.**
   - It opens the file.
   - `f.read(4)` fills the reader's 128 KiB buffer in one `read` call, which returns all 97 bytes.
     It hands back the first 4, and `unpack` gives 93.
   - `f.read(93)` takes the rest from the buffer.
   - `zlib.decompress` gives back the 150 bytes, and `marshal.loads` makes the list of three.
   - `yield from` hands out the first record.

   Five descriptors now: the run's own is open.
3. **`list(stream)` takes the other two records.**
   - Then `f.read(4)` meets the end of the file and returns `b""`, which is false, so the loop ends.
   - `with` closes the file, and the generator finishes.
4. **Writing to the same path again raises `FileExistsError`.**

## The system calls

`strace -o work/runs-strace-7fc65ac.raw python3 work/runs_trace_7fc65ac.py` records every call. Failing
`stat` calls on missing `/mark-…` paths bracket each step (`work/runs-strace-7fc65ac.txt`). Memory
calls are left out here.

**`write_run`:**

```
openat(AT_FDCWD, "work/runs-trace-2527257/run", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666) = 3
fstat(3, {st_mode=S_IFREG|0664, st_size=0, ...}) = 0
lseek(3, 0, SEEK_CUR)                   = 0
lseek(3, 0, SEEK_CUR)                   = 0
write(3, "]\0\0\0x\1\213ff``(\326\1\22F\6Ff\272\206F\272\6\346!\206\6V\6@d"..., 97) = 97
close(3)                                = 0
```

**What each flag of `openat` means:**
- **`O_CREAT|O_EXCL` comes from mode `"x"`.** The kernel creates the file only if no file of that name
  exists, and it checks and creates in one step.
  - Two processes cannot both succeed.
  - No check made in Python first could promise that.
- **`O_CLOEXEC`:** Python opens every descriptor non-inheritable (PEP 446). A program that a worker
  `exec`s never inherits it.
- **`0666` is Python's default mode.** The kernel removes the bits in the umask, here `002`, so the file
  gets `0664`, as `fstat` shows.

**The other calls:**
- **`fstat`:** `open` uses it to refuse a directory and to read the block size.
- **The first `lseek`:** opening asks for the starting position. The `open` in `read_run` makes the same
  call.
- **The second `lseek`:** `f.tell()`. Its answer, 0, plus the 97 bytes still buffered, gives 97, without
  a flush.
- **One `write` for the two `f.write` calls,** at `close`.

There is no `ioctl` asking whether the file is a terminal. `fstat` showed a regular file, so Python 3.14
skips that question.

**`read_run`:**

```
openat(AT_FDCWD, "work/runs-trace-2527257/run", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0664, st_size=97, ...}) = 0
lseek(3, 0, SEEK_CUR)                   = 0
read(3, "]\0\0\0x\1\213ff``(\326\1\22F\6Ff\272\206F\272\6\346!\206\6V\6@d"..., 131072) = 97
  … the second listing of /proc/<pid>/fd, on descriptor 4 …
read(3, "", 131072)                     = 0
close(3)                                = 0
```

**The reader asks for 131,072 bytes at a time.** In Python 3.14, `open` buffers a binary file in chunks
of `max(min(block size, 8 MiB), io.DEFAULT_BUFFER_SIZE)`, and `DEFAULT_BUFFER_SIZE` is now 128 KiB.
- **ext4's block size here is 4 KiB,** so the buffer is 128 KiB. One `read` covers about 11 compressed
  blocks of log rows.
- **Pythons before 3.14 use the block size itself, 4 KiB here.** They would make several `read` calls
  for each block.

**Nothing here calls `fsync`.**
- **The data reaches the page cache.** The kernel writes it back to the drive later: after 30 s
  (`vm.dirty_expire_centisecs` is 3000) or when dirty pages pass 10% of memory.
- **A run that is merged and deleted within that time may never reach the drive.** ext4 delays choosing
  its blocks until writeback.
- **That is what spill files want.** They are scratch: if the host crashes, the job reruns, so paying
  for durability would buy nothing.

## The module, line by line

```python
"""The shuffle's disk side: sorted runs that a worker spills when its buffer fills, read back as streams.
...
"""
```

**`dagrun/shuffle.py` is the module the brief names for the shuffle:** "hash partitioner, spill-to-disk
buffer, k-way merge sort". Runs come first because the buffer and the merge both use them.

```python
import marshal
import struct
import zlib

from dagrun.shm import VERSION, cuts
```

**A run's blocks are the same lists as the shared-memory blocks** (explanations 029–031):
- `VERSION` is marshal's format 2, with no back-references;
- `cuts` gives the slices that fill each block.

Reusing them means one framing for both transports. Its speed was measured in records 016–018.

```python
LENGTH = struct.Struct("<I")  # the compressed size of the block that follows
LEVEL = 1  # zlib's fastest level, since a run is written once and read once
```

**`struct.Struct` compiles a format once.**
- `<` means little-endian, with no padding.
- `I` is an unsigned 4-byte integer.
- `LENGTH.pack(93)` gives `b"]\0\0\0"`; `LENGTH.unpack` gives back a 1-tuple; `LENGTH.size` is 4.

A compiled `Struct` skips parsing the format string on each call.

**Why a length before each block?** zlib's stream does carry its own end, but `zlib.decompress` wants
one whole stream in one argument. The length lets `read_run` read exactly one block's bytes.

**Why level 1?** Record 020 measured it against the alternatives:

| Level | Write time | Size |
| --- | --- | --- |
| 1 | 665–670 ms | 20.1 MB |
| 6, the default | 1,772–1,867 ms | 16.2 MB |

That is for 100 MiB of sorted rows.

```python
def write_run(path, records):
    """Write records, already sorted, to a new run file at path, and return the file's size."""
    with open(path, "xb") as f:  # "x" refuses an existing file, so one attempt never overwrites another's
```

**`"x"` is exclusive creation, `"b"` binary.**
- **The engine will name each run after its task attempt,** as DESIGN.md names segments
  (`dagrun-7-w1-s0p3a0`).
- **A name that already exists is therefore a bug,** or a retry reusing a name. Either way, failing
  loudly beats overwriting the run that a finished attempt reported.

**`with` closes the file even if `marshal` or `zlib` raises.** The half-written run is left for its
owner to delete. When a worker dies, the coordinator deletes the spill files it owned (DESIGN.md step 7,
milestone 5).

```python
        for start, end, _ in cuts(records):
            block = zlib.compress(marshal.dumps(records[start:end], VERSION), LEVEL)
```

**Each slice becomes one marshalled list of at most 64 KiB, or one record alone if it is longer**
(explanation 030). **Each block is compressed on its own.**
- **Memory.** The reader holds one block, never the whole run.
- **Errors.** A damaged block fails its own checksum.

The cost: every block starts with an empty compression window. For log rows that costs 1%:
- the whole list in one call: 19,871,905 bytes;
- block by block: 20,079,194 bytes.

```python
            f.write(LENGTH.pack(len(block)))
            f.write(block)
        return f.tell()
```

**Two `write` calls on the buffered file, not one on `header + block`.** Concatenating would copy each
block once more in Python. The buffer joins them anyway.

**`f.tell()` is the position after the last byte:** the run's size, which the spill counters will
report.

**The `return` sits inside `with`.**
- The value is computed first.
- Then `with` closes the file, flushing the buffer.
- If that flush fails, say with `ENOSPC` on a full disk, the exception replaces the return. The caller
  never gets a size for a run that is not all there.

```python
def read_run(path):
    """Yield the records of the run at path in order, decompressing one block at a time."""
    with open(path, "rb") as f:
```

**A `yield` makes this a generator function.**
- Calling it only creates a generator object.
- Each `next()` runs the body to the next `yield` and freezes its frame there, open file included.

**A `with` inside a generator closes the file when the generator ends,** either way:
- **It runs out normally.**
- **It is closed early.** `generator.close()`, which the garbage collector also calls, raises
  `GeneratorExit` at the paused `yield`. That unwinds through `with`.

So a merge that stops early still closes its runs.

```python
        while header := f.read(LENGTH.size):
```

**The `:=` operator (Python 3.8+) assigns and gives back the value,** so one line both reads the header
and tests it.

**At the end of the file, `f.read` returns `b""`, which is false.** In bytecode:

```
  31    L3:     LOAD_FAST_BORROW         1 (f)
                LOAD_ATTR                3 (read + NULL|self)
                LOAD_GLOBAL              4 (LENGTH)
                LOAD_ATTR                6 (size)
                CALL                     1
                COPY                     1
                STORE_FAST               2 (header)
                TO_BOOL
                POP_JUMP_IF_FALSE       91 (to L10)
```

`COPY 1` duplicates the bytes read. One copy goes into `header` and the other is tested.

```python
            (length,) = LENGTH.unpack(header)
            yield from marshal.loads(zlib.decompress(f.read(length)))
```

**`unpack` returns a tuple, even for one value.** `(length,) =` unpacks it. Unpacking also checks that
the tuple holds exactly one value.

**`f.read(length)` takes exactly one compressed block,** usually from the buffer.
- `zlib.decompress` checks the block's Adler-32.
- `marshal.loads` makes the list.

**`yield from` hands out the list's records one at a time.** In bytecode:

```
  33            …
                GET_YIELD_FROM_ITER
                LOAD_CONST               2 (None)
        L6:     SEND                     3 (to L9)
        L7:     YIELD_VALUE              1
        L8:     RESUME                   2
                JUMP_BACKWARD_NO_INTERRUPT 5 (to L6)
        L9:     END_SEND
                POP_TOP
                JUMP_BACKWARD          129 (to L3)
```

**The loop from `L6` to `L8` runs once per record.**
1. `SEND` takes the next record from the list's iterator.
2. `YIELD_VALUE` pauses the generator and gives the record to the consumer's `for`.
3. `RESUME` picks up from there at the next request.

**When the iterator is empty, `SEND` jumps to `END_SEND`.** The list is dropped and the loop reads the
next header.

**Record 020 measured the cost.**
- These four instructions, the consumer's loop and the file's reads come to 17–19 ms for 2,176,388
  rows.
- That is 8–9 ns a row, against 193 ms for zlib.

The full listing is in `work/dis-read-run-7fc65ac.txt`.

## What a reader holds

**The second test reads 200,000 records of 20 bytes back from a run.** They make 77 blocks of 2,621
records each. `tracemalloc` saw a peak of 357,724 bytes, in `work/runs-test-numbers-7fc65ac.txt`.

| Held at the peak, at the end of one `marshal.loads` | Bytes |
| --- | --- |
| The reader's buffer, from `PyMem_Malloc` | 131,072 |
| One decompressed block: 2,621 × 25 + 5 bytes, plus a 33-byte header | 65,563 |
| One list of 2,621 pointers | about 21,000 |
| Its 2,621 records, 53 bytes each by `sys.getsizeof` | 138,913 |
| **Sum** | **about 356,600** |

That leaves about 1,100 bytes for everything else.
- **The compressed block is gone by then.** It is the argument of `zlib.decompress` only, and is freed
  as soon as that returns.
- **The run's records would take 12.2 MB as objects,** and the reader never holds more than one
  block's.

## The tests, line by line

```python
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "run")
```

**Each test gets a new directory, and `addCleanup` removes it,** with every run in it, even when the
test fails (AGENTS.md). Here it is under `/tmp`, which is tmpfs, but these runs are small.

```python
    def test_a_run_reads_back_its_records_in_order_and_is_compressed(self):
        records = sorted(b"2026-12-07T10:%02d:%02dZ,GET,/api/items/%d" % (i % 60, i % 37, i % 101)
                         for i in range(20_000)) + [b"z" * (2 * BLOCK)]  # and one longer than a block
        size = write_run(self.path, records)
        self.assertEqual(size, os.path.getsize(self.path))
        self.assertLess(size, sum(map(len, records)) / 4)
        self.assertEqual(list(read_run(self.path)), records)
```

**The input:**
- 20,000 sorted log-like rows;
- one 131,072-byte record of `z`, which sorts last and takes a block of its own.

That is 889,288 bytes in 15 blocks. The run is 77,864 bytes, 11.4× smaller.

**The checks:**
- the returned size is the file's size;
- the run is at least 4× smaller;
- every record comes back in order, the long one included.

```python
    def test_reading_holds_one_block_of_records_at_a_time(self):
        write_run(self.path, [b"%020d" % i for i in range(200_000)])  # about 11 MB as bytes objects
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(sum(1 for _ in read_run(self.path)), 200_000)
        self.assertLess(tracemalloc.get_traced_memory()[1], 1 << 20)
```

**`tracemalloc` counts every allocation Python's allocators make** from `start()` on.
- **Its second value is the peak.**
- **`sum(1 for _ in …)` counts the records** and drops each one as it goes.
- **The bound is 1 MiB, 2.9× the measured 357,724 bytes.**
- **A reader that held the whole run would need 10.6 MB for the records alone,** and fail.

`addCleanup(tracemalloc.stop)` stops tracing even when an assertion fails, because tracing slows every
later allocation.

```python
    def test_a_run_is_never_overwritten_and_no_records_make_an_empty_one(self):
        self.assertEqual(write_run(self.path, []), 0)
        with self.assertRaises(FileExistsError):
            write_run(self.path, [b"other"])
        self.assertEqual(list(read_run(self.path)), [])
```

**An empty list makes an empty file,** because `cuts([])` yields nothing.

**The second write must fail, and the first run must still read back as empty.** With mode `"w"`, it
would read `[b"other"]`.

```python
    def test_a_truncated_run_raises_rather_than_ending_early(self):
        write_run(self.path, [b"%d" % i for i in range(10_000)])
        os.truncate(self.path, os.path.getsize(self.path) - 1)
        with self.assertRaises(zlib.error):
            list(read_run(self.path))
```

**`os.truncate` cuts the 22,859-byte run by one byte.** The last block then lacks the last byte of its
checksum. `f.read(length)` returns one byte too few, and `zlib.decompress` raises
`zlib.error: Error -5 while decompressing data: incomplete or truncated stream`.

## Seeded bugs

Each was put into `dagrun/shuffle.py` alone, and the whole suite run against it:

| Bug | Caught by |
| --- | --- |
| Blocks not compressed | test 1 (size) and test 2 (`zlib.decompress` fails) |
| No length written before each block | tests 1 and 2 |
| Mode `"wb"` instead of `"xb"` | test 3 |
| Every block read and held before the first record is handed out | test 2 |
| `zlib.error` swallowed, ending the run early | test 4 |
| A size of 0 returned | test 1 |

All six are caught.

A seventh seeded bug was meant to read the whole run first too, but it was built badly. It made each
block read the run again, so it recursed without end, and every reading test failed on it.

## What `read_run` does not notice

The trace also cuts a two-block run three ways:

```
two blocks: [(0, 1260), (1260, 2000)] size 5242
truncated 1 byte short: zlib.error: Error -5 while decompressing data: incomplete or truncated stream
truncated at the block boundary: 1260 records, no error
truncated 2 bytes into the second header: struct.error: unpack requires a buffer of 4 bytes
```

**A run cut exactly at a block boundary reads as a shorter, valid run.** Nothing in the file says how
many blocks it should have. Test 4's name holds only for cuts inside a block.

**How could this happen?** Only if something reads a run that its writer never finished, such as a
worker killed during `write_run`.
- **The engine's protocol avoids that.** The coordinator commits only attempts that finished (DESIGN.md
  step 4), so a reduce task reads only finished runs.
- **But losing records without an error is the worst failure a compute engine can have.** The next code
  commit ends each run with a zero length, so that every cut raises.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle -v
python3 work/runs_trace_7fc65ac.py
strace -o work/run.strace python3 work/runs_trace_7fc65ac.py; grep -A6 'mark-write_run"' work/run.strace
```

## How it fits the project

| Piece | Where it is explained |
| --- | --- |
| The block format | marshal format 2 lists: explanation 029 |
| The cutting | `cuts`: explanation 030 |
| The rule that each call ends its blocks | explanation 031 |
| The disk | `work/` on ext4: DESIGN.md |

**Record 020 measured the runs:**
- writing 100 MiB of sorted rows takes 665–670 ms, and reading them back 262–264 ms;
- zlib is 71–74% of both;
- sorting more than doubles the framing, because each row's object stays where it was made.

**Next:**
1. The end marker.
2. The spill buffer that sorts and calls `write_run` at 80% of its budget.
3. The merge.

## A question to reason through

A reduce task merges three runs with `heapq.merge(read_run(a), read_run(b), read_run(c))`. Each holds
200,000 records of 20 bytes, like test 2's.
1. How many blocks does the merge hold at once, and about how many bytes? Use the table in "What a
   reader holds".
2. The consumer stops after ten records and drops the merge. When do the three files close, and which
   line of `read_run` makes them close?
3. The engine buffers 80% of a 128 MiB budget before it spills. Reading the 20 runs of a 2 GiB input
   at once costs about 20 × 357 KB. Why is that small enough, and what number would grow with the
   input instead?
