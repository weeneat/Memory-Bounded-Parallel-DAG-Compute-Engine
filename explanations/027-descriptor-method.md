# Explanation 027: sending rows by descriptor, and running the transfer benchmark

**Commit explained:** `4526ece` "Send rows by descriptor, and run the transfer benchmark" (commit 68).
It added `by_descriptor(prefix)` and a main block to `bench/transfer.py`, and one test to
`tests/test_bench_transfer.py`.

## What it is for

The transfer benchmark compares two ways to move rows between processes ([025](025-transfer-harness.md)).
[026](026-queue-method.md) added the baseline, `multiprocessing.Queue`. This commit adds the engine's
own mechanism, built from the pieces of milestone 2:
- **The producer writes.** Each pass goes into a new `/dev/shm` segment, packed into 64 KiB blocks by
  `BlockWriter` ([014](014-block-writer.md)), as a map task writes its output.
- **Only descriptors travel.** The segment's name and its blocks' `(name, offset, length)` triples go
  through a socket pair, framed by `dagrun.ipc.send` ([004](004-ipc-frames.md)), as a completion message
  would.
- **The consumer reads and deletes.** It reads every block with `read_block` ([018](018-block-reader.md)),
  which maps only that block's pages. It then deletes the segment, as the engine will once a map output
  has been read.

The main block then runs both methods on 100 MiB and 500 MiB. That is the measurement milestone 2's
check asks for.

## A concrete input, traced

`work/descriptor_trace_4526ece.py` uses the rows of [026](026-queue-method.md): 40 distinct rows of 5,000
bytes, each 5,004 bytes in a block. It first writes them once with `BlockWriter` and prints the
descriptors. Then it sends them twice by descriptor (`work/descriptor-trace-4526ece.txt`):

```
descriptors: [('dagrun-2510821-example', 0, 65052), ('dagrun-2510821-example', 65536, 65052),
              ('dagrun-2510821-example', 131072, 65052), ('dagrun-2510821-example', 196608, 5004)]
rows 80, bytes 400000, wall 0.606 ms, CPU producer 0.332 ms, consumer 0.447 ms, segments left []
```

### The blocks

- **A block holds 13 rows.** 13 × 5,004 = 65,052 bytes. A 14th row would make 70,056, more than
  `FIT` = 65,532, so `write` flushes the block *before* it.
  - `batches()` in 026 cut the same rows into lists of 14. It ends a list *after* the row that fills a
    block. The two methods therefore move units of nearly the same size, not identical ones.
- **Each block starts at a multiple of 4,096.** The first block ends at 65,052. `flush` rounds that up:
  `65052 + -65052 % 4096` = 65,536. `mmap` can only map from such offsets.
  - The 484 bytes between are never written. They lie in the same 4 KiB page as the block's end, so
    the gap never costs a page of its own.
- **The last block holds the one row left:** 5,004 bytes at offset 196,608.

### The system calls

Under `strace -f`, process 2510826 is the coordinator (the consumer) and 2510827 the producer:

```
2510827 openat(AT_FDCWD, "/dev/shm/dagrun-2510826-transfer0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 7
2510827 pwrite64(7, "\0\0\23\210AAAA"..., 65052, 0) = 65052
2510827 pwrite64(7, "\0\0\23\210NNNN"..., 65052, 65536) = 65052
2510827 pwrite64(7, "\0\0\23\210AAAA"..., 65052, 131072) = 65052
2510827 pwrite64(7, "\0\0\23\210NNNN"..., 5004, 196608) = 5004
2510827 close(7)                        = 0
2510827 sendto(4, "\0\0\0Z\200\5\225O"..., 94, 0, NULL, 0) = 94
2510827 openat(AT_FDCWD, "/dev/shm/dagrun-2510826-transfer1", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 7
2510827 pwrite64(7, "\0\0\23\210AAAA"..., 65052, 0) = 65052
2510826 openat(AT_FDCWD, "/dev/shm/dagrun-2510826-transfer0", O_RDONLY|O_CLOEXEC) = 4
2510827 pwrite64(7, "\0\0\23\210NNNN"..., 65052, 65536) = 65052
2510826 mmap(NULL, 65052, PROT_READ, MAP_SHARED, 4, 0 <unfinished ...>
        ...
2510826 mmap(NULL, 65052, PROT_READ, MAP_SHARED, 4, 0x10000) = 0x7dc413034000
2510826 close(4)                        = 0
2510826 close(6)                        = 0
2510826 munmap(0x7dc413034000, 65052)   = 0
        ... the third and fourth blocks
2510826 unlink("/dev/shm/dagrun-2510826-transfer0") = 0
2510826 recvfrom(3, "\0\0\0Z\200\5\225O"..., 262144, 0, NULL, NULL) = 102
        ... the four blocks of transfer1, then its unlink
2510826 close(3)                        = 0
2510826 munmap(0x7dc412d8c000, 266240)  = 0
2510826 recvfrom(5, "0.000405", 64, 0, NULL, NULL) = 8
```

