# Explanation 075: reaping and replacing a dead worker

**Commit explained:** `107d069` "Reap and replace a dead worker and report its death" (commit 208).
- **`dagrun/scheduler.py`:**
  - the pool keeps its handler and cap;
  - it forks every worker through the new `start`;
  - the new `replace` reaps a dead worker and forks another;
  - `answers` reports a death as an answer of its own;
  - `map` raises it as `TaskFailed`.
- **`dagrun/workers.py`:** `start_worker`'s docstring now says the child also closes the selector.
- **`tests/test_scheduler.py`:**
  - a test kills two workers, one with a task left unread;
  - the descriptor test now covers a replacement;
  - the dead-worker test checks the message and the reaping.

## Why it exists

Before this commit a worker's death ended everything. Its socket became readable, `Receiver.receive()`
raised `EOFError`, and the error left `map` and with it the job.

DESIGN.md's flow step 7 asks for the opposite. A SIGKILLed worker is noticed at once, its outputs are
recomputed on "a freshly forked worker", and the job ends with the same SHA-256 as an undisturbed run.

This commit does the pool's half:
- notice the death;
- reap the process;
- fork its replacement into the same selector;
- tell the caller which socket died and how.

The other half, deciding what to rerun, needs lineage, which the pool does not have. That is the
scheduler's job in `dagrun/lineage.py`, next. `map` has no lineage either, so it still fails on a death,
now with a message naming the worker.

## A concrete input, traced

`work/death_trace_107d069.py` sets up the new test's scenario with markers for `strace`:
1. It makes a pool of 2 workers whose handler sleeps for its task's number of seconds. A has fd 4 and
   pid 2628267; B has fd 5 and pid 2628268. The selector is fd 3, made before the forks now.
2. It sends `(1, 60)` to A and `(2, 60)` to B and waits 0.2 s, so both have read their task and are
   asleep in `time.sleep`.
3. It sends `(3, 0)` to B. B is asleep, so those bytes stay in its socket, unread.
4. It SIGKILLs both workers and calls `answers()` until both deaths are reported.

```
CODE=work/code-107d069 strace -o work/strace-075.txt \
    -e trace=kill,epoll_wait,epoll_ctl,recvfrom,wait4,socketpair,clone,close,write \
    python3 work/death_trace_107d069.py
```

```
kill(2628267, SIGKILL)                  = 0
kill(2628268, SIGKILL)                  = 0
== answers() call 1
epoll_wait(3, [{events=EPOLLIN|EPOLLHUP, data=0x7aea00000004}], 2, -1) = 1
--- SIGCHLD {si_code=CLD_KILLED, si_pid=2628267, si_status=SIGKILL} ---
--- SIGCHLD {si_code=CLD_KILLED, si_pid=2628268, si_status=SIGKILL} ---
recvfrom(4, "", 262144, 0, NULL, NULL)  = 0                                  # A: end of file
epoll_ctl(3, EPOLL_CTL_DEL, 4, ...)     = 0                                  # unregister
close(4)                                = 0
wait4(2628267, [{WIFSIGNALED(s) && WTERMSIG(s) == SIGKILL}], 0, NULL) = 2628267   # reap
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [4, 6]) = 0                # fd 4 again
clone(...) = 2628269                                                         # the replacement
epoll_ctl(3, EPOLL_CTL_ADD, 4, {events=EPOLLIN, data=0x7aea00000004}) = 0
== answers() call 2
epoll_wait(3, [{events=EPOLLIN|EPOLLERR|EPOLLHUP, data=0x7aea00000005}], 2, -1) = 1
recvfrom(5, 0x7aea7197e010, 262144, 0, NULL, NULL) = -1 ECONNRESET (Connection reset by peer)   # B
epoll_ctl(3, EPOLL_CTL_DEL, 5, ...)     = 0
wait4(2628268, [{WIFSIGNALED(s) && WTERMSIG(s) == SIGKILL}], 0, NULL) = 2628268
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [5, 6]) = 0
clone(...) = 2628270
epoll_ctl(3, EPOLL_CTL_ADD, 5, {events=EPOLLIN, data=0x7aea00000005}) = 0
```

(The `close` of each pair's other end and of B's socket, and CPython's `/proc/self/stat` read after each
`clone`, are left out here; they are in `work/strace-075.txt`.)

The script prints:

```
2 calls to answers(): [('A', None, False, 'worker 2628267 was killed by signal 9'),
                       ('B', None, False, 'worker 2628268 was killed by signal 9')]
new workers: [(4, 2628269), (5, 2628270)]; A's and B's sockets: -1, -1
map on the new workers: [0.01, 0]
TaskFailed: worker 2628269 exited with status 3
```

What to notice:

- **A and B die differently, as their sockets see it.**
  - A had read everything sent to it. When the kernel closed its end, the coordinator's end saw an
    orderly end: `EPOLLHUP` and a `recvfrom` of 0 bytes.
  - B still had `(3, 0)` unread. Linux's `unix_release_sock`, in `net/unix/af_unix.c`, then sets
    `ECONNRESET` as the peer's pending error. So the coordinator's end reports `EPOLLERR` and its next
    `recvfrom` fails with errno 104.
  - The first version of this commit caught only `EOFError`. A seeded bug's test run hit this case by
    timing chance: a worker killed before it had read its task. That is why the test now arranges both
    cases deterministically.
