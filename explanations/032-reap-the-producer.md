# Explanation 032: reaping the producer when the consumer fails

**Commit explained:** `03fffc3` "Reap the producer when the consumer fails" (commit 82).
- **`bench/transfer.py`'s `transfer()`:** runs everything after the fork inside one `try`.
- **`tests/test_bench_transfer.py`:** gains a test of a consumer that fails, and a `reap` helper.

## What it is for

`transfer()` forks a producer, waits for it to load its rows, tells it to go, then runs the method's
consumer in this process. Before this commit, it reaped the producer only on two paths:
- the producer died before it was ready;
- everything succeeded.

If `consume()` raised, `transfer()` raised at once, with the producer still running. PROGRESS entry
73 recorded what that caused: in a seeded-bug run, the producer created a segment after `owned()` had
already cleaned up, and the segment stayed in `/dev/shm`.

## A concrete input, traced

`work/reap_trace_03fffc3.py` runs the same scenario through the old `transfer()`, copied from
`9cd33fd` to `work/transfer_9cd33fd.py`, and through the new one.
- **The producer** writes its PID into a pipe, sleeps 1 s, then creates a segment named
  `{prefix}late`.
- **The consumer** reads the PID, then raises `SystemExit(143)`, as `owned()`'s SIGTERM handler would
  make it.
- **Each run is inside `owned()`.** Afterwards the script checks the producer and lists the segments
  1.5 s later.

The output (`work/reap-trace-03fffc3.txt`):

```
before, 9cd33fd: SystemExit(143) after 0.001 s; owned() cleans up
  producer 2525009: still running
  1.5 s later, segments left: ['dagrun-2525007-late']
  reaped now: status 0
after, 03fffc3: SystemExit(143) after 0.002 s; owned() cleans up
  producer 2525010: already reaped
  1.5 s later, segments left: []
```

### Before

1. **`consume()` raises,** and `transfer()` passes the `SystemExit` on within a millisecond.
2. **`owned()`'s `finally` deletes every segment with its prefix:** none yet.
3. **The producer is still running.** A second later it creates `dagrun-2525007-late`, after the
   cleanup that should have covered it.
4. **The segment is left in `/dev/shm`,** in RAM, until something deletes it. Here the script does;
   otherwise the next coordinator's startup sweep would.
5. **The producer then exits.** It stays a zombie until the script reaps it, with status 0.

### After

Under `strace -f -e trace=kill,wait4` (`work/reap-strace-03fffc3.txt`):

```
[pid 2525018] kill(2525019, SIGKILL)    = 0
[pid 2525018] wait4(2525019 <unfinished ...>
[pid 2525019] +++ killed by SIGKILL +++
after, 03fffc3: SystemExit(143) after 0.011 s; owned() cleans up
wait4(2525019, 0x7ffe6bae6dac, WNOHANG, NULL) = -1 ECHILD (No child processes)
  producer 2525019: already reaped
  1.5 s later, segments left: []
```

1. **`consume()` raises.** `transfer()`'s `except` sends SIGKILL to the producer, then re-raises.
2. **On the way out, `finally` calls `os.waitpid`,** the `wait4` system call. It returns once the kernel
   has ended the producer: `killed by SIGKILL`.
3. **Only then does the `SystemExit` leave `transfer()`.** It took 2 ms (11 under `strace`) instead
   of 1: the time to kill and reap.
4. **`owned()` cleans up with no producer left to create anything.**
5. **The script's own `waitpid` gets `ECHILD`:** the producer is no longer this process's child.

## The code, line by line

```python
    theirs.close()  # so that recv() sees end of file if the producer dies
    try:
        ready = control.recv(64)
        if not ready:
            raise RuntimeError("the producer died before it was ready")
        start, wall = cpu(), time.perf_counter()
        control.sendall(b"g")
        count = consume()
        wall, mine = time.perf_counter() - wall, cpu() - start
        producer = float(control.recv(64))
    except BaseException:  # left running, the producer could block forever or write after the cleanup
        os.kill(pid, signal.SIGKILL)
        raise
    finally:
        os.waitpid(pid, 0)
        control.close()
    return count, int(ready), wall, producer, mine
```

### One `try` for everything after the fork

Every line that can fail while the producer exists is inside it:
- the wait for the ready message;
- the go;
- `consume()`;
- the final `float(control.recv(64))`. If the producer died while producing, it sends nothing, and
  `float(b"")` raises `ValueError`.

**The "died before it was ready" path now raises inside the `try`, too.** It needs no reap and close of
its own: the `except` and `finally` below do both. That removes two lines that repeated the
`finally`.

### `except BaseException`

**`BaseException` is the root of Python's exception classes.** `except Exception` would miss three
that derive from it directly:
- **`SystemExit`:** what `sys.exit()` raises, and what `owned()`'s SIGTERM handler raises (explanation
  024);
- **`KeyboardInterrupt`:** what Ctrl-C raises;
- **`GeneratorExit`.**

The first two are exactly the ways a coordinator stops early, so they must kill the producer too.

**`os.kill(pid, signal.SIGKILL)`** asks the kernel to end the producer.
- SIGKILL cannot be caught, blocked or ignored, so no code in the producer runs.
- **SIGTERM would need the producer's cooperation.** CPython runs a Python signal handler only when the
  main thread is back in the interpreter, between bytecodes. A producer blocked in C code, or one that
  ignores SIGTERM, would keep running.
- **The producer gains nothing from cleaning up:**
  - its segments belong to `owned()`'s prefix, which the parent deletes;
  - its descriptors close with it.

