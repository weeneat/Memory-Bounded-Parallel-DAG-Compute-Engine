# Explanation 033: cutting the queue's lists like the blocks

**Commit explained:** `2d8b6a7` "Cut the queue's lists like the blocks" (commit 84).
- **`bench/transfer.py`:** the queue's producer now sends `rows[start:end]` for each slice of
  `cuts`. `batches()` and a stray blank line are gone.
- **`tests/test_bench_transfer.py`:** drops the test of `batches()`.

## What it is for

Milestone 2 compares moving rows by descriptor with moving them through `multiprocessing.Queue`
(DESIGN.md). Each method sends a pass as a series of lists, one per block's worth of rows.
- **Before this commit, the two methods cut those lists differently.**
  - The descriptor method used `cuts`: one guess per block, about 20 ns a row (explanation 030).
  - The queue used `batches()`: a Python loop that appended each row and added up its size.
- **The comparison then measured the cutting as much as the transport.**

Now both cut with `cuts`, and both send the same 1,734 lists per pass of the log.

## A concrete input, traced

`work/queue_trace_2d8b6a7.py` sends 10,004 rows through the queue method once:
- 10,000 distinct 10-byte rows, `b"0000000000"`, `b"0000000001"`, and so on;
- four distinct rows of 20,000 bytes.

They are distinct objects because pickle sends a repeated object only once: a list holding the same
row 10,000 times would pickle to almost nothing.

The output:

```
cuts: [(0, 4368, 65525), (4368, 8736, 65525), (8736, 10002, 58975), (10002, 10004, 40015)]
pickled lists: [56808, 56808, 56462, 40028]
consumer counted 10,004 rows, 180,000 bytes
```

Under `strace -f -e trace=write` (`work/queue-strace-2d8b6a7.txt`, lines cut at 110 characters):

```
write(5, "\1\0\0\0\0\0\0\0\200\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 32) = 32
write(5, "\1\0\0\0\0\0\0\0\200\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 32) = 32
write(5, "\377\377\377\177\0\0\0\0\200\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0", 32) = 32
[pid 2525857] write(4, "\0\0\335\350", 4) = 4
[pid 2525857] write(4, "\200\5\225\335\335\0\0\0\0\0\0]\224(C\n0000000000\224C\n000"..., 56808) = 56808
[pid 2525857] write(4, "\0\0\335\350", 4) = 4
[pid 2525857] write(4, "\200\5\225\335\335\0\0\0\0\0\0]\224(C\n0000004368\224C\n000"..., 56808) = 56808
[pid 2525857] write(4, "\0\0\334\216", 4) = 4
[pid 2525857] write(4, "\200\5\225\203\334\0\0\0\0\0\0]\224(C\n0000008736\224C\n000"..., 56462) = 56462
[pid 2525857] write(4, "\0\0\234\\", 4) = 4
[pid 2525857] write(4, "\200\5\225Q\234\0\0\0\0\0\0]\224(B N\0\0CCCCCCCCCCCCC"..., 40028) = 40028
[pid 2525857] write(4, "\0\0\0\4\200\5N.", 8) = 8
```

### Creating the queue: three semaphores in `/dev/shm`

**The first three writes happen as the queue is built,** in this process, before the fork. A
`multiprocessing.Queue` holds three semaphores:
- **`_rlock` and `_wlock`,** locks with the value 1, which let one reader and one writer use the pipe
  at a time;
- **`_sem`,** a bounded semaphore that starts at 2³¹ − 1 (`\377\377\377\177`) and counts the free
  places in the queue.

CPython creates each with glibc's `sem_open`. glibc writes the semaphore's initial state, a 32-byte
`sem_t`, into a new file in `/dev/shm`, then maps it so that both processes can share it. CPython
deletes the name at once, as `read_block` keeps a mapping after closing its descriptor. Even
`multiprocessing`'s locks live in the same RAM-backed filesystem as our segments.

