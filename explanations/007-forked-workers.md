# Explanation 007: forked workers that answer tasks over socket pairs

**Commit explained:** `7f4a4c7` "Fork workers that answer tasks over socket pairs" (commit 13). It
added `dagrun/workers.py`, with `start_worker` and `serve`, and `tests/test_workers.py`. Neither has
changed since.

## The problem

The engine needs processes that run Python code in parallel. Threads cannot do that, because CPython's
global interpreter lock lets one thread run bytecode at a time. A **worker** is a child process that:

1. receives `(task_id, task)` messages over a socket;
2. answers each with `(task_id, True, result)`, or with `(task_id, False, traceback)` if the task
   raised;
3. exits when the coordinator closes its end of the socket;
4. never runs any of the coordinator's code after it starts.

## A concrete input, traced

The first test calls `start_worker(lambda n: 10 // n)` and sends `(0, 5)`, `(1, 0)`, `(2, 2)`.

```python
def start_worker(handler, inherited=()):
    ours, theirs = socket.socketpair()
    pid = os.fork()
    if pid == 0:  # the child must never return into the coordinator's code
        status = 1
        try:
            for sock in (ours, *inherited):
                sock.close()
            serve(theirs, handler)
            status = 0
        finally:
            os._exit(status)
    theirs.close()
    return pid, ours
```

1. **`socket.socketpair()`** makes two connected sockets, for example file descriptors 3 (`ours`) and
   4 (`theirs`).
2. **`os.fork()`** asks the kernel to copy this process. Afterwards there are two processes running
   the same code from the same point. The only difference is the value `fork` returns: the child's
   process id in the parent, such as 41207, and 0 in the child. The child gets a copy of the
   parent's file descriptor table, so it also has descriptors 3 and 4, pointing at the same two
   sockets. Its memory is shared **copy-on-write**: both processes read the same physical pages until
   one of them writes to a page, and only then does the kernel copy that page.
3. **In the parent:** `pid` is 41207, so it skips the `if`, closes its copy of `theirs` and returns
   `(41207, ours)`.
4. **In the child:** `pid` is 0. It closes its copy of `ours`, plus any `inherited` sockets (none
   here), and calls `serve(theirs, handler)`.
5. **The test sends three frames.** In `serve`, `receiver.receive()` returns them, possibly all from
   one `recv_into`:
   - `(0, 5)`: `10 // 5` is 2, so the child sends `(0, True, 2)`.
   - `(1, 0)`: `10 // 0` raises `ZeroDivisionError`. The `except Exception` sends
     `(1, False, "Traceback (most recent call last): ... ZeroDivisionError: division by zero\n")`, as CPython 3.14 words it.
   - `(2, 2)`: the child sends `(2, True, 5)`.
6. **The test closes `sock`.** The child's next `recv_into` returns 0, so `receive` raises `EOFError`.
   `serve` returns, `status = 0`, and `finally` calls `os._exit(0)`.
7. **`exit_code(pid)`** waits for the exit and returns 0.

## Line by line

```python
def serve(sock, handler):
    receiver = Receiver(sock)
    while True:
        try:
            tasks = receiver.receive()
        except EOFError:
            return  # the coordinator closed its end: no more tasks
        for task_id, task in tasks:
            try:
                send(sock, (task_id, True, handler(task)))
            except Exception:  # report a failed or unpicklable result and keep serving
                send(sock, (task_id, False, traceback.format_exc()))
```

- **`receiver.receive()` blocks** in `recv_into` while no task is waiting, so an idle worker uses no
  CPU.
- **End of file is the stop signal.** There is no "stop" message. That also covers a coordinator that
  crashes: the kernel closes all of a dead process's descriptors, so its workers see end of file and
  exit too.
- **`except Exception`** covers two failures. The handler may raise, or `send` may fail to pickle the
  result: a lambda, for example. `pickle.dumps` runs before any byte is sent, so a pickling failure
  never leaves half a frame on the socket. `traceback.format_exc()` turns the exception being handled
  into the same text Python would print, and that string pickles.
- **`BaseException` is not caught**, so `SystemExit` and `KeyboardInterrupt` still end the worker.

Back in `start_worker`:

- **`status = 1` before `try`, and `os._exit(status)` in `finally`.** Whatever happens in the child,
  even an exception, it leaves through `os._exit`. If an exception escaped instead, the child would
  return from `start_worker` and carry on running the *coordinator's* code: a second copy of the
  coordinator, or of the test runner. `os._exit` ends the process at once. It skips `atexit` handlers,
  and it skips flushing `stdout` buffers the child inherited, which would otherwise print the parent's
  pending output twice. Exit code 0 means `serve` returned normally, and 1 means it did not.
- **Closing sockets is how a worker learns to stop.** The kernel delivers end of file to one end of a
  socket only when *every* descriptor for the other end is closed, in every process. So:
  - **The child closes `ours`.** Otherwise its own copy would keep the coordinator's end open, and the
    child would never see end of file.
  - **The child closes `inherited`.** Worker 2 is forked while the coordinator still holds `ours` for
    worker 1, so worker 2 starts with a copy of it. If worker 2 kept that copy, closing it in the
    coordinator would not stop worker 1.
  - **The parent closes `theirs`.** Otherwise the coordinator would keep the worker's end open, and a
    dead worker would not show up as end of file.

## The tests

- **`start()`** sets a 5-second timeout on the socket, so a lost reply fails the test instead of
  hanging it. It registers `reap` as a cleanup, which runs even when the test fails.
- **`reap()`** closes the socket. If the worker is still running, it kills it with `SIGKILL` and
  waits for it. An exited child stays a **zombie**, an entry in the process table, until its parent
  calls `waitpid`. Reaping removes it. `os.waitpid(pid, os.WNOHANG)` returns `(0, 0)` at once if the
  child has not exited.
- **`exit_code()`** uses `os.pidfd_open(pid)` (Linux 5.3+). It returns a file descriptor that becomes
  readable when the process exits, so `select` can wait for the exit *with a timeout*. `waitpid`
  alone cannot. `os.waitstatus_to_exitcode` turns the raw status into the exit code, or into −signal
  if a signal killed the child.
- **The three tests:**
  - the reply order and a reported failure;
  - closing one worker's socket stops that worker while a later worker that inherited it keeps running;
  - a worker that dies with `os._exit(3)` mid-task makes the coordinator's `receive` raise `EOFError`,
    with exit code 3.

## Seeded bugs

Four of five planted bugs were caught: catching nothing, so a failed task kills the worker; never
setting `status = 0`; not closing `inherited`; not closing `ours` in the child. The survivor removes
the parent's `theirs.close()`. CPython closes that socket anyway: `theirs` is a local variable, and when
`start_worker` returns, its last reference disappears and the socket object closes its descriptor. The
explicit close states the intent and does not depend on reference counting.

## What a worker costs

A worker's whole life, with fork, one task, exit and reap, takes 826–831 µs on the quiet host
(record 007). The cheapest Python version takes 590–591 µs, and a bare fork from Python takes
511–515 µs. [008](008-worker-benchmarks.md) explains where that time goes. Workers are therefore
started once and reused for many tasks, which is what the pool in [009](009-worker-pool.md) does.

## How to verify it yourself

```sh
python3 -m unittest tests.test_workers -v
python3 -c "
from dagrun.workers import start_worker; from dagrun.ipc import Receiver, send; import os
pid, sock = start_worker(lambda n: 10 // n); send(sock, (0, 5)); print(Receiver(sock).receive())
sock.close(); print(os.waitpid(pid, 0))"
```

It prints `[(0, True, 2)]` and then `(<pid>, 0)`.

## How it fits the project

The coordinator talks to every worker through `send` and `Receiver` ([004](004-ipc-frames.md),
[006](006-reused-receive-buffer.md)). Forking with `os.fork` rather than `multiprocessing`'s default
`forkserver` means a handler can be any function, even a lambda, because the child already holds
it in memory and nothing needs pickling. Later milestones add a memory cap per worker and
lineage-based recovery. For both, a dead worker must look like this: end of file and an exit status.

## A question to reason through

The coordinator forks worker A and then worker B, but B's `inherited` list is left empty. What
happens when the coordinator closes A's socket to stop A, and then waits for A with `os.waitpid`?

**Answer, to check after trying:** B still holds a copy of the coordinator's end of A's pair, so that
end stays open. A never sees end of file: it sleeps in `recv_into` forever, and the coordinator's
`waitpid` never returns. The second test catches exactly this. The `keep_inherited` seeded bug makes
it time out.
