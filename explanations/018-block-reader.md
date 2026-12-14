# Explanation 018: reading one block by mapping only its pages

**Commit explained:** `0f3739a` "Read one block by mapping only its pages" (commit 47). It added
`read_block` to `dagrun/shm.py`, bound `UNPACK` and `HEAD` beside `PACK`, and added a test to
`tests/test_shm.py`.

## The problem

[014](014-block-writer.md) wrote records into blocks and handed out `(name, offset, length)`
descriptors. A reduce task receives such descriptors and needs the records back. DESIGN.md sets two
constraints, both measured while it was written:

- **Map a window, not the segment.** A worker runs under a memory cap (`RLIMIT_AS`, coming soon), and
  mapping a whole 256 MiB segment failed under a 128 MiB cap. Mapping a 64 KiB window of it worked.
- **A failure must delete nothing.** `multiprocessing.shared_memory.SharedMemory` maps the whole
  segment, and when that fails, its error path unlinks the segment for every process.

## The code

```python
PACK, UNPACK, HEAD = HEADER.pack, HEADER.unpack_from, HEADER.size
FIT = BLOCK - HEAD  # a record fits if the block then holds at most FIT bytes


def read_block(block):
    name, offset, length = block
    fd = os.open(os.path.join(SHM, name), os.O_RDONLY)
    try:
        window = mmap.mmap(fd, length, prot=mmap.PROT_READ, offset=offset)
    finally:
        os.close(fd)  # the mapping keeps its pages reachable without the descriptor
    with window:  # slicing copies each record out, so none keeps the mapping open after the return
        records, pos = [], 0
        while pos < length:
            (size,) = UNPACK(window, pos)
            pos += HEAD
            records.append(window[pos:pos + size])
            pos += size
        return records
```

## A concrete input, traced

`work/trace_reader_0f3739a.py` writes [014](014-block-writer.md)'s three records again. That gives
blocks `(name, 0, 19)` and `(name, 4096, 65528)`, which it reads back under
`strace -e trace=openat,mmap,munmap,close`.

**The second block**, `read_block((name, 4096, 65528))`:

1. **`os.open(path, os.O_RDONLY)`.** strace shows
   `openat(AT_FDCWD, "/dev/shm/dagrun-2384865-w1-s0p3a0", O_RDONLY|O_CLOEXEC) = 3`.
2. **`mmap.mmap(3, 65528, prot=PROT_READ, offset=4096)`.** strace shows
   `mmap(NULL, 65528, PROT_READ, MAP_SHARED, 3, 0x1000) = 0x74644ae8b000`:
   - `NULL` lets the kernel choose the address;
   - `MAP_SHARED`, Python's default, makes the mapping show the segment's own pages, not a private
     copy of them;
   - `0x1000` is the offset, 4,096.
3. **`/proc/self/maps` while mapped** has one line for it:
   `74644ae8b000-74644ae9b000 r--s 00001000 00:1d 10083 /dev/shm/dagrun-2384865-w1-s0p3a0`.
   - The range is 0x10000 bytes, 65,536: the kernel maps whole pages, so 65,528 rounds up to 16
     pages.
   - `r--s` means readable, not writable, not executable, and shared.
   - `00001000` is the file offset. `00:1d` and `10083` are the tmpfs device and the file's inode.
   - No other part of the segment is mapped.
4. **`os.close(fd)`** runs at once, in the `finally`: `close(3) = 0`.
5. **The loop.**
   - `UNPACK(window, 0)` reads `00 00 ff f0` and returns the tuple `(65520,)`. The unpacking assignment
     takes `size` = 65,520.
   - `pos` becomes 4, and `window[4:65524]` copies the 65,520 `x` bytes into a new `bytes` object.
   - `pos` becomes 65,524. The next header, `00 00 00 00`, gives `size` 0 and the record `b""`.
   - `pos` becomes 65,528, equal to `length`, so the loop ends.
6. **Leaving `with window:`** unmaps it: strace shows `close(4) = 0` and then
   `munmap(0x74644ae8b000, 65528) = 0`. The function returns `[b"xxxx...", b""]`.

**The first block** goes the same way. It maps 19 bytes at offset 0 (one page) and returns
`[b"/api/orders,503"]`.

**All of one call's system calls.** `work/one_read_0f3739a.py` calls `read_block` once between two
markers, and an unfiltered `strace` shows seven calls between them, besides the markers' own writes:

```
openat(AT_FDCWD, "/dev/shm/dagrun-2384882-oneread", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0600, st_size=19, ...}) = 0
fcntl(3, F_DUPFD_CLOEXEC, 0)            = 4
mmap(NULL, 19, PROT_READ, MAP_SHARED, 3, 0) = 0x7ac3c2000000
close(3)                                = 0
close(4)                                = 0
munmap(0x7ac3c2000000, 19)              = 0
```

- **`fstat`** is CPython's `mmap` checking the window against the file's size.
- **`fcntl(3, F_DUPFD_CLOEXEC)`** is CPython's `mmap` duplicating the descriptor. It keeps the copy,
  descriptor 4, so that `size()` and `resize()` work later, and closes it when the mapping closes.