### Producing: `put` hands lists to a feeder thread

`produce` runs in the forked producer:

```python
            for start, end, _ in cuts(rows):
                queue.put(rows[start:end])
```

- **`cuts` yields the same four slices** that explanation 031's writer turned into blocks.
- **`queue.put` neither pickles nor writes.** It:
  - decrements `_sem`;
  - starts the queue's feeder thread on the first call;
  - appends the list to an in-memory buffer, a `collections.deque`;
  - wakes the feeder.
- **The feeder thread, `[pid 2525857]` in the strace, does the work.** It pops each list, pickles it
  with `ForkingPickler.dumps` and writes it into the queue's pipe, descriptor 4.

**Each message is a 4-byte length, big-endian, then the pickle.**
- `\0\0\335\350` is 0x0000DDE8 = 56,808.
- Above 16 KiB, `multiprocessing.connection` writes the length and the payload as two `write`s, so as
  not to copy a large payload just to put four bytes in front of it.
- The final `None` fits in one 8-byte write: its length, 4, then the 4-byte pickle `\200\5N.`.

### What pickle writes for a list of rows

Each opcode in the first message's start, `\200\5\225\335\335\0\0\0\0\0\0]\224(C\n0000000000\224`:

| Bytes | Opcode | Meaning |
| --- | --- | --- |
| `\200\5` | `PROTO 5` | protocol 5, the default since Python 3.14 |
| `\225` + 8 bytes | `FRAME` | the next 0xDDDD = 56,797 bytes form one frame, read in one go |
| `]` | `EMPTY_LIST` | push a new list |
| `\224` | `MEMOIZE` | remember it, in case it appears again |
| `(` | `MARK` | start a batch of items |
| `C\n` + 10 bytes | `SHORT_BINBYTES` | a `bytes` of 10 bytes, its length in one byte |
| `\224` | `MEMOIZE` | remember that row |

- **Each 10-byte row costs 13 bytes:** opcode, length, data, `MEMOIZE`.
- **Every 1,000 rows, `APPENDS` (`e`) adds the batch to the list** and a new `MARK` starts the next.
- **`STOP` (`.`) ends the pickle.**
- **The total is exact:** 4,368 × 13 = 56,784 bytes of rows, plus 5 marks and 5 `APPENDS`, plus 14 bytes
  of protocol, frame, list, memo and stop: 56,808.
- **The last message's rows** are `BINBYTES` (`B`, a 4-byte length) of 20,000 bytes: `B N\0\0` is
  0x4E20 = 20,000.

**Marshal's block for the same 4,368 rows is 65,525 bytes,** 15 a row: a type byte, a 4-byte length and
the data. Pickle's 1-byte length makes short rows cheaper to send. The `MEMOIZE` after each row costs
the pickler a dictionary entry per row, part of the 64 ns a row record 015 measured for pickling.

### Consuming

`consume` runs here:
- **`queue.get()` takes `_rlock` and reads one length and its payload from the pipe.** It then
  releases the lock, increments `_sem`, and only then unpickles.
- **It counts each list's rows until the `None`:** 10,004 rows, 180,000 bytes, 10,000 × 10 + 4 ×
  20,000.

## The code, line by line

```python
from dagrun.shm import SHM, BlockWriter, cuts, read_block
```

`BLOCK` goes and `cuts` comes. Only `batches()` used `BLOCK`.

```python
def by_queue():
    """Send the rows through a multiprocessing.Queue, in the same lists as the descriptor method's blocks."""
    queue = multiprocessing.get_context("fork").Queue()

    def produce(rows, passes):
        for _ in range(passes):
            for start, end, _ in cuts(rows):
                queue.put(rows[start:end])
        queue.put(None)
        queue.close()
        queue.join_thread()  # wait until the feeder thread has written everything to the pipe
```

