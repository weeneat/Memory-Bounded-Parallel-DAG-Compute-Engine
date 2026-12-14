# Explanation 024: deleting a coordinator's segments however it ends

**Commit explained:** `8411049` "Delete a coordinator's segments however it ends" (commit 61). It
added `terminate()` and `owned()` to `dagrun/segments.py`, and two tests to `tests/test_segments.py`.

## What it is for

[023](023-segment-sweep.md) gave every segment its coordinator's pid and added `delete(pid)` and
`sweep()`. This commit uses them at the two ends of a coordinator's work:

- **At the start, `sweep()`** removes what crashed coordinators left.
- **At the end, `delete(pid)`** removes this coordinator's own segments, however the work ends:
  - by returning;
  - by raising, for example when a task fails;
  - by Ctrl-C, which sends `SIGINT`;
  - by `SIGTERM`, which `kill` and service managers send to ask a process to stop.
- **`SIGKILL` cannot be caught.** After it, the next coordinator's `sweep()` does the deleting.

That covers DESIGN.md's milestone 2 check: "No `dagrun-*` entries remain after a normal run, a crash
or Ctrl-C."

## A concrete input, traced

`work/owned_trace_8411049.py` forks a coordinator. Inside `owned()` it creates three segments, tells
the parent their prefix through a pipe, and sleeps. The parent waits 2 ms, so that the coordinator is
asleep, then sends `SIGTERM` (`work/owned-trace-8411049.txt`):

```
coordinator 2434212 made ['dagrun-2434212-w0', 'dagrun-2434212-w1', 'dagrun-2434212-w2']
it said: SystemExit(143) reached the code around owned()
exit code 1 left []
```

The coordinator's system calls under `strace -ff` (`work/owned-strace-8411049.txt`, from a second run,
so the pid differs):

```
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 5
getdents64(5, 0x3c0dab10 /* 3 entries */, 32768) = 96
getdents64(5, 0x3c0dab10 /* 0 entries */, 32768) = 0
rt_sigaction(SIGTERM, {sa_handler=0x707980, sa_mask=[], sa_flags=SA_RESTORER|SA_ONSTACK, sa_restorer=0x798e9c645cb0}, {sa_handler=SIG_DFL, sa_mask=[], sa_flags=0}, 8) = 0
openat(AT_FDCWD, "/dev/shm/dagrun-2434217-w0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 5
openat(AT_FDCWD, "/dev/shm/dagrun-2434217-w1", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 5
openat(AT_FDCWD, "/dev/shm/dagrun-2434217-w2", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 5
clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, {tv_sec=286860, tv_nsec=691876365}, NULL) = ? ERESTARTNOHAND (To be restarted if no handler)
--- SIGTERM {si_signo=SIGTERM, si_code=SI_USER, si_pid=2434216, si_uid=1000} ---
rt_sigaction(SIGTERM, {sa_handler=SIG_DFL, sa_mask=[], sa_flags=SA_RESTORER|SA_ONSTACK, sa_restorer=0x798e9c645cb0}, {sa_handler=0x707980, sa_mask=[], sa_flags=SA_RESTORER|SA_ONSTACK, sa_restorer=0x798e9c645cb0}, 8) = 0
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 5
getdents64(5, 0x3c0dab10 /* 6 entries */, 32768) = 216
getdents64(5, 0x3c0dab10 /* 0 entries */, 32768) = 0
unlink("/dev/shm/dagrun-2434217-w2")    = 0
unlink("/dev/shm/dagrun-2434217-w1")    = 0
unlink("/dev/shm/dagrun-2434217-w0")    = 0
exit_group(1)                           = ?
```

Step by step:

1. **`with owned() as prefix:` starts the generator.** Its first statement, `sweep()`, lists
   `/dev/shm`.
   - It finds 3 entries: `.`, `..` and another program's file.
   - No name has a coordinator's pid, so there is no `kill` and no `unlink`.
2. **`signal.signal(signal.SIGTERM, terminate)` is one `rt_sigaction`.**
   - The new action points at `0x707980`, inside the `python3` program. That is CPython's C-level
     handler, which `signal.signal` installs for every signal given a Python handler; `terminate`
     runs later.
   - The old action, `SIG_DFL`, is the default: end the process.
   - `signal.signal` returns the old handler as `signal.SIG_DFL`, kept in `previous`.
