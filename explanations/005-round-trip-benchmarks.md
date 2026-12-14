# Explanation 005: timing messages between two cores, in Python and in C

**Commits explained:**
- `5ce855e` "Benchmark message round trips between two cores" (commit 9) added `bench/ipc.py` with
  round trips.
- `c5fc78b` "Record the perf of framed messages" (commit 10) added one 64 MiB message to it and wrote
  `bench/unix_limits.c`, the same measurements in C.

Later changes to the C program are explained with the code they measured: a call-size option
in [006](006-reused-receive-buffer.md), and CPU time per round trip in
[010](010-pool-benchmarks.md). `bench/ipc.py` has not changed since.

## Why three versions of one round trip

`dagrun/ipc.py` ([004](004-ipc-frames.md)) frames each pickle. Is that fast? Only comparisons can
say:

- **Ours:** `send` and `Receiver`, exactly as the engine uses them.
- **Practical floor:** the same pickling, sent with raw `sendall` and `recv` and no framing. It is the
  cheapest Python that does the same work, assuming each `recv` returns one whole message, which is
  true for small messages here but not guaranteed.
- **Ideal:** C programs doing the same 64-byte exchange. They show what the kernel costs alone.

## A concrete input, traced: one round trip of `ours()`

The parent runs on CPU 2 and an echo child on CPU 4. These are two different physical cores on
this machine (CPU *i* and CPU *i*+6 share a core), so the trip includes a real cross-core wake-up.

1. **Parent, `send(framed, TASK)`.** It pickles `("map", 3, "work/access-256MiB-seed7.csv", 67210509,
   134421057)` into 64 bytes and adds the 4-byte header. `sendall` makes one `sendto` system call,
   and the kernel copies the 68 bytes into the child's socket's receive queue and wakes the child.
2. **Child, `framed_echo`.** It was asleep in `recv` inside `receiver.receive()`. Now the `recv`
   returns the 68 bytes, the parsing loop yields the tuple, and `send(sock, message)` pickles it again
   and sends 68 bytes back.
3. **Parent, `while not replies.receive(): pass`.** Its `recv` sleeps until the reply arrives. It
   returns `[TASK]`, which is not empty, so the loop ends.

`ours()` does this 10,000 times. `bench` times 7 calls, and the median divided by 10,000 is the time
per round trip: **15.2–15.3 µs** on the quiet host at `6946f85`, and 26.5 µs at this commit, before the
reused buffer.

## Line by line: `bench/ipc.py`

```python
TASK, TRIPS = ("map", 3, "work/access-256MiB-seed7.csv", 67210509, 134421057), 10_000
BIG = b"x" * (64 * MiB)  # one large message, as a big task result would be
```

`TASK` looks like a real map task: an input path and a byte range in the middle of the 256 MiB file.
`BIG` is created when the module loads, so forked children share its pages instead of building
their own.

```python
def framed_echo(sock):
    receiver = Receiver(sock)
    while True:
        for message in receiver.receive():
            send(sock, message)

def raw_echo(sock):
    while data := sock.recv(65536):
        sock.sendall(pickle.dumps(pickle.loads(data), pickle.HIGHEST_PROTOCOL))
```

Both echo children unpickle and pickle again, as a worker would. `framed_echo` never returns: it runs
until the parent exits (see `daemon` below). `raw_echo` stops when `recv` returns `b""`.

```python
(framed, framed_end), (raw, raw_end), (big, big_end), (big_raw, big_raw_end) = (
    socket.socketpair() for _ in range(4))
os.sched_setaffinity(0, {4})  # a forked child inherits its parent's CPU set
for serve, end in children:
    multiprocessing.get_context("fork").Process(target=serve, args=(end,), daemon=True).start()
os.sched_setaffinity(0, {2})
```

- **Four socket pairs:** one per child, so the children never compete for one socket.
- **The pinning trick:** `sched_setaffinity(0, {4})` restricts this process to CPU 4. Each child
  inherits that restriction when it is forked, and then the parent moves itself to CPU 2. Every child
  ends up on CPU 4 without needing its process id. Only one child is busy at a time, so they do not
  compete for CPU 4.
- **`multiprocessing.get_context("fork")`:** on Linux, Python 3.14 starts processes with
  `forkserver` by default (`multiprocessing.get_start_method()` prints it). That starts each child
  from a separate server process and must pickle the target and its arguments. `fork` copies this
  process as it is, sockets and `BIG` included, so nothing is pickled or rebuilt.