So the code's comment is true of *our* descriptor. The mapping needs no descriptor, but the `mmap`
object holds one while it is open. Since Python 3.13, `mmap.mmap(..., trackfd=False)` skips the
duplicate: two system calls fewer per block, and then `size()` fails with `EBADF`. Whether that is
worth it is for the reader's perf record to measure.

## The Python and Linux behind each line

- **`UNPACK, HEAD`** follow [017](017-bound-pack.md)'s rule. `HEADER.unpack_from` and `HEADER.size`
  inside the loop would be looked up again for every record, because `HEADER` is imported. Bound once,
  they are read with `LOAD_GLOBAL_MODULE`.
- **`os.O_RDONLY`.** The reader never needs to write. Together with `PROT_READ`, a bug in a reader
  cannot change another worker's output: assigning into the mapping raises
  `TypeError: mmap can't modify a readonly memory map.`
- **The offset must be a multiple of 4,096,** which the writer guarantees. Offset 100 fails with
  `OSError: [Errno 22] Invalid argument`.
- **The window must lie inside the file.** A window that runs past the end raises
  `ValueError: mmap length is greater than file size`; that is what the `fstat` checks. The length
  need not be a multiple of 4,096. The kernel maps the whole last page, but the `mmap` object stops at
  `length`: reading `window[length]` raises `IndexError: mmap index out of range`.
- **`finally: os.close(fd)`** closes our descriptor whether `mmap` succeeded or not. When it fails,
  the exception propagates and nothing is deleted. Under a cap, that is milestone 2's "a capped reader
  that cannot map a segment leaves it intact"; the caps commit will test it.
- **The mapping refers to the open file itself,** not to its name. So it keeps working if the name is
  unlinked meanwhile, as DESIGN.md notes ("Linux keeps an unlinked file readable by anyone who already
  opened it").
- **`with window:`** unmaps at the end of the block, even on an exception. CPython would also unmap
  when the last reference goes, but the `with` makes the moment explicit.
- **`window[pos:pos + size]`** returns `bytes`, a copy. A `memoryview` would avoid the copy but pin
  the mapping: with one alive, `window.close()` raises
  `BufferError: cannot close exported pointers exist`. That is the fourth seeded bug below.
- **Page faults.** `mmap` sets up the mapping but loads no page. The first access to each page
  faults, and the kernel finds the page already in memory, since tmpfs keeps it there, and maps it.
  A full block takes 16 such minor faults. `mmap.MAP_POPULATE` would take them all inside `mmap`
  instead, which the perf record can measure.

## The test

`test_read_block_returns_one_blocks_records_and_leaves_nothing_open_or_mapped`:

- **The records.** A 131,072-byte record, an empty one, 3,000 short records (`b"%d," % i * (i % 30)`)
  and a final empty record, so that a block ends with an empty record.
- **Agreement with the file.** `read_block(block)` must equal [014](014-block-writer.md)'s
  `read_records(*block)`, which parses the same bytes read with `os.pread`. The blocks together must
  give back the records in order.
- **Nothing left behind.** It counts the entries in `/proc/self/fd` before and after, so a leaked
  descriptor fails the test. It checks that `/proc/self/maps` no longer mentions the segment.

## Seeded bugs

All five are caught:

| Seeded bug | Caught by |
| --- | --- |
| `os.close(fd)` removed | the descriptor count |
| Map from the segment's start instead of `offset` | the records: every block reads as the first |
| Keep the header in each record | the records |
| Return `memoryview`s of the mapping | `BufferError` when the `with` closes the mapping |
| `while pos + HEAD < length`: drops a block's last record if it is empty | only after the test's records ended with `b""` |

The last one survived the first version of the test, in which no block ended with an empty record.
Ending the records with `b""` catches it.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm -v
strace -e trace=openat,mmap,munmap,close python3 work/trace_reader_0f3739a.py 2>&1 | grep -A3 "dagrun.*RDONLY"
strace python3 work/one_read_0f3739a.py 2>&1 | sed -n '/=== start/,/=== end/p'   # all seven calls
ls /dev/shm          # no dagrun-* entries afterwards
```

## How it fits the project

- **The two halves of the shared-memory path now exist.** A writer packs records into page-aligned
  blocks ([014](014-block-writer.md), [017](017-bound-pack.md)), and a reader maps exactly one block.
- **Next:** benchmark the reader against C and the fastest CPython. Then the memory caps, whose tests
  will show a capped reader mapping a block of a segment larger than its cap, and failing without
  deleting anything.
- **Milestone 2's evidence** asks for 100 MiB and 500 MiB transfers against `multiprocessing.Queue`;
  writer and reader together make the first side of that comparison.

## A question to reason through

`read_block` closes its descriptor right after `mmap`, yet strace shows a second `close` just before
`munmap`. Where does that descriptor come from? What would `trackfd=False` change in the seven system
calls, and in what the test's descriptor count measures while a block is mapped? Why does the test's
count still pass either way?