3. **The generator yields `"dagrun-2434217-"`,** which the `with` statement binds to `prefix`. The body
   creates three segments with it: three `openat` calls with `O_CREAT|O_EXCL`.
4. **The body sleeps in `clock_nanosleep`, and `SIGTERM` arrives.**
   - **The kernel interrupts the sleep.** strace shows `ERESTARTNOHAND`, "restart if there is no
     handler". There is one, so the call fails with `EINTR`, and the kernel runs the C handler, which
     only records that `SIGTERM` came.
   - **Python runs `terminate`.** `time.sleep` sees `EINTR` and asks Python to run pending signal
     handlers. That calls `terminate(15, frame)`, which raises `SystemExit(143)` out of
     `time.sleep`.
5. **The exception unwinds into `owned()`.**
   - Leaving the `with` block passes the exception into the generator, at its `yield`. So the
     generator's `finally` runs.
   - It first restores `SIG_DFL`: the second `rt_sigaction`.
   - Then `delete(2434217)` lists `/dev/shm` and unlinks the three segments.
6. **`SystemExit(143)` continues outward.** `owned()` does not swallow it.
   - The script catches it to report it. A real coordinator would let it reach the top of the
     program, and Python would exit with status 143.
   - Here the forked child ends with `os._exit(1)`: the single `exit_group(1)`.

## The code, line by line

```python
import contextlib
import os
import re
import signal
```

`contextlib` provides the decorator that turns a generator into a context manager. `signal` installs
the `SIGTERM` handler.

### `terminate`

```python
def terminate(signum, frame):
    """Handle SIGTERM as Python handles Ctrl-C: by raising, so that cleanup code runs on the way out."""
    raise SystemExit(128 + signum)
```

- **The signature.** A Python signal handler receives the signal number and the frame that was
  running.
- **Why the default would lose the segments.** Without a handler, `SIGTERM` ends the process inside
  the kernel, and no `finally` block runs.
- **Raising makes `SIGTERM` behave like Ctrl-C.** Python's default `SIGINT` handler raises
  `KeyboardInterrupt`. `terminate` raises `SystemExit` in the same way, so both unwind through every
  `finally` and `with` block.
- **Why `SystemExit`.** It is what `sys.exit()` raises, and Python exits quietly with its code if
  nothing catches it.
- **The code, 128 + 15 = 143,** is how shells report a process ended by signal 15.
- **Why not an `Exception` subclass.** `SystemExit` and `KeyboardInterrupt` derive from
  `BaseException`, not `Exception`. So `except Exception:` blocks let them through, such as the one in
  `serve()` that reports a failed task ([007](007-forked-workers.md)).

### `owned`

```python
@contextlib.contextmanager
def owned():
    """Run a coordinator's work: sweep first, then yield the prefix to name this coordinator's segments.

    However the work ends, by returning, raising, Ctrl-C (SIGINT) or SIGTERM, every segment with the
    prefix is deleted. SIGKILL runs nothing: the next coordinator's sweep deletes those segments.
    """
```

`@contextlib.contextmanager` wraps the generator so that `with owned() as prefix:` works:

- **Entering** runs the generator up to its `yield`, and the yielded value becomes `prefix`.
- **Leaving normally** resumes the generator after the `yield`. It must then finish.
- **Leaving with an exception** throws that exception into the generator at the `yield`. A `finally`
  around the `yield` therefore runs whichever way the block ends.
- **The exception keeps going.** It continues once the generator has finished, unless the generator
  swallowed it, which `owned()` never does.

```python
    sweep()
    pid = os.getpid()
```

- **Sweep before anything else,** so that a run starts with the RAM of earlier crashed runs given
  back.
- **The pid is read once.** The `finally` deletes by this value. So does the prefix that every
  segment of the run is named with.

```python
    previous = signal.signal(signal.SIGTERM, terminate)
```

- **What `signal.signal` does.** It installs `terminate` for `SIGTERM` and returns the handler it
  replaces, usually `signal.SIG_DFL`.
