# Explanation 014: records in `/dev/shm` blocks, the start of milestone 2

**Commit explained:** `7abdb39` "Write records into /dev/shm blocks" (commit 38). It added
`dagrun/shm.py`, with `BlockWriter`, and `tests/test_shm.py`.

## The problem

Milestone 1 moved every result through a socket as a pickle ([004](004-ipc-frames.md)). For the word
count that was cheap: each worker sent back one `Counter` of about 480 KB ([011](011-word-count.md)).
A shuffle is different (DESIGN.md, steps 4 and 5). Every map task produces records for every reduce
task, and together those records are about as large as the input. Through a socket, each byte would be
copied into the kernel by the sender and out of it by the receiver, and twice more if it went through
the coordinator.

So milestone 2 has a map task write its records into a file in `/dev/shm`, a filesystem kept in RAM.
It sends only where they are: `(segment name, offset, length)`, a few dozen bytes. The reader will map
those pages into its own address space and read them in place, with no copy through a socket. This
commit is the writing half; the reader comes next.

## A concrete input, traced

`work/trace_writer_7abdb39.py` writes three records into a segment named like DESIGN.md's example,
`dagrun-<pid>-w1-s0p3a0` (worker 1, stage 0, partition 3, attempt 0), under
`strace -e trace=openat,pwrite64,close`:

```python
writer = BlockWriter(name)
for record in (b"/api/orders,503", b"x" * 65_520, b""):
    writer.write(record)
blocks = writer.close()
```

1. **`BlockWriter(name)`** creates the file. strace shows
   `openat(AT_FDCWD, "/dev/shm/dagrun-2382428-w1-s0p3a0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 3`.
   The writer starts with `offset` 0, no blocks and an empty `pending` buffer.
2. **`write(b"/api/orders,503")`**, 15 bytes. The check is 0 + 4 + 15 = 19 > 65,536: false, so the
   record joins the block. `pending` becomes `00 00 00 0f` (15 as four big-endian bytes) followed by
   the 15 bytes: 19 bytes in all.
3. **`write(b"x" * 65_520)`**. The check is 19 + 4 + 65,520 = 65,543 > 65,536: true, so `flush()`
   runs first:
   - It writes the pending 19 bytes at offset 0. strace shows
     `pwrite64(3, "\0\0\0\17/api/orders,503", 19, 0) = 19`, where `\17` is octal for 15.
   - It records the descriptor `(name, 0, 19)`.
   - It moves `offset` to 19 + (−19 mod 4,096) = 19 + 4,077 = **4,096**, the next multiple of 4,096.
   - It starts a new empty `pending`.

   Then the record goes in, behind `00 00 ff f0` (65,520): `pending` holds 65,524 bytes.
4. **`write(b"")`**. The check is 65,524 + 4 + 0 = 65,528 > 65,536: false. An empty record is
   legal: its header says length 0, and `pending` grows to 65,528 bytes.
5. **`close()`** flushes the last block. strace shows
   `pwrite64(3, "\0\0\377\360xxxx"..., 65528, 4096) = 65528`. The descriptor `(name, 4096, 65528)` is
   recorded, `offset` moves to 4,096 + 65,528 + 8 = 69,632, and the descriptor is closed. It returns
   `[(name, 0, 19), (name, 4096, 65528)]`.

The script then reads the file back:

- **Size:** 69,624 bytes, which is 4,096 + 65,528: a file ends where its last write ended.
- **Allocated:** 69,632 bytes, 17 pages: 1 for the first block, 16 for the second.
- **Bytes 0–18:** `00 00 00 0f 2f 61 70 69 ...`, the header and `/api/orders,503`.
- **Bytes 19–4,095:** all zero. They were never written, but the kernel allocated their page.
- **Bytes 4,096–4,099:** `00 00 ff f0`. The **last 4 bytes** are `00 00 00 00`, the empty record.

## The Python and Linux behind each line

### The module, `BLOCK` and `SHM`

- **`from dagrun.ipc import HEADER`.** This is the `struct.Struct("!I")` that frames every message
  ([004](004-ipc-frames.md)): `!` means network byte order, which is big-endian, and `I` an unsigned
  32-bit integer. Frames and blocks therefore share one record format, and a record must be shorter
  than 4 GiB.
- **`BLOCK = 64 * 1024`.** This is the block size DESIGN.md chose. It is large enough that one system
  call covers about 1,300 log rows of 46 bytes. It is small enough that a worker under a memory cap can
  map one block at a time.
