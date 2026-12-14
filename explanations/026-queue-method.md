# Explanation 026: sending rows through a `multiprocessing.Queue`

**Commit explained:** `94b6abb` "Send rows through a multiprocessing.Queue" (commit 66). It added
`batches()` and `by_queue()` to `bench/transfer.py`, made `transfer()` close its control socket when
the producer dies, and added three tests to `tests/test_bench_transfer.py`.

## What it is for

The transfer benchmark compares two ways to move rows from one process to another
([025](025-transfer-harness.md)). This commit adds the baseline that DESIGN.md names, Python's own
`multiprocessing.Queue`, in its best case:
- **It sends lists of rows, not one row per `put`.** Each list carries about one 64 KiB block's
  worth, the same unit that `BlockWriter` writes to shared memory, so both methods move the same
  amount per message.
- **`batches()` decides where each list ends.**

## A concrete input, traced

`work/queue_trace_94b6abb.py` makes 40 distinct rows of 5,000 bytes each. In a block, each row takes
5,004 bytes: a 4-byte length and the row (`work/queue-trace-94b6abb.txt`):

```
batch lengths: [14, 14, 12] packed sizes: [70056, 70056, 60048]
rows 40, bytes 200000, wall 0.844 ms, CPU producer 0.748 ms, consumer 0.302 ms
```

### The batches

- **A batch ends at the row that fills a block.** 13 rows pack into 13 × 5,004 = 65,052 bytes,
  under 65,536. The 14th makes 70,056, at least a block, so the batch ends there.
- **The last batch holds what is left:** 12 rows, 60,048 bytes.
- **A batch can overshoot a block by up to one row.** `BlockWriter` instead flushes *before* a row
  that would not fit. For the access log's 47-byte rows, the difference is under 51 bytes a batch.

### The transfer

Under `strace -f` (pids: 2438186 is the coordinator, 2438187 the producer, 2438188 the producer's
feeder thread):

```
2438186 pipe2([3, 4], O_CLOEXEC)        = 0
2438186 openat(AT_FDCWD, "/dev/shm/sem.hI52O5", O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC, 0600) = 5
2438186 write(5, "\1\0\0\0\0\0\0\0"..., 32) = 32
2438186 unlink("/dev/shm/sem.hI52O5")   = 0
2438186 unlink("/dev/shm/sem.mp-xa4ojjqr") = 0
        ... the same for two more semaphores; the third starts at "\377\377\377\177"
2438186 clone(child_stack=NULL, flags=CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD, ...) = 2438187
2438186 openat(AT_FDCWD, "/proc/self/stat", O_RDONLY) = 7
2438187 sendto(6, "200000", 6, 0, NULL, 0) = 6
2438186 sendto(5, "g", 1, 0, NULL, 0)   = 1
2438187 clone3({flags=CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|CLONE_THREAD|...}) = 2438188
2438188 write(4, "\0\1\21\324", 4)      = 4
2438188 write(4, "\200\5\225\311\21\1\0\0"..., 70100 <unfinished ...>
2438186 read(3, "\200\5\225\311\21\1\0\0"..., 65536) = 65536
2438186 read(3, "NNNNNNNN"..., 4564)    = 4564
        ... the second batch the same way, then the third, 60,088 bytes
2438188 write(4, "\0\0\0\4\200\5N.", 8 <unfinished ...>
2438186 read(3, "\0\0\0\4", 4)          = 4
2438186 read(3, "\200\5N.", 4)          = 4
2438188 exit(0)                         = ?
2438187 sendto(6, "0.000983", 8, 0, NULL, 0 <unfinished ...>
2438187 exit_group(0)                   = ?
```

1. **`multiprocessing.get_context("fork").Queue()` makes a pipe and three semaphores.**
   - The pipe has descriptor 3 to read and 4 to write.
   - The semaphores are a lock for readers, a lock for writers, and a counter that bounds the
     queue's size. The counter starts at `0x7fffffff`, the largest value a semaphore can hold, so
     the queue is in effect unbounded.
   - **The semaphores live in shared memory.** glibc's `sem_open` writes each 32-byte semaphore into
     a file in `/dev/shm`, and maps it so that forked processes share it.
   - **Their names are deleted at once.** With the fork context, `multiprocessing` unlinks each name
     immediately (the `unlink` of `sem.mp-...`), and the mapping keeps the semaphore alive. Nothing
     is left in `/dev/shm` for a sweep to find, and the names do not match `dagrun-*` anyway.