- **It works only in the main thread.** Python runs signal handlers in the main thread only, and
  `signal.signal` raises `ValueError` if called from any other. The coordinator is single-threaded by
  design (DESIGN.md).
- **Nothing is installed for `SIGINT`.** Python's default handler already raises
  `KeyboardInterrupt`.

```python
    try:
        yield f"dagrun-{pid}-"
    finally:
        signal.signal(signal.SIGTERM, previous)
        delete(pid)
```

- **The `yield` is where the coordinator's work runs.** The `finally` runs when the work ends, by any
  of the four ways above.
- **The handler is restored first,** so the process goes back to the state it had before `owned()`.
- **`delete(pid)` removes every segment with the prefix.** That includes those the coordinator's
  workers wrote, since they name segments with the same prefix.
- **A signal during the `finally` can cut the deletion short.** For example, a second Ctrl-C raises
  `KeyboardInterrupt` in the middle of `delete`, and some segments stay. The next coordinator's sweep
  removes them, because this pid will be dead by then.

### Workers forked inside `owned()`

- **A worker inherits `terminate`.** It also inherits the coordinator's stack, including the
  suspended `owned()` generator and its `finally`. A forked child gets a copy of the whole process.
- **A worker never runs that `finally`, by design.** `start_worker` ends every child with `os._exit`
  in its own `finally` ([007](007-forked-workers.md)), which leaves without unwinding the copied stack.
- **Checked** (`work/owned-worker-sigterm-8411049.txt`): a worker sent `SIGTERM` raised `SystemExit`
  in `serve()`, which does not catch it, and exited with code 1. The coordinator's segment was still
  there.

## The tests

### The helpers

```python
def coordinator(body):
    """Fork a coordinator that makes three segments under owned(), then runs body; return its pid once
    the segments exist. It exits with 1 if body raised, else 0, or 2 if SIGTERM's handler stayed changed.
    """
    ready_r, ready_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        status = 1
        try:
            with owned() as prefix:
                for worker in range(3):
                    pathlib.Path(SHM, f"{prefix}w{worker}").touch(mode=0o600, exist_ok=False)
                os.write(ready_w, b"r")
                body()
            status = 0 if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL else 2
        finally:
            os._exit(status)
    os.close(ready_w)
    os.read(ready_r, 1)  # end of file instead, if the child died first
    os.close(ready_r)
    return pid
```

- **A child plays the coordinator,** so that signals and exits hit it and not the test runner.
- **The pipe is a handshake.** The parent returns only once the three segments exist, so a signal
  sent afterwards finds them.
- **The parent closes its copy of `ready_w` first.** If the child dies before writing, `os.read` then
  sees end of file instead of waiting forever: the child's copy was the last writer.
- **The exit code says how the work ended:** 0 for a normal return, 1 for anything raised, including
  `KeyboardInterrupt` and `SystemExit`, and 2 if `owned()` left its `SIGTERM` handler in place.
- **`os._exit` in the `finally`** keeps the child from returning into the test runner's code, as in
  every fork in this project.

```python
def segments_of(pid):
    return sorted(name for name in os.listdir(SHM) if name.startswith(f"dagrun-{pid}-"))
```

`segments_of` returns one coordinator's segments in a fixed order, so lists compare equal.

```python
    def finish(self, pid, sig=None):
        """Send sig, if given, then reap the coordinator: return its exit code and the segments it left."""
        self.addCleanup(delete, pid)  # if the test fails, its segments must still go
        if sig is not None:
            os.kill(pid, sig)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), segments_of(pid)
```

- **`addCleanup(delete, pid)`** removes the coordinator's segments even when an assertion fails.
- **`os.waitstatus_to_exitcode`** turns `waitpid`'s raw status into an exit code, or into minus the
  signal number for a process a signal killed: −9 after `SIGKILL`.

### The two tests

```python
    def test_a_coordinator_deletes_its_segments_however_it_ends(self):
        ...
        for body, sig, code in ((succeed, None, 0), (fail, None, 1), (wait, signal.SIGINT, 1),
                                (wait, signal.SIGTERM, 1)):
            with self.subTest(body=body.__name__, sig=sig):
                self.assertEqual(self.finish(coordinator(body), sig), (code, []))
```