- **`SHM = "/dev/shm"`.** A tmpfs, 3.9 GiB here. Its pages live in RAM or swap and appear as `Shmem` in
  `/proc/meminfo`. They count against no process's memory, and they stay after their writer exits, until
  someone deletes the file. Both facts shape the rest of the milestone: a host-wide budget, and deletion
  on every exit path.

### `__init__`

- **Four attributes in one tuple assignment.** `name`, `offset` (where the next block starts), `blocks`
  (the descriptors written so far) and `pending` (the block being filled).
- **`os.open`.** Unlike `open()`, it returns a raw file descriptor, a small int, with no Python buffer
  in between, and it takes the kernel's flags:
  - `O_WRONLY` opens the file for writing only.
  - `O_CREAT` creates it if it is missing.
  - `O_EXCL`, together with `O_CREAT`, fails with `EEXIST`, which Python raises as `FileExistsError`,
    if the name exists. The kernel checks and creates in one step, so two attempts racing for one name
    cannot both succeed, and no attempt overwrites another's output.
  - `0o600` lets only the owner read and write. The umask can remove bits from it but never add any.
- **`O_CLOEXEC` in the strace line.** Python added it to the flags itself: since Python 3.4 (PEP 446)
  new descriptors close when the process calls `exec`. A `fork` still copies them, and the workers are
  forked ([007](007-forked-workers.md)).

### `write`

- **The fit check.** `len(self.pending) + HEADER.size + len(record) > BLOCK` asks whether the record and
  its 4-byte header would overflow the block. If so, the current block is written first.
- **A record longer than `BLOCK`** arrives at an empty buffer, so the check calls `flush()`, which
  writes nothing, because nothing is pending. The record then fills a block of its own, longer than 64
  KiB, and the next `write` flushes it. The test's 131,072-byte record shows this.
- **Two appends instead of one.** `self.pending += HEADER.pack(len(record))` then `+= record`.
  - `+=` on a `bytearray` extends the same object in place.
  - Writing `+= HEADER.pack(n) + record` would first build a third object holding both, an extra copy
    of every record.
  - The buffer grows exactly while it is small, then by about an eighth each time it fills. Appending
    80,000 bytes 4 at a time took 65 reallocations here, so an append costs constant time on average.

### `flush`

- **`if not self.pending: return`.** An empty `bytearray` is false. This keeps empty blocks out of the
  list, so `close()` on a writer that never wrote returns `[]`.
- **`os.pwrite(fd, data, offset)`.** One system call writes at the given offset without moving the
  file's position, so the code never needs `lseek`. It returns how many bytes it wrote. On tmpfs,
  fewer than `length` means the filesystem filled up partway, and the code raises rather than leave a
  hole inside a block.
- **The descriptor.** `self.blocks.append((self.name, self.offset, length))`: the length counts the
  records and their headers, not the gap after them.
- **`self.offset += length + -length % mmap.ALLOCATIONGRANULARITY`.** Python's `%` takes the sign of
  the divisor, so `-19 % 4096` is 4,077, the distance to the next multiple of 4,096, and
  `-65528 % 4096` is 8. In C, `-19 % 4096` is −19.
- **Why multiples of 4,096.** `mmap(2)` maps whole pages, because each page-table entry points at one
  4,096-byte page of physical memory. An offset that is not a multiple of the page size fails with
  `EINVAL`. Python documents `mmap.ALLOCATIONGRANULARITY` as the unit for offsets. It equals
  `mmap.PAGESIZE` on Linux, 4,096 on this host, and is 65,536 on Windows.
- **The gap is never written.** When a block's last bytes land in a page, tmpfs allocates the whole
  page and zero-fills the rest. The gap therefore reads as zeros and costs the same memory as writing
  zeros would; skipping it saves only the copy. On the benchmark's 100 MiB of rows, the segment
  allocated 111,431,680 bytes for 111,386,721 bytes of records and headers, 0.04% more.
- **`self.pending = bytearray()`.** A new buffer for the next block. Reusing the old one would not
  keep its capacity: `del b[:]` and `b.clear()` both shrank a 65,536-byte `bytearray` to 1 byte here.

### `close`

`close()` writes the last block, closes the descriptor and returns the descriptors. Nothing calls it
for you yet. A task that fails between `__init__` and `close()` loses its last block, and its
descriptor stays open until the process exits. The segment itself stays in `/dev/shm` until someone
deletes it, which the milestone's cleanup will do.

