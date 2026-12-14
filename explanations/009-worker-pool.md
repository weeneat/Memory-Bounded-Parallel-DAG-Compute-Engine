# Explanation 009: a pool of workers driven by one thread and epoll

**Commit explained:** `9ffd0c2` "Run tasks on a pool of forked workers" (commit 17). It added
`dagrun/scheduler.py`, with `TaskFailed` and `Pool`, and `tests/test_scheduler.py`. Neither has
changed since.

## The problem

[007](007-forked-workers.md) gave one worker. A job has many tasks and several workers, so something
must:

1. hand out tasks while workers are free;
2. collect each reply as soon as it arrives, from whichever worker sends it;
3. return the results in task order, whatever order they finished in;
4. stop at the first failure or at a dead worker.

The coordinator does this from **one thread**. It asks the kernel to wait on all the workers' sockets
at once, so it needs no thread per worker.

## A concrete input, traced with `strace`

`Pool(lambda t: (t * t, os.getpid()), 2).map([3, 4, 5])`, from `work/pool_trace_9ffd0c2.py`, run as
`strace -e trace=epoll_create1,epoll_ctl,epoll_wait,sendto,recvfrom,wait4,close python3
work/pool_trace_9ffd0c2.py .`

### `__init__`: two workers

```python
def __init__(self, handler, n):
    self.workers = {}  # each worker's socket -> (pid, Receiver)
    for _ in range(n):
        pid, sock = start_worker(handler, list(self.workers))
        self.workers[sock] = pid, Receiver(sock)
```

- **Worker A:** `start_worker(handler, [])` makes a pair, (3, 4) as descriptors, and forks. The parent
  closes 4 and keeps 3.
- **Worker B:** `start_worker(handler, [sock_A])` gets the free numbers (4, 5) and keeps 4. B is
  passed A's socket as `inherited`, so it closes its copy.

So `self.workers` is `{fd 3: (A, Receiver), fd 4: (B, Receiver)}`. A Python dict keeps insertion order.

### `map([3, 4, 5])`

```python
todo, idle = list(enumerate(tasks))[::-1], list(self.workers)  # pop() takes the first task
results = [None] * len(todo)
```

`todo` is `[(2, 5), (1, 4), (0, 3)]`, reversed so that `pop()`, which is fast at the end of a list,
takes task 0 first. `idle` is `[sock_A, sock_B]`, and `results` is `[None, None, None]`.

```python
with selectors.DefaultSelector() as selector:
    for sock in self.workers:
        selector.register(sock, selectors.EVENT_READ)
```

On Linux, `DefaultSelector` is `EpollSelector`. The `strace` shows `epoll_create1(EPOLL_CLOEXEC) = 5`,
then `epoll_ctl(5, EPOLL_CTL_ADD, 3, {events=EPOLLIN, ...})` and the same for 4: "tell me when 3 or 4
has something to read". An earlier `epoll_create1` came from importing `selectors`, which creates and
closes one epoll object to check that epoll works.

```python
while todo or len(idle) < len(self.workers):
    while todo and idle:
        send(idle.pop(), todo.pop())
```

The outer loop runs while tasks remain to be sent or any worker still owes a reply. The inner loop
pairs free workers with tasks:

```
sendto(4, "\0\0\0\22\200\5\225\7...K\0K\3\206\224.", 22, ...) = 22    task (0, 3) to B
sendto(3, "\0\0\0\22\200\5\225\7...K\1K\4\206\224.", 22, ...) = 22    task (1, 4) to A
```

`idle.pop()` takes the *last* idle worker, B, first. Each frame is 22 bytes: a header of `\0\0\0\22`
(18) and an 18-byte pickle of `(task_id, task)`. Now `idle` is empty and `todo` is `[(2, 5)]`.

```python
for key, _ in selector.select():  # sockets with bytes or end of file to read
    for task_id, ok, value in self.workers[key.fileobj][1].receive():
        if not ok:
            raise TaskFailed(f"task {task_id} failed:\n{value}")
        results[task_id] = value
        idle.append(key.fileobj)
```

```
epoll_wait(5, [{events=EPOLLIN, data=...0003}, {events=EPOLLIN, data=...0004}], 2, -1) = 2
recvfrom(3, "\0\0\0\32\200\5...K\1\210K\20J...", 262144, ...) = 30    A: (1, True, (16, pid A))
recvfrom(4, "\0\0\0\32\200\5...K\0\210K\tJ...", 262144, ...) = 30     B: (0, True, (9, pid B))
```

`epoll_wait` sleeps until a socket is readable; the `-1` means no timeout. In this run both replies
were already waiting, so it returned both. `select()` returns `(SelectorKey, events)` pairs, and
`key.fileobj` is the socket that was registered. `results` becomes `[9, 16, None]`, with the pids
alongside, and `idle` becomes `[sock_A, sock_B]`.

The next turn sends task 2 to `idle.pop()`, which is B. `epoll_wait` then reports only fd 4,
`recvfrom(4, ...)` delivers `(2, True, (25, pid B))`, and `idle` is full again. `todo` is empty, so the
loop ends. Leaving the `with` closes the epoll descriptor (`close(5)`), and `map` returns
`[(9, B), (16, A), (25, B)]`.

Which worker runs task 2 depends on timing. In another run, without `strace`, A replied first and got
it. The results are in the same order either way, because each is stored at `results[task_id]`.

### `close()`