- **The four ways to end the work.** Each must exit with its code and leave no segment.
- **`subTest`** reports each case separately, so one failure does not hide the others.
- **`wait` sleeps 60 s** to give the signal something to interrupt.
  - Record 014 found that a signal arriving just before a blocking call starts is handled only when
    the call ends.
  - For these tests that would mean a 60 s wait, not a failure.
  - It never happened in 200 coordinators run as the test runs them.

```python
    def test_the_next_coordinator_sweeps_what_a_killed_one_left(self):
        pid = coordinator(lambda: time.sleep(60))
        left = [f"dagrun-{pid}-w0", f"dagrun-{pid}-w1", f"dagrun-{pid}-w2"]
        self.assertEqual(self.finish(pid, signal.SIGKILL), (-signal.SIGKILL, left))
        self.assertEqual(self.finish(coordinator(lambda: None)), (0, []))
        self.assertEqual(segments_of(pid), [])
```

1. **A crash leaves everything.** `SIGKILL` cannot be caught, so the coordinator dies with code −9
   and all three segments are left.
2. **The next coordinator's start removes them.** Its `sweep()` sees `dagrun-<pid>-...` for a pid
   that `kill(pid, 0)` reports as gone (`finish` has reaped it), and deletes them.
3. **The new coordinator ends cleanly,** leaving none of its own.

### Seeded bugs

All six were caught:

| Bug | Caught by |
| --- | --- |
| No `SIGTERM` handler installed | the first test: `SIGTERM` killed the child, code −15, segments left |
| `delete(pid)` only after a normal return, not in `finally` | the first test: the error and signal cases left segments |
| No `sweep()` at the start | the second test: the killed coordinator's segments stayed |
| The handler not restored | both tests: exit code 2 |
| `terminate` calling `os._exit` instead of raising | the first test: no cleanup ran |
| Deleting `os.getppid()`'s segments instead of its own | both tests |

## What it costs

Record 014 measured these, on CPU 3:
- **`SIGTERM` or Ctrl-C to a coordinator holding 1,000 segments of 64 KiB:** it is reaped, with none
  left, 7.4–7.5 ms after the `kill`. That is 1.08–1.10× a minimal Python handler and about 1.2× the
  ideal (an estimate), and nearly all of it is the kernel freeing pages.
- **After `SIGKILL`:** the next startup's sweep does the same work in 7.6–7.7 ms.
- **Entering and leaving `owned()`** costs 9 µs per run.

## How to verify it yourself

```sh
python3 -m unittest tests.test_segments -v
python3 work/owned_trace_8411049.py
strace -ff -o work/strace-owned -e trace=rt_sigaction,openat,getdents64,unlink,clock_nanosleep,exit_group \
    python3 work/owned_trace_8411049.py       # then read the coordinator's work/strace-owned.<pid>
python3 -c "import signal; print(signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))"
```

The last line prints `0 <built-in function default_int_handler>`: the defaults that `owned()` starts
from. `0` is `signal.SIG_DFL`, the kernel's default for `SIGTERM`. Python's own handler for `SIGINT`
raises `KeyboardInterrupt`.

## How it fits the project

- **Milestone 2's cleanup check now passes** for a coordinator that runs under `owned()`: no segment
  is left after a normal end, an error, Ctrl-C or `SIGTERM`, and the next start removes what a crash
  left. The PROGRESS table lists it.
- **What remains of milestone 2 is the transfer benchmark.** It moves 100 MiB and 500 MiB by
  descriptor and by `multiprocessing.Queue`. Its result decides whether readers keep mapping blocks
  or switch to `pread` (record 011).
- **Milestone 3 builds the coordinator's real event loop.** That loop will run inside `owned()` and
  register a `signal.set_wakeup_fd` socket, so that a signal arriving just before `epoll_wait` cannot
  wait for the next reply from a worker (record 014).

## A question to reason through

A user presses Ctrl-C while a coordinator runs a pool of four workers in a terminal. The terminal
sends `SIGINT` to every process in the foreground process group: the coordinator and all four workers.
What does each worker do, and which `finally` blocks run in it? What does the coordinator do? Then
suppose a worker is halfway through writing a new segment when the coordinator's `delete(pid)` runs.
Can that segment survive the run, and what removes it in the end?