- **The first `epoll_wait` returned only A.** B's exit was not finished when the coordinator woke. The
  second call found it.
  - `answers()` returns what one wait finds, so a caller that wants both loops, as the test does.
- **The replacement gets the dead socket's fd number.** `socketpair` returns the lowest free numbers,
  and `close(4)` had just freed 4.
  - Python's selector keeps a dict keyed by fd number. Had `replace` closed the socket without
    `unregister`, the dict would still hold fd 4. `register` of the new fd 4 would then raise
    `KeyError: '4 (FD 4) is already registered'`. A seeded bug that skips `unregister` fails exactly so.
- **`wait4` shows the cause:** `WIFSIGNALED` and `WTERMSIG == SIGKILL`. Python turns that into -9 with
  `os.waitstatus_to_exitcode`, and the message says "killed by signal 9".
- **`SIGCHLD` arrives and nothing happens.** Python leaves its disposition at the default, which
  ignores it. The child stays a zombie until `wait4` reaps it.

## The code, line by line

### `__init__` and `start` (`dagrun/scheduler.py:20-30`)

```python
self.handler, self.cap, self.workers = handler, cap, {}  # each worker's socket -> (pid, Receiver)
self.selector = selectors.DefaultSelector()
for _ in range(n):
    self.start()

def start(self):
    pid, sock = start_worker(self.handler, [*self.workers, self.selector], self.cap)
    self.workers[sock] = pid, Receiver(sock)
    self.selector.register(sock, selectors.EVENT_READ)
```

- **The pool keeps `handler` and `cap`,** because a replacement must run the same handler under the same
  address-space cap as the worker it replaces.
- **Every fork goes through `start`,** the first n and each replacement alike.
- **Order reversed from commit 205.** Commit 205 made the selector after the forks so that no worker
  inherited it. A replacement is forked long after the selector exists, so that rule cannot hold any
  more.
  - Now the selector is made first, and every child closes its copy: `[*self.workers, self.selector]` is
    the `inherited` list.
  - `start_worker` (explanation 007) calls `.close()` on each item in the child. `EpollSelector.close()`
    closes the child's copy of the epoll fd and empties the child's copy of its dicts. The coordinator's
    epoll instance is untouched, since a closed copy drops only the child's reference to it.
- **`[*self.workers, self.selector]`** unpacks the dict's keys, the coordinator's ends of the live
  workers' sockets, into a new list and adds the selector.

### `replace` (`dagrun/scheduler.py:32-40`)

```python
pid, _ = self.workers.pop(sock)
self.selector.unregister(sock)
sock.close()
code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
self.start()
how = f"was killed by signal {-code}" if code < 0 else f"exited with status {code}"
return f"worker {pid} {how}"
```

- **`self.workers.pop(sock)`** removes the dead worker and returns its `(pid, Receiver)`. Dropping the
  `Receiver` frees its 256 KiB buffer.
- **`unregister` before `close`,** for the fd-number reason traced above.
- **`sock.close()`** closes the coordinator's end. After it `sock.fileno()` returns -1, which the test
  checks.
- **`os.waitpid(pid, 0)`** blocks until the child is a zombie and reaps it. It returns `(pid, status)`.
  - The end of file arrives in `exit_files`, a little before the kernel makes the process a zombie in
    `exit_notify`, so this wait is short.
  - Without it, every death would leave a zombie until the pool closed.
- **`os.waitstatus_to_exitcode`** (Python 3.9) decodes the status word: the exit code for a normal exit,
  or minus the signal number for a death by signal. SIGKILL becomes -9.
- **`self.start()`** forks the replacement and registers it, often at the same fd number.
- **It returns a sentence,** which `answers()` passes on and `map` raises.

### `answers` (`dagrun/scheduler.py:51-63`)

```python
answers = []
for key, _ in self.selector.select():
    sock = key.fileobj
    try:
        answers += [(sock, *answer) for answer in self.workers[sock][1].receive()]
    except (EOFError, ConnectionResetError):  # its end closed, with bytes unread if reset: it died
        answers.append((sock, None, False, self.replace(sock)))
return answers
```

- **The comprehension of commit 205 became a loop,** so each socket's read can be wrapped in its own
  `try`. One worker's death must not lose the answers another worker's read completed in the same wait.
- **`EOFError`** is what `Receiver.receive()` raises when `recv_into` returns 0 (explanation 004).
- **`ConnectionResetError`** is the `OSError` subclass for errno 104, `ECONNRESET`, raised by `recv_into`
  itself. Other `OSError`s still propagate, since nothing here explains them.
- **A death is reported as `(sock, None, False, how)`.**
  - `None` never names a real task: `map` uses list indexes and the scheduler will use attempt numbers.
  - The socket is the dead one, already closed, so the caller can find what it had given that worker.
