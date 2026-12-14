# Explanation 006: receiving into a reused buffer

**Commits explained:**
- `6946f85` "Receive frames into a reused buffer" (commit 11) changed `Receiver` in `dagrun/ipc.py`
  to keep one 256 KiB buffer and fill it with `recv_into`.
- `f2c97b8` "Record the perf of the reused receive buffer" (commit 12) let `bench/unix_limits.c` take
  a call size.

`Receiver` is unchanged since.

## The problem, seen through `strace`

Commit 8's `receive` began with `data = self.sock.recv(RECV_SIZE)`. The script
`work/recv_trace_6946f85.py` sends a 45-byte task frame and receives it 100 times, with the old or
the new `Receiver`. Under `strace`, the old one produces this for every receive:

```sh
git show 2b9419b:dagrun/ipc.py > work/ipc_old.py
strace -e trace=mmap,mremap,munmap,recvfrom python3 work/recv_trace_6946f85.py old .
```


```
mmap(NULL, 266240, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = 0x7baaf4e24000
recvfrom(4, "\0\0\0)\200\5\225\36\0\0\0..."..., 262144, 0, NULL, NULL) = 45
mremap(0x7baaf4e24000, 266240, 4096, MREMAP_MAYMOVE) = 0x7baaf4e24000
munmap(0x7baaf4e24000, 4096)            = 0
```

Over 100 receives it counted 100 `recvfrom`, 101 `mmap` of 266,240 bytes and 100 `mremap`. This
happened on five runs out of five. The new `Receiver` made the same 100 `recvfrom` calls, with two
`mmap` calls in the whole run and no `mremap`.

Each line has a cause:

1. **`mmap(NULL, 266240, ...)`** `sock.recv(262144)` must return a `bytes` object, so CPython
   allocates one big enough for the largest possible answer: 262,144 bytes, plus its 33-byte object
   header. glibc's `malloc` serves any request above its **mmap threshold** (128 KiB at start) with a
   fresh anonymous mapping from the kernel: 266,240 bytes, 65 pages.
2. **`recvfrom(..., 262144, ...) = 45`** The kernel copies the 45 bytes that arrived into that
   memory. Writing to a page of a fresh mapping for the first time causes a **page fault**, and the
   kernel zeroes a physical page for it.
3. **`mremap(..., 266240, 4096, ...)`** Only 45 bytes arrived, so CPython shrinks the object
   (`_PyBytes_Resize` calls `realloc`). For a mapped block, glibc shrinks the mapping in place to one
   page.
4. **`munmap(..., 4096)`** Once `self.pending += data` has copied the bytes, `data` is freed and the
   page goes back to the kernel.

glibc normally learns from this: when a program frees a mapped block larger than the threshold, it
raises the threshold to that size, and later requests come from the heap without a system call (see
`man mallopt`, `M_MMAP_THRESHOLD`). Here every block was shrunk to 4 KiB before being freed, so the
threshold never rose and every `recv` repeated all three calls.

Record 004 measured the same pattern in the benchmark: 20,873 system calls per 2,000 round trips at
`2b9419b`, against 8,874 for the raw floor.

## The fix, line by line

```python
def __init__(self, sock):
    self.sock = sock
    self.pending = bytearray()
    # Reused by every call; a new 256 KiB object per recv() cost an mmap, mremap and munmap.
    self.buffer = memoryview(bytearray(RECV_SIZE))

def receive(self):
    received = self.sock.recv_into(self.buffer)
    if not received:
        raise EOFError(f"socket closed with {len(self.pending)} bytes of a frame pending")
    self.pending += self.buffer[:received]
    ...  # the parsing loop of commit 8, unchanged
```

- **`bytearray(RECV_SIZE)`** is allocated once per `Receiver`, so its 256 KiB stay mapped for the
  `Receiver`'s whole life. CPython fills a new `bytearray(n)` with zeros, which touches every page:
  creating one takes 66 page faults on this host, about 0.1 ms (66 × 1.45 µs, an estimate). That matters for a worker that lives
  for only one task; [008](008-worker-benchmarks.md) measures it.
