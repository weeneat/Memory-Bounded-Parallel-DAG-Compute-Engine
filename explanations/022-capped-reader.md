# Explanation 022: a capped reader that cannot map a block

**Commit explained:** `3100771` "Test that a capped reader leaves a segment it cannot map whole"
(commit 56). It changed only `tests/test_workers.py`.

## What it is for

DESIGN.md's second milestone lists the check "a capped reader that cannot map a segment leaves it
intact". Two things must hold:

- A worker under a memory cap that cannot map a block must fail that one task, as a report the
  coordinator can act on.
- The failure must not damage or delete the segment. The coordinator owns the segment, and another
  reader, or a retry with more room, may still need it.

`read_block` ([018](018-block-reader.md)) already behaved this way, so this commit only adds the test
that proves it. It also proves the reason `read_block` maps one block and not the whole segment: a
capped worker can read a small block of a segment that is larger than its cap.

## A concrete input, traced

`work/trace_capped_reader_3100771.py` runs the test's steps with output
(`work/trace-capped-reader-3100771.txt`):

```
big: ('dagrun-2427460-test-capped-reader', 0, 33554436) small: ('dagrun-2427460-test-capped-reader', 33558528, 9) segment bytes: 33558537
coordinator VmSize 26,615,808; cap 43,393,024
(0, True, [b'small'])
(1, False) OSError: [Errno 12] Cannot allocate memory
segment still there: True 33558537
coordinator reads big back: True
```

### The segment

The coordinator writes two records through `BlockWriter` ([014](014-block-writer.md)):

1. **The 32 MiB record gets a block of its own.** It is longer than `FIT`, the room in a block, so
   `write()` finds nothing pending to flush and appends it whole: 4 bytes of length and 33,554,432
   bytes of `x`.
2. **The 5-byte record does not fit after it.** So `write()` first flushes the big block:
   - one `pwrite` of 33,554,436 bytes at offset 0, and the descriptor
     `(name, 0, 33554436)`;
   - the next offset rounds up to a multiple of 4,096 so that `mmap` can start there:
     33,554,436 + (−33,554,436 mod 4,096) = 33,554,436 + 4,092 = **33,558,528**, which is
     32 MiB + 4 KiB, or `0x2001000`.
3. **`close()` writes the small block** at 33,558,528: 4 + 5 = 9 bytes. The file ends at 33,558,537
   bytes, as `segment bytes` shows.

### The worker

The coordinator measures its address space (26,615,808 bytes) and starts `read_block` as a worker
capped 16 MiB above it, at 43,393,024 bytes. Under `strace -ff`, the worker made these calls once it
had set the cap (`work/trace-capped-reader-strace-3100771.txt`, from a second run, so the pids and
addresses differ):

```
prlimit64(0, RLIMIT_AS, {rlim_cur=42376*1024, rlim_max=42376*1024}, NULL) = 0
mmap(NULL, 266240, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = 0x718c6dfbf000
openat(AT_FDCWD, "/dev/shm/dagrun-2427533-test-capped-reader", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0600, st_size=33558537, ...}) = 0
fcntl(3, F_DUPFD_CLOEXEC, 0)            = 5
mmap(NULL, 9, PROT_READ, MAP_SHARED, 3, 0x2001000) = 0x718c6eed6000
close(3)                                = 0
close(5)                                = 0
munmap(0x718c6eed6000, 9)               = 0
openat(AT_FDCWD, "/dev/shm/dagrun-2427533-test-capped-reader", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0600, st_size=33558537, ...}) = 0
fcntl(3, F_DUPFD_CLOEXEC, 0)            = 5
mmap(NULL, 33554436, PROT_READ, MAP_SHARED, 3, 0) = -1 ENOMEM (Cannot allocate memory)
close(5)                                = 0
close(3)                                = 0
```

1. **The cap and the `Receiver`.** `prlimit64` sets the cap, and `serve()` maps its 256 KiB receive
   buffer under it ([021](021-worker-cap.md)).