**`raise` with no argument re-raises the exception being handled,** with its original traceback. The
`except` clause only adds the kill; it does not swallow anything.

### `finally`

**`finally` runs on every way out of the `try`:** a normal end, a return, or an exception. When the
`except` clause re-raises, `finally` still runs before the exception leaves the function.
- **`os.waitpid(pid, 0)` blocks until the producer has ended,** then collects its exit status, which
  removes it from the process table. On success, the producer has already sent its CPU time and is
  exiting. After a kill, the kernel ends it at once.
- **`control.close()` releases the socket on every path.** The test of a producer that dies while
  loading checks that no `ResourceWarning` reports it left open.

### Why the kill can never hit another process

A child that has exited stays in the process table as a zombie until its parent waits for it. It keeps
its PID and its exit status; nothing else.
- **If the producer exits normally just before `consume()` fails,** `os.kill` reaches the zombie,
  which ignores it, and returns 0.
- **The PID cannot have been reused,** because only the `finally`, after the kill, reaps it.

## The test

```python
def reap(pid):
    """Kill and reap a child that a failed test left running; do nothing if it was reaped already."""
    try:
        if os.waitpid(pid, os.WNOHANG) == (0, 0):  # still running, and still this process's child
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    except ChildProcessError:
        pass
```

**AGENTS.md requires a test that creates processes to remove them even when it fails.**
- If `transfer()` regressed, the producer could outlive the test, so `reap` cleans up after it.
- **`os.waitpid(pid, os.WNOHANG)` returns at once:**
  - `(0, 0)` if the child is still running;
  - `(pid, status)` if it had exited, which also reaps it;
  - `ChildProcessError` if `pid` is not, or is no longer, a child of this process.
- **So `reap` kills only a child it has just seen running.** That child's PID cannot belong to another
  process. A plain `os.kill(pid, ...)` on a PID reaped long ago might.

```python
    def test_a_failing_consumer_has_the_producer_killed_and_reaped_before_the_error_goes_on(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)

        def method():  # a producer that would write a segment in 5 s, and a consumer that fails first
            def produce(rows, passes):
                signal.signal(signal.SIGTERM, signal.SIG_IGN)  # deaf to it, as one stuck in C code would be
                os.write(w, b"%d" % os.getpid())
                time.sleep(5)
                BlockWriter(f"{prefix}late").close()

            def consume():  # fails as owned()'s SIGTERM handler would make it fail
                pids.append(int(os.read(r, 32)))
                raise SystemExit(128 + signal.SIGTERM)

            return produce, consume
```

- **The pipe carries the producer's PID to the consumer.** `transfer()` keeps the PID to itself, and
  the test needs it to check the reaping.
- **The consumer reads the PID before failing.** That guarantees the producer has started producing:
  it is the producer the test means to see killed.
- **`signal.SIG_IGN` makes the producer ignore SIGTERM.** It stands for a producer that cannot respond,
  and it is what makes the test tell SIGKILL from SIGTERM.
- **`prefix` and `pids` are read from the enclosing test when `method()` runs inside `transfer()`.**
  Python closures look a name up when the code runs, not when the function is defined.

```python
        pids, start = [], time.monotonic()
        with owned() as prefix, self.assertRaises(SystemExit):
            transfer(method, lambda: [], 1)
        self.addCleanup(reap, pids[0])
        self.assertLess(time.monotonic() - start, 2)  # killed, not waited for
        with self.assertRaises(ChildProcessError):  # and reaped
            os.waitpid(pids[0], os.WNOHANG)
```

- **`self.assertRaises(SystemExit)` catches the exception inside `owned()`,** so `owned()` exits
  normally and deletes its segments.
- **`time.monotonic()` measures elapsed time** with a clock that never jumps when the system's time of
  day is changed.
  - **Under 2 s means the producer was killed.** A `transfer()` that only waited would take the
    producer's 5 s.
  - **The margin is wide:** killing and reaping take milliseconds.
- **`ChildProcessError` from `waitpid` means the producer was reaped** before `transfer()` let the
  exception go.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| No kill | the new test: 5 s instead of under 2 |
| No reap | the new test, and the test of a producer that dies while loading |
| No close | the dying-producer test and the descriptor test, through `ResourceWarning` |
| The exception swallowed, not re-raised | the new test and the dying-producer test |
| `except Exception` | the new test: `SystemExit` slips past, and `finally` waits 5 s |
| SIGTERM instead of SIGKILL | the new test: the producer ignores it |

The SIGTERM bug survived the test's first version, whose producer did not ignore SIGTERM. That is when
the `SIG_IGN` line was added.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_transfer -v
python3 work/reap_trace_03fffc3.py
strace -f -e trace=kill,wait4 python3 work/reap_trace_03fffc3.py after
```

## How it fits the project

- **The benchmark now cleans up after itself on every path.** Milestone 2's check demands no `dagrun-*`
  entries after a normal run, a crash or Ctrl-C.
- **Milestone 3's coordinator will face the same choice** for its workers: kill first, then reap,
  always in a `finally`.
  - The worker pool's `close`, from milestone 1, reaps every worker. But it first waits for each to
    finish its current task, so a stuck task would block it: the trap this commit avoids.
  - Its failure paths will need a kill too.

## A question to reason through

`transfer()` reaps in `finally`, after the `except` clause's kill. Suppose the order were reversed: the
`finally` replaced by an `os.waitpid(pid, 0)` at the top of the `except` clause, before the kill.
1. What would happen when a queue producer is blocked writing into a full pipe that the failed consumer
   will never read?
2. What could the kill then hit, once the wait had returned?