- **`memoryview(...)`** wraps the buffer, so `self.buffer[:received]` is a view of the first `received`
  bytes and not a copy. Slicing a `bytearray` directly would copy those bytes into a new
  `bytearray`, only for `+=` to copy them again.
- **`self.sock.recv_into(self.buffer)`** is one `recvfrom` system call that writes into memory that
  already exists. It returns the number of bytes written, an `int`, and 0 means the peer closed its
  end.
- **`self.pending += self.buffer[:received]`** copies the new bytes into `pending`, exactly as
  `pending += data` did. The number of copies in user space is unchanged. What disappeared is the
  allocation: three system calls and a page fault per `recv`.

## The cost moved into bytecode

Record 004 lists the specialized bytecode. `receive` now runs 85 instructions per message instead of
80, because `self.buffer` must be loaded and sliced. Its truth test became `TO_BOOL_INT`, which CPython
specializes because `recv_into` always returns an `int`. Five more instructions cost a few
nanoseconds in all. The work they replace cost far more: three memory-mapping system calls, a page
fault and zeroing a page.

## What it measured

On the quiet host (record 007), a round trip takes **15.2–15.3 µs, 1.7× faster** than the
26.5–26.6 µs of commit 8. The saving, about 11.2 µs per round trip, is about 5.6 µs for each of its
two `recv` calls: what the three calls, the fault and the zeroing cost together. The raw floor takes 10.1–10.5 µs (1.46–1.51× faster than ours), and C takes 3.88 µs.
With 2,000 round trips under `strace -f -c`, the system calls fell to 8,875 against 8,874 for the
floor. The 64 MiB message did not change (181.8–184.8 ms under load, 107.8–108.7 ms quiet), because
its cost is in writing 64 MiB into new memory several times ([005](005-round-trip-benchmarks.md)).

## The C program's call size (`f2c97b8`)

```c
static size_t call = 256 << 10;
...
if (argc > 2) call = strtoul(argv[2], NULL, 10);
```

The cap on each `read` and `write` changed from a compile-time `enum` constant to a variable, so a
second argument can set it: `work/unix_limits 0 67108864` keeps the default socket buffers (`0`) and
moves 64 MiB per call. The question was whether Python's 256 KiB `RECV_SIZE` slowed big transfers.
In C, 256 KiB calls and 64 MiB calls gave medians of 16.09 and 17.37 ms under load, within the run-to-run
spread, so the call size does not matter.

## Seeded bugs

Three bugs planted in the new lines were each caught: ignoring `received == 0`, so a closed socket
spins forever; appending `self.buffer[:received - 1]`, which loses a byte; and appending the whole
`self.buffer`, which adds 256 KiB of stale bytes.

## How to verify it yourself

```sh
python3 -m unittest tests.test_ipc -v
python3 -m bench.ipc
strace -f -c -e trace=mmap,mremap,munmap,recvfrom python3 -m bench.ipc
```

The last command shows `recvfrom` calls by the thousand, with few memory-mapping calls.

## How it fits the project

Every coordinator-to-worker socket has one `Receiver`, so the coordinator holds one 256 KiB buffer
per worker, and each worker holds one. A task costs about 15 µs of messaging, so the engine keeps
tasks large: a word-count map task reads megabytes and runs for tens of milliseconds, which makes the
message cost negligible (record 006).

## A question to reason through

How many `recv_into` calls does a `Receiver` need, at the fewest, to receive one framed 64 MiB
message? Record 003 counted 306 `recv` calls for that message. Why can the real number be higher?

**Answer, to check after trying:** the frame holds 4 header bytes, the pickle's opcodes and the 64 MiB
payload, a little over 256 × 256 KiB. So it needs at least **257** calls. The receiver calls
`recv_into` whenever any data is waiting. The sender writes into a socket buffer of only 212,992
bytes, so each call usually finds less than 256 KiB ready, and the count rises to about 300.