2. **`transfer` forks the producer.** The `/proc/self/stat` read is Python 3.14's `os.fork()` counting
   the process's threads: it warns if more than one is running, since forking a threaded process can
   deadlock the child.
3. **The producer's first `put` starts the feeder thread.** `clone3` with `CLONE_THREAD` is a thread,
   not a process: it shares the producer's memory and descriptors.
   - `put` itself only appends the list to an in-memory buffer and wakes the feeder.
   - The feeder pickles each list and writes it to the pipe.
4. **Each batch is a 4-byte length, then the pickle.**
   - `\0\1\21\324` is 70,100 bytes: 14 rows of 5,000 bytes, each with 6 bytes of pickle opcodes,
     and the list's own opcodes.
   - Above 16 KiB, `multiprocessing` writes the length and the payload with two `write` calls,
     instead of copying them into one buffer first.
5. **The pipe holds only 64 KiB.**
   - The 70,100-byte `write` cannot finish at once. It blocks until the coordinator has read the
     first 65,536 bytes, then writes the remaining 4,564.
   - The coordinator's `get` reads the length, then the payload in pieces, and unpickles it into a
     list.
6. **`None` is small,** so its length and payload go in one 8-byte write.
7. **`close()` and `join_thread()` end the feeder.** `close()` tells it to stop once its buffer is
   empty, and `join_thread()` waits for that. Its `exit(0)` comes before the producer reports its
   CPU time, 0.983 ms.

## The code, line by line

### `batches`

```python
def batches(rows):
    """Lists of consecutive rows, each ended once its rows fill a block as BlockWriter would pack them."""
    batch, size = [], 0
    for row in rows:
        batch.append(row)
        size += len(row) + 4  # a 4-byte length and the row
        if size >= BLOCK:
            yield batch
            batch, size = [], 0
    yield batch
```

- **It is a generator.** `yield` hands one list to the caller and suspends the loop until the caller
  asks for the next. No list of lists is ever built.
- **`size` counts what `BlockWriter` would write** for these rows: 4 bytes of length each, plus the
  row.
- **`>= BLOCK` ends a batch once it reaches 65,536 bytes.**
- **After the loop, the last, partial batch is yielded.** If the rows ran out right after a full
  batch, it is empty, which the counts still handle.
- **Why a separate function.** The test can check each batch's size directly. Inside `produce`, a
  bug that left `size` unreset would only have made batches small, which a count of rows cannot see.
  That bug first survived the tests, and led to this design.

### `by_queue`

```python
def by_queue():
    """Send the rows through a multiprocessing.Queue, in lists of about one block each."""
    queue = multiprocessing.get_context("fork").Queue()
```

- **The queue is created before `transfer` forks,** so both processes inherit its pipe and
  semaphores.
- **Why the "fork" context.** Python 3.14 starts `multiprocessing` processes with forkserver by
  default on Linux, and a queue made in that context keeps its semaphores' names in `/dev/shm`. It
  also starts a resource tracker process to delete them later. Checked: a default-context queue
  left `sem.mp-r67aimp6` and two more names in `/dev/shm` while it existed, and a
  `resource_tracker` process was running. The fork context unlinks the names at once, as the trace
  shows, and needs no extra process.

```python
    def produce(rows, passes):
        for _ in range(passes):
            for batch in batches(rows):
                queue.put(batch)
        queue.put(None)
        queue.close()
        queue.join_thread()  # wait until the feeder thread has written everything to the pipe
```

- **`put` returns almost at once.** The feeder thread does the pickling and the writing.
- **`None` marks the end,** as in `by_socket`.
- **`close()` and `join_thread()` are needed twice over:**
  - The producer's CPU time is read after `produce` returns, so the feeder's work must be done by
    then.
  - The producer then ends with `os._exit`, which kills the feeder thread. Without the join, the
    last lists, `None` included, could die in its buffer, and the coordinator would wait forever.
    The seeded bug that removes the join hangs the suite.

```python
    def consume():
        count = 0
        while (batch := queue.get()) is not None:
            count += len(batch)
        return count

    return produce, consume
```

- **`get()` blocks until a whole list has arrived.** It takes the reader lock, reads the length and
  the payload, releases the lock, and unpickles.
