# Explanation 074: one selector per pool, and waiting for answers

**Commit explained:** `fb65d11` "Keep one selector in the pool and let callers wait for answers"
(commit 205), the first commit of milestone 5.
- **`dagrun/scheduler.py`:**
  - `Pool.__init__` makes one selector after forking the workers;
  - `close` closes it;
  - the new `answers` waits on it;
  - `map` uses `answers`.
- **`tests/test_scheduler.py`:** a test of `answers`, and a check that no worker holds the selector.

## Why it exists

Until now `Pool.map` was the only way to run tasks. It made a selector (explanation 009) on entry, ran one
batch of tasks to the end and closed the selector on return. Every stage was one `map` call, so a stage
could start only when the one before had finished.

Milestone 5 needs a scheduler that keeps tasks of several stages in flight. When a worker dies, it must
rerun what that worker held while other tasks still run. Two things follow:
- **The waiting must span calls.** The scheduler sends tasks, waits for whatever answers come, decides,
  sends more and waits again. `answers()` is that one wait, returned to the caller.
- **The pool must own the selector.** A dead worker's replacement must join the set of sockets being
  waited on. Only the pool forks workers, so only the pool should register them.

`map` keeps its behaviour and becomes a loop over `answers()`.

## A concrete input, traced

`work/answers_trace_fb65d11.py` does the following, with its stdout in `work/answers-trace-fb65d11.txt`
and its system calls in `work/strace-074-808454e.txt` and `work/strace-074-fb65d11.txt`:
1. It makes `Pool(lambda task: task * 2, 2)`.
2. It runs `map([1, 2])` and then `map([3])`.
3. It sends tasks 10 and -1, with task ids 7 and 8, to the first worker, sleeps 0.5 s and calls
   `answers()` once.

```
CODE=work/code-fb65d11 strace -o work/strace-074-fb65d11.txt \
    -e trace=epoll_create1,epoll_ctl,epoll_wait,close,write python3 work/answers_trace_fb65d11.py
```

The script writes markers to stderr with `os.write`, so they appear among the system calls. Before this
commit (`808454e`), each `map` builds and destroys its own epoll instance:

```
== map([1, 2])
epoll_create1(EPOLL_CLOEXEC)            = 5
epoll_ctl(5, EPOLL_CTL_ADD, 3, {events=EPOLLIN, data=0x791a00000003}) = 0
epoll_ctl(5, EPOLL_CTL_ADD, 4, {events=EPOLLIN, data=0x791a00000004}) = 0
epoll_wait(5, [{events=EPOLLIN, data=0x791a00000004}, {events=EPOLLIN, data=0x791a00000003}], 2, -1) = 2
close(5)                                = 0
== map([3])
epoll_create1(EPOLL_CLOEXEC)            = 5
epoll_ctl(5, EPOLL_CTL_ADD, 3, ...) = 0
epoll_ctl(5, EPOLL_CTL_ADD, 4, ...) = 0
epoll_wait(5, [{events=EPOLLIN, data=0x791a00000004}], 2, -1) = 1
close(5)                                = 0
```

After it, `Pool()` builds the epoll instance once, after both forks, and each later wait is one
`epoll_wait`:

```
== Pool(double, 2)
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [3, 4]) = 0
clone(...) = 2618164                          # worker A
openat(AT_FDCWD, "/proc/self/stat", O_RDONLY) = 5
read(5, "2618163 (python3) R ...", 1024) = 295
close(5)                                = 0
close(4)                                = 0   # A's end, which only A keeps
socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [4, 5]) = 0
clone(...) = 2618165                          # worker B
...                                           # /proc/self/stat again, on fd 6, then close(5)
epoll_create1(EPOLL_CLOEXEC)            = 5
epoll_ctl(5, EPOLL_CTL_ADD, 3, {events=EPOLLIN, data=0x753600000003}) = 0
epoll_ctl(5, EPOLL_CTL_ADD, 4, {events=EPOLLIN, data=0x753600000004}) = 0
== map([1, 2])
epoll_wait(5, [{events=EPOLLIN, data=0x753600000004}, {events=EPOLLIN, data=0x753600000003}], 2, -1) = 2
== map([3])
epoll_wait(5, [{events=EPOLLIN, data=0x753600000004}], 2, -1) = 1
== send 10 and -1 to one worker, sleep 0.5 s, answers()
epoll_wait(5, [{events=EPOLLIN, data=0x753600000003}], 2, -1) = 1
== close()
close(5)                                = 0   # the selector
close(4)                                = 0
```

