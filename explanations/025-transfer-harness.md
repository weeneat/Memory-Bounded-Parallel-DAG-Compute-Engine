# Explanation 025: timing a transfer between two processes

**Commit explained:** `724443f` "Time a transfer between two processes" (commit 64). It added
`bench/transfer.py` and `tests/test_bench_transfer.py`.

## What it is for

DESIGN.md's benchmark targets include: "Move 100 MiB and 500 MiB payloads by descriptor and by
`multiprocessing.Queue`. Report wall time, throughput and both processes' CPU seconds." Milestone 2's
check is the same comparison.

This commit builds the harness that any such transfer runs in. The next commit adds the two methods
to compare.

- **The work is split between two processes,** so wall time alone cannot compare methods.
  - A method can look fast because it overlaps the sender's and the receiver's work on two cores,
    or slow because it serializes them.
  - CPU seconds per process show how much work each side does, whatever the overlap.
- **Loading the rows must not count.** The producer reads 100 MiB of the access log and splits it
  into rows before the timed part starts.

## A concrete input, traced

`work/transfer_trace_724443f.py` runs `transfer` with the test's `by_socket` method. The method
pickles each pass's list of rows whole through a socket pair. The input is 1,000 rows of 0 to 999
bytes, 499,500 bytes, sent 3 times (`work/transfer-trace-724443f.txt`):

```
rows 3000, bytes 1498500, wall 1.620 ms, CPU producer 1.289 ms, consumer 1.181 ms
```

Under `strace -f`, trimmed to the calls that move the run along:

```
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [3, 4]) = 0
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [5, 6]) = 0
clone(child_stack=NULL, flags=CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD, ...) = 2435921
[pid 2435920] recvfrom(5 <unfinished ...>
[pid 2435921] sendto(6, "1498500", 7, 0, NULL, 0) = 7
[pid 2435921] recvfrom(6 <unfinished ...>
[pid 2435920] sendto(5, "g", 1, 0, NULL, 0) = 1
[pid 2435920] recvfrom(3 <unfinished ...>
[pid 2435921] sendto(4, "\0\7\263\353\200\5\225r\0\1\0\0"..., 504815, 0, NULL, 0 <unfinished ...>
[pid 2435920] recvfrom(3, "xxxxxxxxxxxx"..., 262144, 0, NULL, NULL) = 219264
...                                       (three frames of 504,815 bytes in all)
[pid 2435921] sendto(4, "\0\0\0\4\200\5N.", 8, 0, NULL, 0) = 8
[pid 2435921] sendto(6, "0.001358", 8, 0, NULL, 0 <unfinished ...>
[pid 2435921] exit_group(0)             = ?
[pid 2435920] recvfrom(5, "0.001358", 64, 0, NULL, NULL) = 8
[pid 2435920] wait4(2435921 <unfinished ...>
```

1. **`method()` runs first, in the coordinator.** `by_socket` makes the socket pair that the rows
   travel through: descriptors 3 and 4. Both processes get them, because the method is set up
   before the fork.
2. **`transfer` makes its control socket pair,** descriptors 5 and 6, then forks: the `clone` call.
3. **The producer loads its rows, then reports the bytes it will send.** "1498500" is 3 × 499,500.
   Then it waits on `recvfrom(6)` for the go.
4. **The coordinator starts both clocks and sends "g".** It reads its own CPU time and
   `time.perf_counter()`, then calls `consume()`, which blocks on descriptor 3.
5. **The producer reads its CPU time and runs `produce`.**
   - Each pass is one frame: a 4-byte length, `\0\7\263\353` = 504,811, then the pickle.
   - The pickle is the 499,500 bytes of rows plus 5,311 bytes of pickle opcodes.
   - The last frame, 8 bytes, is the pickled `None` that ends the transfer.
   - The consumer's `Receiver` takes up to 256 KiB per `recv_into` ([006](006-reused-receive-buffer.md)).
6. **The producer reports its CPU time and exits.** It spent 1.358 ms after the go, sent as text on
   the control socket.
7. **The coordinator stops its clocks, reads the producer's report and reaps it** with `wait4`.