- **The `:=` (walrus) operator** assigns `batch` inside the `while` condition.
- **`len(batch)` counts the rows** without touching their bytes. The descriptor method will count the
  same way.

### `transfer`'s fix

```python
    if not ready:
        os.waitpid(pid, 0)
        control.close()
        raise RuntimeError("the producer died before it was ready")
```

- **The bug.** Commit 64 raised without closing `control`. The socket was closed only when the
  garbage collector freed it, with a `ResourceWarning`.
- **How it was found.** `python3 -X tracemalloc=5` printed where the socket was made:
  `bench/transfer.py`, line 26.

## The tests

```python
ROWS = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"", b"x" * 100_000, b"end"]  # one row past a block
```

`ROWS` mixes rows of many lengths, an empty row, and one 100,000-byte row, longer than a block.

```python
    def test_a_queue_delivers_every_row_of_every_pass(self):
        count, nbytes, _, _, _ = transfer(by_queue, lambda: ROWS, 3)
        self.assertEqual((count, nbytes), (3 * len(ROWS), 3 * sum(map(len, ROWS))))
```

Every row of three passes arrives once.

```python
    def test_each_batch_ends_as_soon_as_its_rows_fill_a_block(self):
        packed = [[len(row) + 4 for row in batch] for batch in batches(ROWS)]
        self.assertEqual([row for batch in batches(ROWS) for row in batch], ROWS)
        self.assertGreater(len(packed), 5)
        for sizes in packed[:-1]:
            self.assertGreaterEqual(sum(sizes), BLOCK)  # full
            self.assertLess(sum(sizes[:-1]), BLOCK)  # and not before its last row
```

- **The batches put back together are the rows,** in order.
- **There are more than five batches,** so the loop checks something: ROWS packs into about nine.
- **Every batch but the last is full, and not one row longer than it needs to be:** without its last
  row it would be under a block.

The dying-producer test now also records warnings:

```python
        with warnings.catch_warnings(record=True) as caught:  # a socket left open warns when freed
            warnings.simplefilter("always", ResourceWarning)
            with self.assertRaisesRegex(RuntimeError, "died"):
                transfer(nothing, lambda: 1 / 0, 1)
            gc.collect()
        self.assertEqual([w.message for w in caught if w.category is ResourceWarning], [])
```

- **`catch_warnings(record=True)` collects the warnings** in a list instead of printing them.
  `simplefilter("always", ResourceWarning)` makes sure none is filtered out.
- **When a leaked socket would warn.** Its last reference goes either when `assertRaisesRegex`
  clears the exception's frames or at `gc.collect()`, and either happens inside the block.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| The batch not emptied after a `yield` | the delivery and batch tests |
| The last batch dropped | the delivery and batch tests |
| `size` not reset after a `yield` | the batch test |
| The 4-byte length not counted | the batch test |
| No `join_thread()` | only the suite's timeout: `None` dies with the feeder thread |
| One pass sent instead of `passes` | the delivery test |
| Batches counted instead of rows | the delivery test |
| `control` left open when the producer dies | the dying-producer test, after it began recording warnings |

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_transfer -v
python3 -W error::ResourceWarning -m unittest tests.test_bench_transfer
python3 work/queue_trace_94b6abb.py
strace -f -e trace=pipe2,clone,clone3,write,read,exit,exit_group,sendto,recvfrom,openat,unlink -s 8 \
    python3 work/queue_trace_94b6abb.py
```

## How it fits the project

- **Next commit: the other side of the comparison.** `by_descriptor` writes each pass into a
  segment with `BlockWriter`, sends the descriptors, and reads every block back with `read_block`.
  The benchmark's main block then runs both methods on 100 MiB and 500 MiB.
- **What the probe suggests.** On 100 MiB, the queue took 0.33 s of CPU and the descriptors 0.73–0.76 s
  (`work/transfer_probe.py`). The perf record will show where that difference comes from.

## A question to reason through

The feeder thread's 70,100-byte `write` blocks until the coordinator reads, because a pipe holds
64 KiB. Suppose the coordinator stopped calling `get()` while the producer kept calling `put()`.
Which call blocks, and which does not? Where would the unsent lists pile up, and what limits how much
memory they can take? Compare that with a producer writing blocks to `/dev/shm` segments under a
budget.