The `openat` of `/proc/self/stat` after each `clone` comes from CPython 3.12 and later, not from dagrun.
After forking, CPython counts the parent's threads (field 20 of that file), to warn when a process with
threads forks. It shows in the trace with `-e trace=openat,read` added (`work/strace-074-open.txt`).

Step by step, from fd 3 (worker A's socket) and fd 4 (B's):

1. **`map([1, 2])`.** `todo = [(1, 2), (0, 1)]`, reversed so that `pop()` takes task 0 first, and
   `idle = [sock3, sock4]`.
   - Task 0 goes to `idle.pop()`, which is B (fd 4), and task 1 goes to A.
   - `answers()` blocks in `epoll_wait` until both are readable, then reads one frame from each:
     `[(sock4, 0, True, 2), (sock3, 1, True, 4)]`.
   - `map` stores `results = [2, 4]` and makes both workers idle again.
2. **`map([3])`.** It sends task 0 to B. `epoll_wait` reports only fd 4, so `answers()` returns
   `[(sock4, 0, True, 6)]`.
3. **The two tasks for A.** By the time `answers()` runs, A has sent both replies. One `recv` reads both
   frames, and `Receiver.receive()` returns both.
   - So one `epoll_wait` and one call give `[(sock3, 7, True, 20), (sock3, 8, True, -2)]`.
   - The script prints them with A's pid in place of the socket:
     `[(2618123, 7, True, 20), (2618123, 8, True, -2)]`.

Last, `/proc/<pid>/fd` of each worker lists stdin, stdout, stderr and its own socket. No worker holds
`anon_inode:[eventpoll]`, which is how the kernel names an epoll instance.