## The tests

- **`read_records(name, offset, length)`** reads one block with `os.pread` and splits it into
  records. It is a plain file read, because the commit has no reader yet: the test checks what is in
  the file, not what a reader would make of it.
- **`writer(tag)`** creates a segment named `dagrun-<test pid>-test-<tag>` and registers
  `os.unlink` with `addCleanup` at once. Cleanups run even when the test fails. The name follows the
  engine's `dagrun-<pid>-...` pattern, so a startup sweep will be able to recognize leftovers from
  dead processes.
- **`test_blocks_hold_whole_records_and_start_where_mmap_can_map`** writes:
  - two records of 32,764 bytes, which with their headers fill a block exactly: length 65,536;
  - a 131,072-byte record, alone in a block of 131,076;
  - a 65,526-byte record that leaves 6 bytes free, too few for the 4-byte record `b"four"` and its
    header: a block of 65,530;
  - 4,000 short records, from 0 to 156 bytes.

  It checks that the records come back in order, and the first three block lengths. Then, for every
  block:
  - a block is longer than `BLOCK` only when it holds a single record;
  - the next block starts at a multiple of 4,096, less than 4,096 bytes after this one ends;
  - a block ended only because the next record did not fit.
- **`test_an_existing_segment_is_never_overwritten_and_no_records_make_no_blocks`**:
  - a second `BlockWriter` with the same name raises `FileExistsError`;
  - the first writer's record is still intact;
  - a writer that never wrote returns no blocks.

## Seeded bugs

All nine are caught:

| Seeded bug | Caught by |
| --- | --- |
| Blocks start right after each other, not at multiples of 4,096 | the alignment check |
| A block ends when the next record would fit exactly (`>=`) | the first block's length, 65,536 |
| The fit check forgets the 4-byte header | the 65,526-byte record's block, and the "longer only for one record" check |
| `pending` is never emptied after a write | only the 180 s timeout |
| `O_EXCL` replaced by `O_TRUNC` | the existing-name test |
| `close()` does not write the last block | both tests |
| An empty buffer still makes a block | the empty-writer check |
| The descriptor's length includes the gap | the records read back: the gap's zeros read as empty records |
| `os.write` at the file position instead of `pwrite` at the block's offset | the records read back |

**The buffer that was never emptied** shows why the milestone needs cleanup. Every write after the first
block rewrote the whole, still growing buffer. The segment grew quadratically until the mutation tool's
180 s timeout killed the test. A killed process runs no cleanup, so the test left a 1.37 GB file in
`/dev/shm`, a third of the RAM-backed filesystem, held until someone deleted it. I removed it, and the
mutation tool now deletes any `dagrun-*` segment that a run leaves behind. The engine will need the
same: deletion on every exit path, and a sweep at startup for what dead processes left.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm -v
strace -e trace=openat,pwrite64,close python3 work/trace_writer_7abdb39.py 2>&1 | grep -v "/usr/\|pycache"
ls /dev/shm          # no dagrun-* entries remain
```

To watch the memory a segment holds, compare `grep Shmem: /proc/meminfo` before and after
`python3 -c "import os; os.pwrite(os.open('/dev/shm/x', os.O_WRONLY | os.O_CREAT), bytes(100 << 20), 0)"`.
`Shmem` grows by about 100 MiB, and `rm /dev/shm/x` gives it back.

## How it fits the project

- **What it builds on.** It reuses the frame header of [004](004-ipc-frames.md), and its names follow
  DESIGN.md's `dagrun-<pid>-w<worker>-s<stage>p<partition>a<attempt>` pattern.
- **What comes next in milestone 2:**
  - a reader that maps one block;
  - `RLIMIT_AS` caps in workers;
  - deletion of segments on success, error and signals, and a sweep at startup;
  - the 100 MiB and 500 MiB transfer benchmark against `multiprocessing.Queue`.
- **Its perf record** times this writer on 100 MiB of access-log rows against C and against the
  fastest CPython loop.

## A question to reason through

The last 4 bytes of the traced segment are `00 00 00 00`, and so are the 4,077 bytes of the gap after
the first block. Suppose a descriptor carried only `(name, offset)` and a reader parsed records until
the next multiple of 4,096. What would it return for the first block? Why does the length in the
descriptor fix this, and could a different header format have fixed it instead?
