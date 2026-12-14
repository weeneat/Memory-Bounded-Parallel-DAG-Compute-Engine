# Explanation 008: what a worker's life costs, in Python and in C

**Commits explained:**
- `fef1125` "Benchmark a forked worker's life against bare forks" (commit 14) added `bench/workers.py`.
- `deb057a` "Record the perf of forked workers" (commit 15) added `bench/fork_limits.c`, the C ideal
  for a fork.

Neither file has changed since.

## The question

How long does it take to start a worker, give it one task and get rid of it? A pool reuses its
workers, so this cost is paid once per worker per job. It still matters, because it decides how
early workers must be forked and what a crashed worker costs to replace. As always, the benchmark
compares three versions:

- **`life_ours`:** `start_worker` from [007](007-forked-workers.md), one task, close, reap.
- **`life_raw`:** the cheapest Python that does a life: fork, one raw 1-byte exchange, `os._exit`,
  reap.
- **`fork_only`:** a bare `os.fork()` whose child exits at once. It is a floor below both.

## A concrete input, traced: one call of `life_ours()`

```python
def life_ours():
    pid, sock = start_worker(abs)
    send(sock, (0, -1))
    receiver = Receiver(sock)
    while not receiver.receive():
        pass
    sock.close()
    os.waitpid(pid, 0)
```

Run under `taskset -c 2`, the parent and the child share CPU 2, so the time is the total work of a
life on one core, without overlap.

1. **`start_worker(abs)`** creates a socket pair and forks. The kernel copies the parent's page tables
   and marks every private page read-only, so that the first write to it from either side copies it.
   The cost grows with the parent's resident memory: here the benchmark holds 8.5 MiB of anonymous
   memory (`RssAnon`). After the fork, CPython in the parent reads `/proc/self/stat` to count its
   threads. Python 3.12 added this check for its warning against forking a multi-threaded process.
2. **The child wakes.** CPython resets its locks and runs the at-fork hooks, among them `random`'s,
   which reseeds with a 32-byte `getrandom` system call. Then `serve` creates a `Receiver`, whose
   256 KiB `bytearray` takes about 66 page faults, and blocks in `recv_into`.
3. **The parent sends `(0, -1)`**, a 25-byte frame, and creates its own `Receiver`: 66 more faults.
4. **The child computes `abs(-1)`**, sends `(0, True, 1)` and blocks again.
5. **The parent receives the reply and closes `sock`.** The child sees end of file, `serve` returns,
   and `os._exit(0)` ends it.
6. **`os.waitpid(pid, 0)`** waits until the child has exited and removes its process-table entry.

`bench` times 7 calls, each running 200 lives (`lambda: [fn() for _ in range(LIVES)]`). Timing 200
lives per call keeps the timer's own cost and noise small, and the median is divided by 200.

## Counting page faults

```python
faults = resource.getrusage(resource.RUSAGE_CHILDREN).ru_minflt
...
faults = (resource.getrusage(resource.RUSAGE_CHILDREN).ru_minflt - faults) / (7 * LIVES)
```

`getrusage(RUSAGE_CHILDREN)` sums the resource use of every child that has exited *and been
waited for*. `ru_minflt` counts **minor faults**, those served without disk I/O: zeroing a new page,
or copying a page that is shared copy-on-write. The difference over the 7 × 200 reaped children gives
faults per child. `RssAnon` comes from `/proc/self/status`, the kernel's per-process memory summary.

## The C ideal: `bench/fork_limits.c`

```c
size_t bytes = (argc > 1 ? strtoul(argv[1], NULL, 10) : 0) << 20;
char *heap = malloc(bytes + 1);
memset(heap, 1, bytes + 1);  // make every page resident, as a running interpreter's heap is
...
for (int i = 0; i < FORKS; i++) {
    pid_t pid = fork();
    if (pid == 0) _exit(0);
    waitpid(pid, NULL, 0);
}
...
return heap[bytes] - 1;  // 0, and keeps the heap from being optimized away
```

- **The argument** is a size in MiB. `<< 20` multiplies it by 1,048,576. `memset` writes every page,
  so each is resident and the fork must copy its page-table entry.
- **The loop** times 1,000 forks of a child that exits at once, 7 times. `getrusage` counts the
  parent's and the children's faults.
- **`return heap[bytes] - 1`** reads the last byte. Without that use, `gcc -O2` could drop the `memset`
  as a store nobody reads.

Quiet-host results (`taskset -c 2 work/fork_limits N`, perf/000): **67.6 µs** with nothing resident,
**194.6 µs** with 8 MiB, **319.6 µs** with 16 MiB. The slope is (319.6 − 67.6) ÷ 4,096 pages ≈ **0.062 µs
per resident page**. A C child takes 11 faults and the parent 2.

## What it measured, and where the time goes

Quiet host, `work/bench-workers-quiet.txt` (record 007):

| Life | Time | Faults per child |
| --- | --- | --- |
| `fork_only` | 511–515 µs | 174 |
| `life_raw` | 590–591 µs | 174 |
| `life_ours` | 826–831 µs | 304 |
| Ideal: C fork at 8 MiB plus a C round trip (estimate) | 194.6 + 3.88 = 198.5 µs | 11 |

- **A bare Python fork costs 2.6× a C fork** (511 ÷ 194.6). The child takes 174 faults instead of 11.
  Python writes to many pages it shares with the parent: reference counts of every object it touches,
  its thread state, the locks it resets. Each write copies a 4 KiB page. The parent also makes the
  `/proc/self/stat` calls.
- **`life_ours` costs 236 µs more than `life_raw`.** Two 256 KiB receive buffers, one per process,
  explain about half: with 4 KiB buffers, lives took 115–121 µs less. The child also takes 130 more
  faults than in `life_raw`. About 66 are for its receive buffer. The rest come from running
  `serve`, `Receiver` and `pickle` code whose objects live on shared pages.
- **The gap to the ideal is 4.2×** (826 ÷ 198.5).

Record 005 judged this **not worth fixing now**. A job forks each worker once: four workers cost about
3.3 ms per job (4 × 826 µs, an estimate), while reading a 256 MiB input's lines takes about 165 ms.

## How to verify it yourself

```sh
taskset -c 2 python3 -m bench.workers
gcc -O2 -o work/fork_limits bench/fork_limits.c && for n in 0 8 16; do taskset -c 2 work/fork_limits $n; done
strace -f -e trace=getrandom,openat python3 -c "import os, random; pid = os.fork(); os._exit(0) if pid == 0 else os.waitpid(pid, 0)"
```

The last command shows the child's `getrandom(..., 32, ...)` and the parent's `openat` of
`/proc/self/stat`.

## How it fits the project

The 0.062 µs per resident page is why the design forks workers **early**, while the coordinator is
small. A coordinator that had loaded a large table before forking would pay for every page of it at
every fork. The same numbers price a crash: replacing a dead worker costs about a millisecond, plus the
lost task's work.

## A question to reason through

The coordinator has 100 MiB resident when it forks a worker. Use the C results to estimate the fork
alone. How does it compare with a whole `life_ours` today?

**Answer, to check after trying:** 100 MiB is 25,600 pages. 67.6 µs + 25,600 × 0.062 µs ≈ 67.6 + 1,587
≈ **1.65 ms** (an estimate), twice a whole worker life today, before Python adds its own costs.