- **`for start, end, _ in cuts(rows)`:** `_` is the conventional name for a value that is unpacked
  but not used, here the block's marshalled length. The outer loop's `_` is a different variable.
  Reusing the name is harmless, since neither is read.
- **`rows[start:end]` is a new list for each put.** The feeder thread pickles it later, so it must not
  change in between, and nothing changes it.
- **`queue.put(None)` marks the end of the transfer.**
- **`queue.close()` tells the feeder thread no more lists are coming.**
- **`queue.join_thread()` waits until the feeder has written everything into the pipe.** Without it,
  the producer could exit with lists still in its buffer, and `transfer()`'s `os._exit` would lose
  them.
- **The producer's CPU includes the feeder thread's pickling.** `cpu()` reads `RUSAGE_SELF`, which
  counts every thread of the process.

**The deleted `batches()`:**

```python
def batches(rows):
    batch, size = [], 0
    for row in rows:
        batch.append(row)
        size += len(row) + 4  # a 4-byte length and the row
        if size >= BLOCK:
            yield batch
            batch, size = [], 0
    yield batch
```

- **It ran 21 bytecode instructions for every row,** counted in its specialized bytecode, and made a
  new `int` for each row's running size. Its sizes still assumed the old 4-byte block format.
- **It ended a batch after the row that passed `BLOCK`,** where `cuts` ends a slice before the row that
  would not fit. The two methods therefore sent slightly different lists.

**The stray line.** Three blank lines stood before `def by_descriptor`; PEP 8 asks for two between
top-level definitions.

## The tests

- **`test_each_batch_ends_as_soon_as_its_rows_fill_a_block` is gone** with `batches()`.
  `tests/test_shm.py`'s `CutsTest` covers the cuts.
- **`test_a_queue_delivers_every_row_of_every_pass` stays.** It sends `ROWS` three times and checks
  the count of rows and bytes.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| A row too many in each list | the queue test |
| One row a list | the queue test |
| The last list dropped | the queue test |
| Each pass put as one list | **none: it survives** |

The survivor delivers every row correctly; only its batch size differs. That is a property of the
benchmark, not of correctness, and the benchmark itself shows it. Sent as one list, a pass's 98 MiB
pickle would cross the pipe as a single message, without the two processes overlapping.

## The result

From [perf record 019](../perf/019-transfer-comparison.md):
- **Cutting made the queue faster.** One pass took 0.177–0.179 s instead of 0.230–0.233, and five
  passes 0.941–0.944 s instead of 1.217–1.238.
- **Milestone 2's comparison, with both methods cutting alike:**
  - at 97.9 MiB, the same wall time, and 1.53–1.55× less CPU by descriptor;
  - at 489.6 MiB, 1.51–1.56× faster by descriptor, and 1.51–1.53× less CPU.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_transfer -v
python3 work/queue_trace_2d8b6a7.py
strace -f -e trace=write python3 work/queue_trace_2d8b6a7.py
taskset -c 2,3 python3 -m bench.transfer
```

In the strace, check each length against the next write's size: `"\0\0\334\216"` is 0xDC8E = 56,462.

## How it fits the project

- **Milestone 2 is done.** The engine's shuffle will move blocks by descriptor. The queue remains in
  `bench/transfer.py` as the baseline the brief asks for.
- **The trace shows why the descriptor method uses less CPU.** Each row is:
  - **through the queue:** pickled, written into a pipe, read out of it and unpickled;
  - **through `/dev/shm`:** marshalled into a block once, then read in place through a mapping.

## A question to reason through

The producer's CPU in `bench.transfer` is the sum over its two threads, the main thread running
`cuts` and the feeder thread pickling. Both need the GIL to run Python code.
1. If the pipe were full, which thread would block, and in what call?
2. Would the main thread keep cutting and putting lists while it waits? What would that do to the
   producer's memory?
3. Hint: `Queue()` with no `maxsize` sets `_sem` to 2³¹ − 1.
