# Explanation 021: capping a worker's memory

**Commit explained:** `f8256be` "Cap each worker's address space" (commit 53). It changed
`dagrun/workers.py`, `dagrun/scheduler.py`, `tests/test_workers.py` and `tests/test_scheduler.py`.

## What it is for

DESIGN.md's second milestone asks that "each worker sets `RLIMIT_AS` before running tasks" and that
"an over-cap allocation becomes a reported task failure". The point is to give each worker a memory
budget that the kernel enforces. Then a task that asks for too much is refused that allocation, and
the machine never runs out of memory.

## A concrete input, traced

`work/trace_cap_f8256be.py` repeats the new worker test with output. It starts a worker capped 64 MiB
above the coordinator's size and sends three tasks. Each task calls

```python
def allocate(n):
    return resource.getrlimit(resource.RLIMIT_AS), len(bytearray(n))
```

The tasks allocate 1,000 bytes, then 128 MiB, then 1,000 bytes. It printed:

```
coordinator VmSize 26,529,792 bytes; cap 93,638,656 bytes
0 True ((93638656, 93638656), 1000)
1 False MemoryError
2 True ((93638656, 93638656), 1000)
coordinator's own limit: (-1, -1)
```

Under `strace -ff -o work/strace-cap -e trace=prlimit64,mmap,brk`, which writes one file per process,
the worker made these calls from the moment it set the cap (`work/trace-cap-strace-f8256be.txt`; the
cap differs a little because `strace` itself changes the coordinator's size):

```
prlimit64(0, RLIMIT_AS, {rlim_cur=91440*1024, rlim_max=91440*1024}, NULL) = 0
mmap(NULL, 266240, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = 0x7bc4cd662000
prlimit64(0, RLIMIT_AS, NULL, {rlim_cur=91440*1024, rlim_max=91440*1024}) = 0
prlimit64(0, RLIMIT_AS, NULL, {rlim_cur=91440*1024, rlim_max=91440*1024}) = 0
mmap(NULL, 134221824, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = -1 ENOMEM (Cannot allocate memory)
brk(0x40df9000)                         = 0x38dfc000
mmap(NULL, 134352896, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = -1 ENOMEM (Cannot allocate memory)
prlimit64(0, RLIMIT_AS, NULL, {rlim_cur=91440*1024, rlim_max=91440*1024}) = 0
```

Step by step:

1. **The coordinator measures itself and sets the cap.** It has 26,529,792 bytes of address space
   (`VmSize`), so the test's cap is 26,529,792 + 64 × 2²⁰ = 93,638,656 bytes.
2. **`start_worker(allocate, cap=cap)` forks.** The child closes the coordinator's end of the socket
   pair, as before, then sees `cap is not None` and calls
   `resource.setrlimit(resource.RLIMIT_AS, (cap, cap))`.
   - That is the first `prlimit64`, with the new limit as its third argument.
   - glibc implements `setrlimit` and `getrlimit` with this one system call. Pid 0 means "this
     process". A `NULL` third argument means "only read".
3. **`serve()` makes its `Receiver`.** Its reused 256 KiB buffer is the worker's first new mapping
   under the cap: the `mmap` of 266,240 bytes. The worker's own machinery counts against the cap,
   as tasks do.
4. **Task 0 succeeds.** `getrlimit` (the second `prlimit64`) reads the cap back, and
   `bytearray(1000)` comes from memory the process already has, so no system call is needed. The
   reply is `(0, True, ((93638656, 93638656), 1000))`.
5. **Task 1 is refused memory.** After its `getrlimit`, `bytearray(128 MiB)` asks glibc's `malloc` for
   134,217,728 bytes plus a header, which glibc rounds up to 134,221,824, 32,768 pages.
   - **`mmap` would take the worker past the cap.** It holds about 25 MiB already, and 25 + 128 >
     89 MiB. The kernel refuses with `ENOMEM`.
   - **glibc tries two more ways.** It asks `brk` to extend the heap, and the kernel leaves the
     break where it was. Then it makes a last `mmap`, refused too.
   - **CPython raises `MemoryError`.** `malloc` returns `NULL`, and CPython turns that into the
     exception.
   - **`serve()` reports it.** Its `except Exception:` catches the `MemoryError` and sends
     `(1, False, traceback)`, whose last line is `MemoryError`.
   - **No page was touched,** so the refusal cost microseconds (record 012).
6. **Task 2 succeeds.** The worker is unharmed: the refused allocation never existed.
7. **The coordinator's own limit is still unlimited.** Its `getrlimit` returns `RLIM64_INFINITY`,
   which Python shows as `(-1, -1)`. Only the child set a cap.

## The code, line by line

### `dagrun/workers.py`

```python
import resource
```

`resource` is the standard library's wrapper for `getrlimit`, `setrlimit` and `getrusage`.

```python
def start_worker(handler, inherited=(), cap=None):
    """...
    is enough for that worker to see end of file and exit. cap, if given, limits the worker's address
    space to that many bytes, counting what it inherits from the coordinator: a task that allocates
    past it gets a MemoryError, which serve() reports like any other failure.
    """
```

- **`cap=None` keeps every earlier caller working unchanged.** `Pool`, the tests and the benchmarks
  pass nothing and get no limit.
- **The docstring names the trap: the cap counts what the worker inherits.** A forked child starts
  with a copy of the coordinator's whole address space: the interpreter, its libraries, its heap.
  So the cap must leave room above the coordinator's size. A cap below it would make the worker's
  next allocation fail before any task runs.

```python
            if cap is not None:  # the hard limit too, so that no task can raise it again
                resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
```

- **Where it runs.** These lines run only in the child, after the fork and before `serve()`.
  - Limits are inherited across `fork`. Setting the cap before the fork would cap the coordinator
    too; one of the seeded bugs does exactly that.
  - The coordinator needs no cap. It must stay alive to report what its workers did.
- **`RLIMIT_AS` limits the address space:** the total size of every mapping the process has. That is
  the `VmSize` line of `/proc/<pid>/status`, whether or not the pages are resident.
  - **The kernel checks it whenever a mapping is created or grows:** `mmap`, `brk`, `mremap`, and the
    stack growing.
  - **An allocation fails at once,** before a single page is used.
- **`(cap, cap)` sets the soft and the hard limit.**
  - The kernel enforces the soft limit.
  - A process may raise its own soft limit up to its hard limit.
  - An unprivileged process may lower its hard limit, but never raise it again.
  - So, with both set, nothing a task runs can lift the cap. In a capped child,
    `resource.setrlimit(resource.RLIMIT_AS, (-1, -1))` raises
    `ValueError: not allowed to raise maximum limit`.
- **If `setrlimit` itself raises,** the `try` around these lines makes the child exit with status 1.
  The coordinator then reads end of file, as for any worker that dies.

`serve()` is unchanged, and it is why this commit is so small. `MemoryError` is a subclass of
`Exception`, so the `except Exception:` that commit 13 wrote for any failing task already turns it
into a reply.

### `dagrun/scheduler.py`

```python
class Pool:
    """n forked workers that run one handler on each task they are given.

    cap, if given, limits each worker's address space to that many bytes (see start_worker).
    """

    def __init__(self, handler, n, cap=None):
        ...
            pid, sock = start_worker(handler, list(self.workers), cap)
```

`Pool` gives every worker the same cap. A failed task then reaches the caller as `TaskFailed`, with
the worker's traceback in its message ([009](009-worker-pool.md) explained that path).

## Why `RLIMIT_AS`, and not something else

- **`RLIMIT_DATA`** limits the heap and, since Linux 4.7, private writable mappings.
  `work/rlimit_kinds_53.py` gave a child 16 MiB of room under each limit and tried two 64 MiB
  allocations:

  ```
  RLIMIT_AS at 16 MiB above current use: bytearray refused (MemoryError: ); shared map refused (OSError: [Errno 12] Cannot allocate memory)
  RLIMIT_DATA at 16 MiB above current use: bytearray refused (MemoryError: ); shared map allowed
  ```

  A reader's window of a `/dev/shm` segment is a read-only shared map, so `RLIMIT_DATA` would never
  count it. The milestone's next check, a capped reader that cannot map a segment, needs `RLIMIT_AS`.
- **A cgroup's `memory.max`** counts resident pages, but past it the kernel's OOM killer kills a
  process. A task would end as a dead worker instead of a `MemoryError` the worker can report. It also
  needs a cgroup delegated to this user.
- **Checking memory from Python,** with `tracemalloc` or by reading `/proc`, is not enforced by the
  kernel. Memory allocated by C code bypasses it.

## The tests

### `tests/test_workers.py`

```python
def vm_size():
    """The bytes of address space this process has mapped: what RLIMIT_AS limits."""
    with open("/proc/self/status") as f:
        return next(int(line.split()[1]) * 1024 for line in f if line.startswith("VmSize:"))
```

- **What it reads.** `/proc/self/status` has a line like `VmSize:    25908 kB`; the helper returns
  that number times 1,024.
- **`next()` stops at the first match,** so it never reads the rest of the file.
- **Why the test measures instead of fixing a number.** The test suite's own size grows as modules
  load, so a fixed cap could one day fall below it. A cap 64 MiB above the current size always leaves
  the same room.

```python
    def test_a_capped_worker_reports_an_allocation_past_its_cap_and_keeps_serving(self):
        def allocate(n):  # the worker's limits, and n bytes allocated
            return resource.getrlimit(resource.RLIMIT_AS), len(bytearray(n))

        before = resource.getrlimit(resource.RLIMIT_AS)
        cap = vm_size() + 64 * 2**20  # the worker starts with all of this process's mappings
        pid, sock = self.start(allocate, cap=cap)
        for message in ((0, 1000), (1, 128 * 2**20), (2, 1000)):
            send(sock, message)
        replies, receiver = [], Receiver(sock)
        while len(replies) < 3:
            replies += receiver.receive()
        self.assertEqual(replies[0], (0, True, ((cap, cap), 1000)))
        self.assertEqual(replies[1][:2], (1, False))
        self.assertIn("MemoryError", replies[1][2])
        self.assertEqual(replies[2], (2, True, ((cap, cap), 1000)))
        self.assertEqual(resource.getrlimit(resource.RLIMIT_AS), before)  # the coordinator's is unchanged
```

It is the trace above, asserted:
- **The limits come back as `(cap, cap)`,** so the cap is set and the hard limit too.
- **128 MiB, twice the room, fails with `MemoryError`.**
- **The next task works,** so the worker kept serving.
- **The coordinator's limit is what it was before the test.**
- **`self.start` registers a cleanup** that kills and reaps the worker if the test fails halfway
  ([007](007-forked-workers.md)).

### `tests/test_scheduler.py`

```python
    def test_every_worker_runs_under_the_pools_memory_cap(self):
        pool = self.pool(lambda task: (os.getpid(), resource.getrlimit(resource.RLIMIT_AS)), 3, cap=2**40)
        results = pool.map(range(6))  # 1 TiB: a cap no task here comes near
        self.assertEqual({pid for pid, _ in results}, {pid for pid, _ in pool.workers.values()})
        self.assertEqual({limits for _, limits in results}, {(2**40, 2**40)})
```

- **What it checks.** `Pool` hands the cap to every worker: each of the three answers at least one
  task, and every answer reports `(2**40, 2**40)`.
- **Why 1 TiB.** No task here comes near it, so the test cannot fail for lack of memory whatever the
  suite's size. The worker test already covers what happens past a cap.

### Seeded bugs

The mutation tool ran the suite against seven deliberate bugs, and the tests caught all seven:

| Bug | Caught by |
| --- | --- |
| The cap never set | both tests |
| Only the soft limit set (hard left unlimited) | both: the limits read back differ |
| `RLIMIT_DATA` set instead of `RLIMIT_AS` | both |
| The cap set in the coordinator, before the fork | the worker test: the coordinator's limit changed |
| The cap doubled | both |
| `Pool` not passing the cap | the pool test |
| Only the first worker capped | the pool test |

## How to verify it yourself

```sh
python3 -m unittest tests.test_workers tests.test_scheduler -v
python3 work/trace_cap_f8256be.py
strace -ff -o work/strace-cap -e trace=prlimit64,mmap,brk python3 work/trace_cap_f8256be.py   # then read work/strace-cap.<pid>
python3 work/rlimit_kinds_53.py                # RLIMIT_AS against RLIMIT_DATA
grep VmSize /proc/self/status                  # the number RLIMIT_AS limits, for the grep itself
```

## How it fits the project

- **Milestone 2 now has its caps.** The cap and its failure report are what DESIGN.md asked for.
  What remains is the reader under a cap, segment cleanup on every kind of exit, and the transfer
  benchmark against `multiprocessing.Queue`.
- **Milestone 3 depends on it.** It sorts 1–2 GiB with "four workers capped at 128 MiB", and its spill
  rule, buffering up to 80% of the worker's budget, needs a budget the kernel enforces.
- **[018](018-block-reader.md)'s design pays off.** `read_block` maps only one 64 KiB block, so a
  capped worker can read a segment larger than its cap. Mapping the whole segment would fail the way
  task 1 did.
- **What it costs.** Record 012 measured it: 1.2% of a worker's start, from five pages copied on
  write, and nothing per task.

## A question to reason through

A worker is capped 64 MiB above the coordinator's size, as in the test. Its task allocates 40 MiB,
keeps it, then allocates another 40 MiB. Which system calls succeed or fail on each allocation, and
what does the coordinator receive? Two hints: glibc gives any block over 32 MiB its own `mmap`, and
returns that block to the kernel with `munmap` when it is freed. What changes if the task drops the
first block before asking for the second?