```python
def close(self):
    for sock in self.workers:
        sock.close()
    for pid, _ in self.workers.values():
        os.waitpid(pid, 0)
    self.workers = {}
```

`close(3)` and `close(4)` give both workers end of file, so both exit at the same time. Then two
`wait4` calls (the system call behind `os.waitpid`) reap them, each with exit status 0. Closing every
socket *before* waiting means the workers shut down in parallel, not one after another.

## Design choices in these lines

- **One task in flight per worker.** A worker gets a new task only after replying, so faster workers
  get more tasks: the load balances itself. The cost is that a worker idles for one round trip between
  tasks, about 15 µs. That only matters for tasks shorter than about a millisecond.
- **Level-triggered epoll.** A socket stays "readable" while unread bytes remain. A 3 MB reply needs
  many `receive()` calls of up to 256 KiB each. Each call may return `[]`, and `epoll_wait` keeps
  reporting the socket until the whole frame is in. That is why `receive()` makes exactly one
  `recv_into` ([004](004-ipc-frames.md)): one slow worker can never block the others.
- **Failures stop `map`.** `TaskFailed` carries the worker's traceback. A dead worker's socket reports
  end of file, so `receive()` raises `EOFError`, and `map` stops instead of waiting forever. In both
  cases other workers may still owe replies, so the pool must be closed, not reused. A later
  robustness commit will make that automatic.

## The tests

- **`setUp`** installs a **watchdog**. `signal.setitimer(ITIMER_REAL, 10, 10)` sends this process
  `SIGALRM` every 10 seconds, and the handler raises `TimeoutError`. A signal interrupts a blocking
  system call such as `epoll_wait` or `waitpid`, so a hung test fails instead of stopping the whole
  suite. The timer **repeats** because a one-shot alarm was not enough: the cleanup of a hung test
  could block too. Two seeded bugs showed it, one taking 70 s and one 120 s to fail. The
  `addCleanup` calls restore the previous handler and stop the timer. `signal.signal` returns the
  previous handler, so one line both installs the new one and saves the old one for restoring.
- **Task order:** for 1–4 workers, 10 tasks come back in order, every worker ran at least one, and
  `map([])` returns `[]`. After `close`, `waitpid` raises `ChildProcessError`: the workers were reaped.
- **No worker holds the coordinator's end:** a socket's inode number identifies it, and
  `/proc/<pid>/fd/<n>` links to `socket:[inode]`. The test compares each worker's links with the inode
  numbers of the coordinator's sockets.
- **A 3,000,000-byte reply** arrives whole.
- **A failed task** raises `TaskFailed` with "task 2 failed:" and the worker's `ZeroDivisionError`.
- **A dead worker** raises `EOFError` instead of hanging.

**Eight seeded bugs, all caught:**
1. Forgetting `inherited`.
2. Storing results in completion order.
3. Not closing sockets in `close()`: the watchdog catches the hang.
4. Not reaping.
5. Ignoring failures.
6. Never marking a worker idle again: the watchdog catches the hang.
7. Leaving the loop as soon as `todo` is empty.
8. Making a new `Receiver` for every read, which loses partial frames. The 3 MB test was added for
   this one, which had survived the other tests.

## What it measured (record 006, quiet host)

| Workload | 1 worker | 2 workers | 4 workers |
| --- | --- | --- | --- |
| Tiny task `("tiny", i)`, per task | 15.7–15.8 µs | 7.75–8.05 µs | 5.79–5.90 µs |
| Coordinator CPU per tiny task | 9.01 µs | 7.20–7.37 µs | 5.81–5.92 µs |
| 64 spins of about 5.3 ms each | 366–383 ms | 185–186 ms | 93.7–95.2 ms |

- **Spins:** with four workers, 64 CPU-bound tasks ran **3.6–3.8×** faster than one process running
  them in turn (345.6–354.1 ms), and within 0–4% of four free-running forked processes.
- **Tiny tasks:** with four workers, the coordinator's CPU time per tiny task equals the wall time per
  task, so the coordinator is the bottleneck.

[010](010-pool-benchmarks.md) explains the benchmark.

## How to verify it yourself

```sh
python3 -m unittest tests.test_scheduler -v
python3 -c "
import os; from dagrun.scheduler import Pool
p = Pool(lambda t: (t * t, os.getpid()), 2); print(p.map([3, 4, 5])); p.close()"
```

## How it fits the project

`Pool.map` is the engine's first scheduler. The word count of milestone 1 will be one `map` over
`split_ranges` ([001](001-input-splits.md)), with each task reading its range by `read_blocks`
([003](003-block-reads.md)). Later milestones replace "one handler for all tasks" with stages of a DAG,
but the shape stays: one thread, epoll, one task in flight per worker.

## A question to reason through

In `map`, what goes wrong if `idle.append(key.fileobj)` is moved out of the inner `for` loop, so that
it runs once per readable socket instead of once per reply? Think of a `receive()` that returns `[]`.

**Answer, to check after trying:** a socket can be readable with only part of a frame, so `receive()`
returns `[]`. The worker would still be marked idle while it owes a reply, so it could be handed a
second task, which breaks "one task in flight". When its reply does arrive, the worker is appended
again, and `idle` holds it twice. Then `len(idle) < len(self.workers)` can turn false while another
worker still owes a reply: the loop ends early, and `results` keeps a `None`. Appending once per reply
keeps `idle` exact.