- **`daemon=True`:** when the parent exits, `multiprocessing` terminates daemon children. Without it
  the parent would wait forever for `framed_echo`, which never returns.

```python
def transfer_raw(fresh=False):
    big_raw.send(b"g")
    view = memoryview(bytearray(len(BIG)) if fresh else buf)
    while view:
        view = view[big_raw.recv_into(view):]
```

- `serve_big_raw` answers any byte with the 64 MiB of `BIG`.
- `recv_into(view)` lets the kernel write straight into the buffer and returns the number of bytes
  written, `n`. `view[n:]` is a **new view of the rest** of the same memory, not a copy. The loop ends
  when the view is empty, because an empty `memoryview` is false.
- With `fresh=True`, the buffer is a new 64 MiB `bytearray`, as a received result would be.
  `transfer_ours` sends `None` and waits for one framed 64 MiB `bytes` message.

## Line by line: `bench/unix_limits.c`

- `socketpair(AF_UNIX, SOCK_STREAM, 0, sv)` makes the same kind of pair as Python.
- `int child = fork() == 0, fd = sv[child]` forks. The parent uses `sv[0]` and the child `sv[1]`.
  `pin(child ? 4 : 2)` places them as the Python benchmark does.
- `malloc(BIG)` and `memset(buf, 'x', BIG)` touch every page before timing, so page faults are not
  counted.
- `move()` loops `write` or `read` until exactly `n` bytes have moved, at most 256 KiB per call. It
  is C's `sendall`, and its receiving counterpart.
- **Round trips:** the parent writes 64 bytes and reads 64. The child reads 64 and writes 64.
  `clock_gettime(CLOCK_MONOTONIC)` times 100,000 trips, 7 times.
- **Transfers:** the parent writes 1 byte as a start signal. The child then writes 64 MiB, and the
  parent times how long reading all of it takes.
- An optional argument sets `SO_SNDBUF` and `SO_RCVBUF`, to test whether bigger kernel buffers help.
  1 MiB and 4 MiB buffers made no difference to the transfer, measured under load (perf/000's
  transfer row).

## What it measured (quiet host, record 007)

| Workload | Ours | Practical | Ideal, C |
| --- | --- | --- | --- |
| Round trip, 68-byte frame | 26.5 µs at this commit, 15.3 after `6946f85` | 10.1–10.5 µs | 3.88 µs |
| 64 MiB message | 107.8–108.7 ms | 13.6–15.4 ms into a reused buffer, 37.2–37.9 ms into a new one | 13.66 ms |

The 64 MiB framed message is slow because the payload is written into new memory several times:

1. `pickle.dumps` writes it into a new pickle.
2. Adding the header copies it again.
3. `pending` grows to hold it.
4. `pickle.loads` makes a new `bytes` object of it.

Record 003 timed each phase. Bulk data will not travel this way: milestone 2 moves it through shared
memory, and messages carry only small descriptors.

## How to verify it yourself

```sh
python3 -m bench.ipc
gcc -O2 -o work/unix_limits bench/unix_limits.c && work/unix_limits
```

The children print nothing. While the benchmark runs, `ps -o pid,psr,comm --ppid <parent pid>` shows
each child's current CPU in the `PSR` column: 4.

## How it fits the project

This benchmark set the pattern that every later record follows: ours, the cheapest Python, and C. A
round trip's cost also limits the scheduler. With one task in flight per worker, each task costs at
least one round trip. That is why [010](010-pool-benchmarks.md) measures tiny tasks against the same
3.88 µs.

## A question to reason through

`transfer_raw(fresh=True)` takes 37.2–37.9 ms and `transfer_raw()` 13.6–15.4 ms. The only difference
is a new 64 MiB `bytearray`. Use `perf/000-host-ceilings.md` to explain the gap.

**Answer, to check after trying:** a new 64 MiB buffer has 16,384 pages that have never been written.
The first write to each takes a page fault, and the kernel zeroes the page: 1.45 µs per page. So
16,384 × 1.45 µs ≈ 23.8 ms, and 13.66 + 23.8 ≈ 37.4 ms, inside the measured range. Reusing buffers
avoids that cost, which is what commit 11 does for every `recv`.