2. **Task 0, the small block: one page, under the cap.**
   - `read_block` opens the segment read-only (fd 3).
   - CPython's `mmap.mmap` checks the file's size with `fstat`, keeps a duplicate descriptor (fd 5,
     with fd 4 the worker's socket) and maps 9 bytes at `0x2001000`. The kernel maps whole pages,
     so the worker's address space grows by one page, 4 KiB.
   - `read_block`'s `finally` closes fd 3. Leaving the `with` block closes the mapping, which closes
     fd 5 and unmaps the page.
   - The reply is `(0, True, [b'small'])`.
3. **Task 1, the big block: 8,193 pages, past the cap.**
   - The same open, `fstat` and duplicate.
   - Then `mmap` of 33,554,436 bytes, which is 8,193 pages. The worker has 16 MiB of room, 4,096
     pages, less the 65 pages of its buffer. The kernel refuses with `ENOMEM`.
     - **Before the kernel creates a mapping, it checks the limit.** The new pages plus the pages
       the process already has, its `VmSize`, must stay within `RLIMIT_AS`. In the kernel's source
       this check is `may_expand_vm()`.
     - **The kernel refuses before it changes anything,** so no page of the file is touched.
   - **CPython cleans up and raises.** It frees the half-made `mmap` object, whose deallocator
     closes fd 5, and raises `OSError` from `errno`. `read_block`'s `finally` closes fd 3.
   - **The worker leaks nothing.** Both descriptors are closed, and nothing was mapped.
   - **`serve()` reports the failure.** Its `except Exception:` catches the `OSError` and sends
     `(1, False, traceback)`.
     - To print the traceback's source lines, `traceback` then opens `dagrun/workers.py` and
       `dagrun/shm.py`. Those are the next `openat` calls in the full trace.
4. **The segment is untouched.**
   - The worker opened it read-only and mapped it with `PROT_READ`, so it could not write to it.
   - Nothing in `read_block` or `serve()` calls `unlink`.
   - A file in `/dev/shm` keeps its pages until it is unlinked and the last descriptor or mapping
     of it is gone, so a failed `mmap` cannot remove any of them.

   Back in the coordinator, which has no cap, `read_block(big)` maps all 32 MiB and returns the
   record whole.

## The code, line by line

```python
from dagrun.shm import SHM, BlockWriter, read_block
```

The worker test module now imports the segment code too. `SHM` is `"/dev/shm"`, used to build the
segment's path for the cleanup.

```python
    def test_a_capped_reader_that_cannot_map_a_block_fails_and_leaves_the_segment_whole(self):
        writer = BlockWriter(f"dagrun-{os.getpid()}-test-capped-reader")
```

- **The name.** It follows the segments' `dagrun-<pid>-...` form, with this process's pid. A startup
  sweep that removes segments of dead coordinators will then treat a leftover of a killed test run
  like any other.
- **Creating the file.** `BlockWriter` creates the file at once, with `O_EXCL`
  ([014](014-block-writer.md)).

```python
        self.addCleanup(os.unlink, os.path.join(SHM, writer.name))  # fails if the reader deleted it
```

- **Registered before anything can fail,** so the 32 MiB file is removed even if an assertion fails
  (AGENTS.md's rule for tests that create segments).
- **It is also an assertion.** If the reader had deleted the segment, `os.unlink` would raise
  `FileNotFoundError`, and `unittest` reports an error raised by a cleanup as a test error.

```python
        writer.write(b"x" * (32 * 2**20))  # too long to share a block: a 32 MiB block of its own
        writer.write(b"small")  # 32 MiB into the segment: readable only by mapping just its block
        big, small = writer.close()
```

- **Two blocks with known descriptors:** `big` at offset 0 and `small` at 33,558,528, as traced above.
- **The order matters.** With the small record after the big one, a reader can read it under the cap
  only if it maps the small block alone. A reader that mapped from the start of the segment, as
  mapping whole segments would, needs 32 MiB for it and fails.

```python
        pid, sock = self.start(read_block, cap=vm_size() + 16 * 2**20)  # room to serve, not to map big
```

- **The worker's handler is `read_block` itself.** Each task is a descriptor, and the reply is the
  list of records.
- **The cap is 16 MiB above this process's size.** That leaves room for the worker's buffer, a
  one-page map and a formatted traceback, but not for 32 MiB.
- **`vm_size()` comes from commit 53**: `VmSize` from `/proc/self/status`. The worker inherits all of
  it at the fork ([021](021-worker-cap.md)).
- **`self.start`** registers a cleanup that kills and reaps the worker if the test fails
  ([007](007-forked-workers.md)).

```python
        send(sock, (0, small))
        send(sock, (1, big))
        replies, receiver = [], Receiver(sock)
        while len(replies) < 2:
            replies += receiver.receive()
```

- **Two tasks in one go.** The worker answers them in order.
- **The loop keeps receiving until both replies are in.** One `receive()` returns whatever complete
  messages one `recv_into` brought, possibly none ([006](006-reused-receive-buffer.md)).

```python
        self.assertEqual(replies[0], (0, True, [b"small"]))
        self.assertEqual(replies[1][:2], (1, False))
        self.assertIn("OSError: [Errno 12] Cannot allocate memory", replies[1][2])
        self.assertEqual(read_block(big), [b"x" * (32 * 2**20)])  # whole, for a reader with room
```

1. **The small block was read under the cap.**
2. **The big block failed.** The check names the error: `ENOMEM` is errno 12, so a failure for any
   other reason would not pass.
3. **The coordinator reads the big record back whole.** This, and the cleanup's `unlink`, show that
   the segment is intact.

## Seeded bugs

The mutation tool ran the suite against three bugs in `read_block`. All three were caught by this
test alone:

| Bug | Why the test catches it |
| --- | --- |
| Delete the segment when the map fails (`except OSError: os.unlink(...)`) | The coordinator's `read_block(big)` finds no file, and the cleanup's `unlink` raises `FileNotFoundError` |
| Return no records instead of failing (`except OSError: return []`) | Reply 1 is `(1, True, [])`, not a failure |
| Map from the segment's start up to the block's end | The small block needs 32 MiB and fails too |

The test's first draft wrote the small record first, and against that order the third bug survives.
I reran the tool on a copy of the repository with the two writes swapped, and it printed
`map_from_segment_start: SURVIVED`. That is why the big record comes first.

## How to verify it yourself

```sh
python3 -m unittest tests.test_workers -v
python3 work/trace_capped_reader_3100771.py
strace -ff -o work/strace-reader -e trace=openat,mmap,munmap,close,prlimit64,fstat,fcntl \
    python3 work/trace_capped_reader_3100771.py      # then read the worker's work/strace-reader.<pid>
ls /dev/shm | grep dagrun                            # nothing: the script and the test unlink their segment
```

## How it fits the project

- **Milestone 2 has two of its four checks.** An over-cap allocation becomes a reported failure
  (commit 53), and a capped reader leaves a segment it cannot map intact (this commit). The table in
  PROGRESS.md now says "In progress".
- **What remains is the segments' lifetime.** The coordinator must delete segments on success, on
  error and on `SIGINT` and `SIGTERM`, and at startup remove those that dead coordinators left. Then
  the transfer benchmark against `multiprocessing.Queue` decides between mapping and `pread`.
- **Milestone 3 relies on this behaviour.** A sort worker capped at 128 MiB reads runs that are
  larger than its cap, one block at a time. A block it cannot map must fail that task, not the run's
  data.

## A question to reason through

The test's cleanup unlinks the segment after the worker has been reaped. Suppose instead the
coordinator unlinked the segment while the worker was still between the `mmap` of a block and the end
of its `with` block. Would the worker still read its records correctly? Why, and what does that tell
you about when the coordinator may delete a segment whose descriptors it has handed out?