## The code, line by line

```python
"""Move rows of the access log from a forked producer to this process, timing the wall clock and both
processes' CPU seconds: run from the repository root as taskset -c 2,3 python3 -m bench.transfer"""
```

The docstring names two CPUs, 2 and 3, for the producer and the consumer, on different physical
cores: CPUs i and i + 6 are siblings on this machine. The main block that runs the benchmark comes in a
later commit.

### `cpu`

```python
def cpu():
    """CPU seconds this process has used so far, in user and kernel mode, counting all its threads."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime
```

- **`getrusage(RUSAGE_SELF)` is one system call.** It returns the process's resource use, with every
  thread of the process included.
- **The threads matter for `multiprocessing.Queue`.** `put()` hands objects to a feeder thread, which
  pickles them and writes them to a pipe. Its CPU belongs to the producer.
- **`ru_utime` is time running Python and C code.** `ru_stime` is time in the kernel on the process's
  behalf: copying into pipes and sockets, writing to `/dev/shm`, page faults. A transfer spends much
  of its time there, so leaving `ru_stime` out would favour methods that push work into the kernel.
- **Equivalent to `time.process_time()`,** which reads `CLOCK_PROCESS_CPUTIME_ID`, the same user plus
  kernel time over all threads. `getrusage` also keeps the two parts apart, in case a record needs
  them.

### `transfer`

```python
def transfer(method, load, passes):
    """Fork a producer that loads its rows, waits for the go, then sends them passes times by method,
    while this process receives them. method() returns produce(rows, passes), run in the producer,
    and consume(), run here, which returns how many rows it received. Return the rows received, the
    bytes sent, the wall seconds, and the CPU seconds the producer and this process spent after the go.
    """
    produce, consume = method()
    control, theirs = socket.socketpair()
    pid = os.fork()
```

- **A method is a pair of closures over one shared channel.** That channel is a socket pair, a
  queue, or segments under a prefix. `method()` runs before the fork, so both processes hold the
  channel.
- **The control socket pair** carries three short messages: the byte count, the go, and the
  producer's CPU time. The rows never use it, so it never slows the measurement.

```python
    if pid == 0:
        status = 1
        try:
            rows = load()
            theirs.sendall(b"%d" % (passes * sum(map(len, rows))))
            theirs.recv(1)  # the go
            start = cpu()
            produce(rows, passes)
            theirs.sendall(b"%.6f" % (cpu() - start))
            status = 0
        finally:
            os._exit(status)
```

- **The child loads its own rows** instead of inheriting them from the coordinator.
  - Inherited objects are shared copy-on-write. The first time the child touched each row it would
    update the row's reference count, and the kernel would copy the page. For 100 MiB of rows, about
    200 MiB of objects, that is tens of thousands of page copies charged to the first pass.
  - The coordinator, which does not hold the rows, also stays small.
- **Sending the byte count also says "ready".** The count is computed before the go, so summing 2.2
  million lengths is not timed.
- **`cpu()` starts after the go,** so loading is not counted. The test checks this.
- **`os._exit(status)`** ends the child without returning into the coordinator's code. The status is
  1 unless `produce` finished.

```python
    theirs.close()  # so that recv() sees end of file if the producer dies
    ready = control.recv(64)
    if not ready:
        os.waitpid(pid, 0)
        raise RuntimeError("the producer died before it was ready")
```

- **The coordinator closes its copy of the producer's end.** If the producer dies, the last
  descriptor of that end is gone, and `recv` returns `b""`: end of file.
- **Otherwise `recv` would wait forever** for a message that can no longer come. One seeded bug
  removes this line, and the suite then hangs until its timeout.
- **The dead producer is reaped before the exception,** so no zombie is left.

```python
    start, wall = cpu(), time.perf_counter()
    control.sendall(b"g")
    count = consume()
    wall, mine = time.perf_counter() - wall, cpu() - start
    producer = float(control.recv(64))
    os.waitpid(pid, 0)
    control.close()
    return count, int(ready), wall, producer, mine
```

- **Both clocks start just before the go.** `time.perf_counter()` is a monotonic clock with
  nanosecond resolution.