1. **The producer creates the first pass's segment.** The name carries the coordinator's pid, 2510826,
   from `owned()` ([024](024-owned-cleanup.md)), not the producer's. `O_EXCL` refuses a name that
   exists, and mode `0600` lets only this user open it. Python adds `O_CLOEXEC` to every descriptor
   it opens (PEP 446), so a program the process might `exec` would not inherit it.
2. **Each block is one `pwrite64`** at its own offset. Its first record starts with `\0\0\23\210`: the
   length 5,000 in network byte order (19 × 256 + 136).
3. **`close(7)` and one `sendto`.** `writer.close()` writes the last block, closes the segment and
   returns the four descriptors. `send` pickles `(name, descriptors)` into 90 bytes behind a 4-byte
   length: `\0\0\0Z` is 90.
   - The pickle is that small because pickle stores the name once and refers back to it four times.
4. **The two processes now overlap.** The producer writes `transfer1` while the coordinator reads
   `transfer0`. For each block the coordinator:
   - opens the segment read-only;
   - maps only that block: 65,052 bytes at offset 0, then 0x10000 (65,536), 0x20000, 0x30000;
   - closes its descriptor 4 (`read_block`'s `finally`);
   - closes descriptor 6 and unmaps. Descriptor 6 is the duplicate that CPython's `mmap` keeps; both
     go when the `with window:` block ends ([022](022-capped-reader.md)).
5. **The segment is deleted once all its blocks are read.**
6. **One `recvfrom` returns two messages.** The 102 bytes are the second pass's 94-byte frame and the
   8-byte frame of `None`. `Receiver` cuts them apart ([006](006-reused-receive-buffer.md)).
7. **The end.**
   - `close(3)` is the `with ours:` block ending.
   - The `munmap` of 266,240 bytes frees the `Receiver`'s 256 KiB buffer when `consume` returns.
     A bytearray keeps a zero byte after its contents, so CPython asked `malloc` for 262,145 bytes.
     glibc served that with its own mapping, rounded up with its bookkeeping to 65 whole pages.
   - The producer's CPU time, `0.000405`, arrives on the control socket.

`segments left []`: listed before `owned()` deletes anything, so the consumer itself deleted both
segments.

## The code, line by line

### `by_descriptor`

```python
def by_descriptor(prefix):
    """Write each pass into a /dev/shm segment, and send its blocks' descriptors through a socket pair."""
    ours, theirs = socket.socketpair()
```

- **`prefix` comes from `owned()`,** so every segment name starts `dagrun-<coordinator pid>-`. If the
  benchmark dies, the next `owned()` sweeps them; if it ends in any other way, its own `owned()` deletes
  them.
- **The socket pair is made before `transfer` forks,** like the queue's pipe, so both processes inherit
  both ends. `transfer` calls `method()` first.

```python
    def produce(rows, passes):
        for i in range(passes):
            writer = BlockWriter(f"{prefix}transfer{i}")
            for row in rows:
                writer.write(row)
            send(theirs, (writer.name, writer.close()))
        send(theirs, None)
```

- **One segment per pass, each under its own name.** A map task writes one output too. With one name
  for every pass, the second pass's `O_EXCL` fails whenever the consumer has not yet deleted the first
  segment. One of the seeded bugs does that.
- **`writer.write(row)` is called once per row.** This loop is the producer's cost: 2,176,388 calls a
  pass in the benchmark. Perf record 015 measures it.
- **The message is the name and the descriptors.** The name lets the consumer delete the segment
  without parsing a descriptor.
- **`None` ends the stream,** as in the other methods.
- **The producer never closes its sockets.** It ends with `os._exit`, and the kernel closes every
  descriptor of an exiting process.

```python
    def consume():  # read every block, deleting each segment once read, as a reducer's coordinator would
        theirs.close()  # the producer has its own copy
        receiver, count = Receiver(ours), 0
```

- **`theirs.close()`:** a socket reports end of file only when every copy of the other end is closed.
  If the coordinator kept its copy of the producer's end, a producer that died would leave it waiting
  forever. With it closed, `receive()` raises `EOFError` instead.
- **The `Receiver`** cuts the stream into messages; each `receive()` makes one `recv_into` call.

```python
        with ours:
            while True:
                for message in receiver.receive():
                    if message is None:
                        return count
                    for block in message[1]:
                        count += len(read_block(block))
                    os.unlink(os.path.join(SHM, message[0]))

    return produce, consume
```

- **`with ours:` closes the socket** whether `consume` returns or raises.
- **`receive()` blocks** until at least some bytes arrive, then returns the messages they complete,
  possibly none. The loop simply asks again.
- **`read_block` returns the block's records as a list,** and `len` counts them. The records are
  freed at once, as a reader that consumed them would.
- **`os.unlink` frees the segment's pages,** since no process has it open or mapped any more. Without
  it, the 500 MiB run would keep all five segments, 490 MiB of `/dev/shm`'s 3.9 GiB, until `owned()`
  deleted them.

### The main block

```python
if __name__ == "__main__":
    LOG = "work/access-256MiB-seed7.csv"
    make_log(LOG, 256 * MiB)
    load = lambda: open(LOG, "rb").read(100 * MiB).rpartition(b"\n")[0].split(b"\n")  # whole rows
    print(machine_state())
```

- **`make_log` writes the seeded 256 MiB log** that earlier benchmarks use, unless it exists.
- **`load` runs in the producer,** before the go, so loading is never timed.
  - It reads the first 100 MiB (104,857,600 bytes).
  - `rpartition(b"\n")[0]` drops the partial row after the last newline: 104,857,556 bytes stay.
  - `split(b"\n")` makes 2,176,388 rows of 102,681,169 bytes in all (97.9 MiB, 47.2 bytes a row).
    The newlines are not sent.
- **`machine_state()` prints** the commit, Python, the usable CPUs, MemAvailable and swap in use.

```python
    with owned() as prefix:
        methods = {"descriptor": lambda: by_descriptor(prefix), "queue": by_queue}
        for passes, reps in ((1, 7), (5, 3)):  # 100 MiB and 500 MiB, the methods interleaved
            runs = [[transfer(method, load, passes) for method in methods.values()] for _ in range(reps)]
```

- **`owned()` gives the prefix** and deletes whatever is left under it, however the run ends.
- **The `lambda` gives each transfer its own socket pair:** `transfer` calls `method()` for every run.
- **One pass is 97.9 MiB, five are 489.6 MiB:** DESIGN.md's 100 and 500 MiB. Seven runs of the
  first, three of the second.
- **The methods are interleaved:** descriptor, queue, descriptor, queue, and so on. A slow drift of
  the host, such as the clock falling as the package heats, then affects both alike.
- **`runs` is a table:** one row per repetition, one column per method.

```python
            for name, results in zip(methods, zip(*runs)):  # each method's runs: medians and spreads
                count, nbytes, wall, producer, consumer = map(statistics.median, zip(*results))
                walls, cpus = sorted(r[2] for r in results), sorted(r[3] + r[4] for r in results)
```

- **`zip(*runs)` transposes the table:** one tuple per method, holding that method's runs.
  `zip(methods, ...)` pairs each with its name, since a dict iterates over its keys in insertion order.
- **`zip(*results)` transposes again:** one tuple per column (rows, bytes, wall, producer CPU, consumer
  CPU). `statistics.median` of each column gives the medians, each independently.
- **The spreads:** the sorted wall times, and the sorted total CPU times.

The `print` writes one line per method and size: the medians, the wall time's range, throughput as
MiB a second of median wall time, and the total CPU's range.

## The result

Two runs on CPUs 2 and 3 (`taskset -c 2,3 python3 -m bench.transfer`, `work/transfer-4526ece.txt`),
medians with ranges:

| Method | Size | Wall | Throughput | CPU: producer + consumer |
| --- | --- | --- | --- | --- |
| descriptor | 97.9 MiB | 0.922 s, 0.917 s | 106.3, 106.8 MiB/s | 0.495 + 0.426 s, 0.452 + 0.464 s |
| queue | 97.9 MiB | 0.268 s, 0.264 s | 365.2, 371.4 MiB/s | 0.269 + 0.107 s, 0.264 + 0.111 s |
| descriptor | 489.6 MiB | 2.977 s, 2.923 s | 164.5, 167.5 MiB/s | 2.535 + 2.378 s, 2.442 + 2.400 s |
| queue | 489.6 MiB | 1.424 s, 1.390 s | 343.7, 352.2 MiB/s | 1.426 + 0.567 s, 1.391 + 0.580 s |

- **The queue wins:** 3.4–3.5× on wall time and 2.4× on CPU at 100 MiB; 2.1× and 2.5× at 500 MiB.
- **At 100 MiB the descriptor method's wall time equals its total CPU time.** The two processes never
  run at once: the consumer hears of a block only when the whole pass is written.
- **At 500 MiB, passes overlap,** as the trace showed on a small scale. Wall time is 2.9–3.0 s against
  4.8–4.9 s of CPU.
- **Per row:** the descriptor producer and consumer each spend about 200–230 ns. The queue's producer
  spends about 120 ns, its consumer about 50 ns.

[Perf record 015](../perf/015-transfer.md) explains where that time goes and what to change.

## The test

```python
    def test_descriptors_deliver_every_row_and_leave_no_segment_or_open_socket(self):
        with warnings.catch_warnings(record=True) as caught, owned() as prefix:
            warnings.simplefilter("always", ResourceWarning)
            count, nbytes, _, _, _ = transfer(lambda: by_descriptor(prefix), lambda: ROWS, 3)
            gc.collect()
            left = [name for name in os.listdir(SHM) if name.startswith(prefix)]
        self.assertEqual((count, nbytes), (3 * len(ROWS), 3 * sum(map(len, ROWS))))
        self.assertEqual(left, [])  # each segment was deleted once read
        self.assertEqual([w.message for w in caught if w.category is ResourceWarning], [])
```

- **Two context managers in one `with`** are entered left to right and left in reverse. So `owned()`
  deletes leftovers even if `transfer` raises, and warnings are still being recorded while it does.
- **Three passes of `ROWS`:** rows of many lengths, an empty row and one longer than a block, which
  gets a block of its own.
- **`left` is listed inside `owned()`,** before its cleanup could hide a segment the consumer forgot.
- **No `ResourceWarning`:** both sockets were closed, not left to the garbage collector.

### Seeded bugs

| Bug | Caught by the new test because |
| --- | --- |
| The segment not deleted after reading | `left` is not empty |
| One name for every pass | the first segment is usually not yet deleted, so the second `BlockWriter` fails with `FileExistsError`; the producer dies and the coordinator gets `EOFError` |
| The last block of each pass skipped | the count is short |
| `theirs` left open in the coordinator | a `ResourceWarning` |
| `ours` not closed (`with ours:` removed) | a `ResourceWarning` |
| No `None` after the last pass | the producer exits, the coordinator gets end of file: `EOFError` |

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_transfer -v
python3 work/descriptor_trace_4526ece.py
strace -f -e trace=openat,pwrite64,close,sendto,recvfrom,mmap,munmap,unlink -s 8 \
    python3 work/descriptor_trace_4526ece.py
taskset -c 2,3 python3 -m bench.transfer     # about 30 s; check top first for busy processes
```

## How it fits the project

- **Milestone 2's last check is now measured.** The result goes against DESIGN.md's expectation:
  `/dev/shm` was meant to be the cheaper path.
- **The bytes are not the problem.** By perf/000, the kernel's share of a 47-byte row is about 13 ns
  to write and free it, and about 5 ns to read it: 7 µs a block of about 1,280 rows. The rest of
  roughly 420 ns a row is Python, run once per row on both sides. Perf record 015 shows where it goes
  and decides the block encoding.

## A question to reason through

At 100 MiB the descriptor method's wall time equals the sum of both processes' CPU times. At 500 MiB
it is about 60% of that sum. Why the difference?

What would you change in `produce` to bring the 100 MiB wall time down towards the larger of the two
CPU times? What would the engine gain or lose from that change, given that a map task reports its
output only when the task ends?