- **A `try` costs nothing until it raises** (Python 3.11): the interpreter finds handlers from an
  exception table instead of pushing a block on entry. Record 058 shows the normal path unchanged.

### `map` (`dagrun/scheduler.py:73`)

`raise TaskFailed(value if task_id is None else f"task {task_id} failed:\n{value}")`: a death raises
"worker 2628269 exited with status 3", and a failed task keeps its old message.

The pool is still usable after either, but its other workers may hold answers to that `map`'s tasks. So
callers close it, as `run_stages` and the sort do in their `finally` blocks.

## What it costs

Record 058 measured 698.5–717.0 µs from SIGKILL to the death reported, reaped and replaced. That is
1.63–1.64× plain CPython's kill, `waitpid` and fork, and about 2.1× an estimated kernel ideal of
330 µs.
- **256 µs** is the victim's own exit. `exit_mm` unmaps its memory before `exit_files` closes its socket.
- **The replacement's `Receiver` costs 111–115 µs, not 5.** It zeroes a 256 KiB buffer on pages that the
  fork has just made copy-on-write: 78 minor faults, counted with `resource.getrusage().ru_minflt`.

## The tests

**`test_answers_reports_each_killed_worker_once_it_is_reaped_and_replaced`** (`tests/test_scheduler.py:49`)
is the traced scenario. It checks:
- the two death answers, as a set, since the order depends on which exit the kernel finishes first;
- that both pids are reaped: `os.waitpid(pid, WNOHANG)` raises `ChildProcessError` for a pid that is no
  longer this process's child;
- that both sockets are closed;
- that a `map` of two tasks completes on the two new workers, which shows they are registered.

**The descriptor test** (`tests/test_scheduler.py:68`) first SIGKILLs one of three workers and lets
`answers()` replace it. So the fourth worker is forked after the selector exists, and its
`/proc/<pid>/fd` must hold neither the selector nor any coordinator end.

**`test_a_map_fails_naming_a_worker_that_died_which_is_reaped_and_replaced`** (`tests/test_scheduler.py:88`):
- task 2 calls `os._exit(3)`;
- `map` must raise `TaskFailed` matching `^worker \d+ exited with status 3$`;
- the pid in the message must be reaped, and the pool must have 2 workers again.

It does not run another `map` on that pool. Task 3 may still be in flight on the other worker, and its
answer would be read as one of the next `map`'s.

Ten bugs were seeded into `dagrun/scheduler.py`, and all are caught:

| Seeded bug | Caught by |
| --- | --- |
| No `waitpid` | the killed-worker and `map` tests: the pid is still a child |
| No replacement | the same tests: one worker left |
| The replacement forked but not registered | the killed-worker and descriptor tests: their `map` hangs until the 10 s timer |
| The children keep the selector | the descriptor test |
| Only `ConnectionResetError` caught | every death by end of file |
| Only `EOFError` caught | the killed-worker test, through B's reset |
| No `unregister` | `register` of the reused fd number raises `KeyError` |
| The dead socket left open | the killed-worker test's `fileno()` check |
| The signal's sign not flipped | the message check, "signal -9" |
| `map` ignoring deaths | the `map` test, which gets `TypeError` from `results[None]` |

## How to verify it yourself

- **Run the tests:** `python3 -m unittest tests.test_scheduler -v`. Then
  `python3 -m unittest discover -s tests` should run 102 tests.
- **Watch two deaths:** run the `strace` command above, and compare `recvfrom`'s 0 for A with its
  `ECONNRESET` for B.
- **See the reset alone:** in Python, make `a, b = socket.socketpair()`, `a.send(b"x")` and `b.close()`
  without reading. Then `a.recv(1)` raises `ConnectionResetError(104, ...)`. If `b.recv(1)` reads the byte
  before `b.close()`, `a.recv(1)` returns `b""` instead.
- **Time a death:** `CODE=work/code-107d069 taskset -c 2-5 python3 -u work/death_probe_107d069.py`.

## How it fits the project

- **Explanation 004:** the frames and the `EOFError`.
- **Explanation 007:** `start_worker` and why a child closes what it inherits.
- **Explanation 009:** the epoll loop.
- **Explanation 074:** the selector this commit now creates first.

Next, `dagrun/lineage.py` builds on what this commit returns:
- the scheduler commits one attempt per task under its own spill prefix;
- it keeps each task's inputs and owning worker;
- on a death answer, it deletes what that worker owned and reruns only the lost partitions still needed.

## Questions to reason through

1. B's death showed `EPOLLERR` and `ECONNRESET` because `(3, 0)` was unread. Suppose instead the
   coordinator was in the middle of `send(b, …)` when B died. Which error would `sendall` raise, and why
   does Python raise it instead of dying of `SIGPIPE`? Where will the scheduler have to handle it?
2. `replace` forks the replacement before returning, while the caller has not yet seen the death. If the
   caller then sends work to every socket not in its `running` table, could the replacement get a task
   before the caller has handled the death? Does that matter?