- **Both clocks stop when `consume()` returns,** once the consumer has every row.
- **The producer's report comes after the end.** It may arrive a moment later, but it measures only
  the producer's own work after the go.
- **Messages this short arrive in one piece.** A stream socket may in principle split a message. On
  Linux, a send of a few bytes into an AF_UNIX stream socket is one buffer that one `recv` returns
  whole, and the protocol never has two of these messages in flight at once.

## The tests

```python
def by_socket():
    """The simplest method: pickle each pass's rows whole through a socket pair."""
    ours, theirs = socket.socketpair()

    def produce(rows, passes):
        for _ in range(passes):
            send(theirs, rows)
        send(theirs, None)

    def consume():
        theirs.close()  # the producer has its own copy
        receiver, count = Receiver(ours), 0
        try:
            while True:
                for rows in receiver.receive():
                    if rows is None:
                        return count
                    count += len(rows)
        finally:
            ours.close()

    return produce, consume
```

- **A complete method in a few lines,** using the project's own frames ([004](004-ipc-frames.md)).
- **`None` ends the stream.**
- **`consume` closes the coordinator's two descriptors.** Otherwise each test would leave sockets
  for the garbage collector, and `unittest` would print `ResourceWarning`s.

The four tests:

- **`test_transfer_counts_the_rows_and_times_both_processes`:** 1,000 rows, 3 passes. It expects
  3,000 rows and 3 × 499,500 bytes, and times that are positive or zero.
- **`test_the_producers_cpu_seconds_start_at_the_go`:** `load` spins for 0.2 s of CPU, measured with
  `time.process_time()`. The reported producer time must stay under 0.1 s.
- **`test_the_cpu_seconds_count_time_in_the_kernel`:** `produce` reads `/dev/zero` in 1 MiB pieces for
  0.2 s of CPU. Nearly all of that is the kernel filling the buffer with zeros, so the reported time
  must exceed 0.15 s.
- **`test_a_producer_that_dies_while_loading_is_reported_and_reaped`:** `load` raises
  `ZeroDivisionError`, so the child exits with status 1 before sending anything.
  - `transfer` must raise `RuntimeError`.
  - `os.waitpid(-1, os.WNOHANG)` must then return `(0, 0)`, meaning no child has exited unreaped,
    or raise `ChildProcessError`, meaning there are no children at all.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| The producer's clock started before `load` | the go test: 0.2 s counted |
| The coordinator keeping its copy of the control socket's other end | only the suite's 180 s timeout: `recv` never sees end of file |
| The bytes of one pass reported instead of all | the counting test |
| `produce` given one pass instead of `passes` | the counting test |
| `cpu()` counting user time only | the kernel-time test, added after this bug first survived |

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_transfer -v
python3 work/transfer_trace_724443f.py
strace -f -e trace=socketpair,clone,sendto,recvfrom,wait4,exit_group -s 12 python3 work/transfer_trace_724443f.py
python3 -c "import resource; print(resource.getrusage(resource.RUSAGE_SELF))"
```

## How it fits the project

- **Next commit: the two methods DESIGN.md compares.**
  - By descriptor: `BlockWriter` into a segment per pass, the descriptors through a socket pair,
    and `read_block` here.
  - By `multiprocessing.Queue`: lists of about one block of rows per `put`.
- **A probe already ran both on 100 MiB** (`work/transfer_probe.py`, not committed).
  - The queue took 0.23 s of wall time and 0.33 s of CPU.
  - The descriptors took 0.73–0.76 s of each.
  - The cost is per row, not per byte: packing and parsing each row in Python takes 341 ns, while
    `pickle` does the same work in C.
  - The perf record after the next commit will measure this properly and decide whether blocks
    should hold pickled batches instead.

## A question to reason through

The coordinator starts its wall clock just before sending "g", but the producer starts its CPU clock
only after `recv` returns the "g". Suppose both processes run on the same CPU instead of two. How
would that change the wall time of a method whose producer and consumer could otherwise overlap, such
as `multiprocessing.Queue`? Would the sum of the two CPU times change?