A worker forked while a selector exists (the trace's last step, `start_worker` inside a `with` block)
does hold one:

```
a worker forked after a selector exists: ['/dev/null', '.../answers-trace-fb65d11.txt',
    'anon_inode:[eventpoll]', 'socket:[22791682]', 'socket:[22798458]']
```

## The code, line by line

### `__init__` (`dagrun/scheduler.py:25-27`)

```python
self.selector = selectors.DefaultSelector()  # made after the forks, so no worker holds a copy
for sock in self.workers:
    self.selector.register(sock, selectors.EVENT_READ)
```

- **`selectors.DefaultSelector`** is the best mechanism the platform has: `EpollSelector` on Linux.
  - Making one calls `select.epoll()`, which is `epoll_create1(EPOLL_CLOEXEC)`.
  - An epoll instance is a kernel object reached through a file descriptor, fd 5 above.
- **`register(sock, EVENT_READ)`** is `epoll_ctl(EPOLL_CTL_ADD, fd, EPOLLIN)`: "wake me when this socket
  has bytes to read, or its other end is closed".
  - The selector also keeps a `SelectorKey(fileobj, fd, events, data)` per socket in a dict keyed by fd.
  - `select()` uses it to turn the fds epoll reports back into the socket objects.
- **Why after the forks.** `fork` copies the parent's whole table of file descriptors into the child.
  - `start_worker` (explanation 007) has each child close the sockets it is told about: its own pair's
    other end and the coordinator's ends of earlier workers' pairs. It knows nothing of a selector.
  - Made before the loop, the epoll fd would be inherited by every worker and kept open for its whole
    life, as the last trace step shows.
  - It would not break `select()`. Registrations belong to the epoll instance and refer to the
    coordinator's sockets, which the children close. But it is a file no worker should hold, and it keeps
    the epoll instance alive until every worker exits.
  - `EPOLL_CLOEXEC` does not help: it closes the fd at `exec`, and workers never exec.
- **The next commit forks replacement workers after the selector exists.** So it will hand the selector
  to `start_worker` with the sockets, for the child to close.

### `close` (`dagrun/scheduler.py:31`)

`self.selector.close()` closes the epoll fd (`close(5)` above), before the sockets are closed and the
workers reaped.
- Closing an `EpollSelector` twice is harmless: it closes an already-closed `select.epoll` and clears a dict.
- That matters because the tests register `pool.close` as a cleanup and some also call it themselves.

### `answers` (`dagrun/scheduler.py:38-42`)

```python
return [(key.fileobj, *answer) for key, _ in self.selector.select()
        for answer in self.workers[key.fileobj][1].receive()]
```

- **`self.selector.select()`** has no timeout, so it is `epoll_wait(5, ..., -1)`. It sleeps until at
  least one registered socket is readable, then returns a list of `(SelectorKey, events)`.
  - A socket is readable when bytes have arrived or when its peer has closed: a worker that exited or was
    killed.
- **`self.workers[key.fileobj][1]`** is that worker's `Receiver` (explanation 006). `receive()` makes one
  `recv` into its reused buffer and returns every frame that is now complete, unpickled.
  - That is no frames when only part of a large result has arrived, and two when two replies came
    together, as in step 3.
  - At end of file, `receive()` raises `EOFError`, which leaves `answers()`. So `map` still raises for a
    dead worker, as `test_a_dead_worker_raises_instead_of_hanging` expects. Telling a death apart is the
    next commit.
- **`(key.fileobj, *answer)`** puts the socket in front of each `(task_id, ok, value)`.
  - `map` needs it to make that worker idle again.
  - The coming scheduler needs it to know which worker, and so which pid, ran the task.
  - The `*` in a tuple display (PEP 448) compiles to `BUILD_LIST 1`, `LIST_EXTEND 1` and
    `CALL_INTRINSIC_1 INTRINSIC_LIST_TO_TUPLE`. That costs 68 ns, against 29 ns for writing out three
    indexes (record 057).
- **The comprehension has two `for` clauses.** The left one is the outer loop, as in nested `for`
  statements.
  - Since Python 3.12 (PEP 709) a comprehension runs inline in its function's frame, not as a hidden
    function. `dis` shows `LOAD_FAST_AND_CLEAR` saving `key`, `_` and `answer` and restoring them after,
    with no `MAKE_FUNCTION` and no call:

```
  41   LOAD_FAST_BORROW 0 (self); LOAD_ATTR (selector); LOAD_ATTR (select + NULL|self); CALL 0; GET_ITER
       LOAD_FAST_AND_CLEAR 1 (key); LOAD_FAST_AND_CLEAR 2 (_); LOAD_FAST_AND_CLEAR 3 (answer); SWAP 4
  L1:  BUILD_LIST 0; SWAP 2
  L2:  FOR_ITER (to L5); UNPACK_SEQUENCE 2; STORE_FAST_STORE_FAST (key, _)
  42   LOAD_FAST_BORROW 0 (self); LOAD_ATTR (workers); LOAD_FAST_BORROW 1 (key); LOAD_ATTR (fileobj)
       BINARY_OP 26 ([]); LOAD_SMALL_INT 1; BINARY_OP 26 ([]); LOAD_ATTR (receive + NULL|self); CALL 0
       GET_ITER
  L3:  FOR_ITER (to L4); STORE_FAST 3 (answer)
  41   LOAD_FAST_BORROW 1 (key); LOAD_ATTR (fileobj); BUILD_LIST 1; LOAD_FAST_BORROW 3 (answer)
       LIST_EXTEND 1; CALL_INTRINSIC_1 6 (INTRINSIC_LIST_TO_TUPLE); LIST_APPEND 3; JUMP_BACKWARD (to L3)
```

(Each line here joins several lines of the `dis` output; the full listing is printed by
`python3 -c "import dis, sys; sys.path.insert(0, 'work/code-fb65d11'); from dagrun.scheduler import Pool; dis.dis(Pool.answers)"`.)

- **It returns a list, not a generator.** So everything one wait read has been taken out of the Receivers
  when the call returns, and the caller can send new tasks while it handles the answers.

### `map` (`dagrun/scheduler.py:44-56`)

The loop is the one explanation 009 traced, without the `with selectors.DefaultSelector()` block. The
socket an answer came on is now its first field, where it was `key.fileobj`.

## What it gains

Record 057 measured it against `be3516e`, as an A/B:
- **Maps of one tiny task per worker:** 1.44–1.45× as fast with 1 worker (25.08 / 24.45 → 17.41 /
  16.90 µs) and 1.42–1.48× with 4 (41.75 / 40.41 → 28.28 / 28.36 µs).
  - Record 006's raw dispatcher costs the same 7.4–7.8 and 10.8–11.3 µs more when it makes a selector
    per map.
  - That is 2.5 and 1.7 times what making and closing one costs in a tight loop, for a reason left
    unexplained.
- **Long maps and the reference job:** no change. The job runs 3 maps, so it saves about 0.04 ms.

The gain is a side effect. The reason is the scheduler of the next commits.

## The tests

**`test_answers_waits_for_a_worker_and_returns_every_answer_one_read_completes`** (`tests/test_scheduler.py:39`)
does step 3 of the trace:
- It sends `(7, 10)` and `(8, -1)` to the first worker and sleeps 0.5 s, so both replies are in the
  socket's buffer before the read.
- It expects exactly `[(first, 7, True, 20), (first, 8, True, -2)]` from one call.
- Then it sends `(9, 4)` to the second worker and expects `[(second, 9, True, 8)]`. That shows the call
  blocks until a worker answers, rather than returning an empty list.

The first version of this test sent one task to each worker and looped until it had two answers. A
seeded bug that returned only the first answer of each read (`receive()[:1]`) survived it, since one task
per worker never puts two frames in one read. The sleep and the two tasks on one worker are what catch it.

**`test_no_worker_holds_the_coordinators_end_of_any_pair_or_its_selector`** (`tests/test_scheduler.py:49`)
adds `anon_inode:[eventpoll]` to the names that no worker's `/proc/<pid>/fd` may contain.

Five bugs were seeded into `dagrun/scheduler.py`, and all are caught:

| Seeded bug | Caught by |
| --- | --- |
| The selector made before the forks, registering each worker as it is forked | the fd test |
| `None` in place of each answer's socket | 10 tests: the new `answers` test, and every test whose `map` has more tasks than workers, so that it later sends a task to `None` |
| Only the first answer of each read kept | the new `answers` test |
| A worker never made idle again | the suite's hang: `map` waits for answers that will never come |
| Failed tasks ignored | the failed-task tests |

## How to verify it yourself

- **Run the tests:** `python3 -m unittest tests.test_scheduler -v`. Then
  `python3 -m unittest discover -s tests` should run 101 tests.
- **Trace the system calls:** run the `strace` command above with `CODE=work/code-808454e` and with
  `CODE=work/code-fb65d11`, and count `epoll_create1` between the markers. That is one per `map` before,
  and one in `Pool()` after.
- **See what a late fork inherits:** in Python, make a `selectors.DefaultSelector()`, then call
  `dagrun.workers.start_worker(abs)`. List `/proc/<pid>/fd` of the child it returns, then close its socket
  and `os.waitpid` it.
- **Time it:** `CODE=work/code-fb65d11 python3 -u work/answers_probe_fb65d11.py`, against
  `CODE=work/code-808454e`.

## How it fits the project

- **Explanation 006:** the `Receiver`, whose one `recv` can complete several frames.
- **Explanation 007:** `start_worker`, which closes what each child inherits.
- **Explanation 009:** the epoll loop that `answers()` now holds.

The next commit keeps the `EOFError` from ending the run. `answers()` will report a dead worker as an
answer of its own, and the pool will reap it and fork a replacement into this same selector. After that,
the scheduler in `dagrun/lineage.py` commits one attempt per task and reruns what a dead worker lost.

## Questions to reason through

1. Suppose `__init__` made the selector before its loop, so all n workers inherited it. Would
   `select()` in the coordinator still see the workers' replies? Suppose worker 2 is killed while worker 1
   still holds a copy of the epoll fd. What does the kernel keep alive, and what does it free?
2. `answers()` reads every ready socket once. If one worker's result is 64 MiB, which arrives in many
   `recv`s, how many calls to `answers()` will that take? What do the calls return for that worker until
   the last piece arrives?
