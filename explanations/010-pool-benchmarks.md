# Explanation 010: timing the pool on tiny and CPU-bound tasks

**Commit explained:** `6535aaf` "Benchmark the pool on tiny and CPU-bound tasks" (commit 18). It added
`bench/scheduler.py` and made `bench/unix_limits.c` report the parent's CPU time per round trip. Its
perf record is [006](../perf/006-scheduler-pool.md).

## The two questions

1. **How much does the pool add per task?** Tiny tasks do almost nothing, so their time per task is
   pure overhead: messages, `epoll` and Python bookkeeping.
2. **Does it scale?** CPU-bound tasks should run n times faster on n workers, if the pool adds
   nothing.

## A concrete input, traced: the two-worker round

```python
TINY, STEPS, SPINS, CPUS = 10_000, 200_000, 64, (4, 3, 5, 1)

def spin(steps):  # a CPU-bound task: interpreter work only
    total = 0
    for i in range(steps):
        total += i
    return total

def handler(task):  # ("tiny", i) returns i; ("spin", w, n) runs spins w, w + n, ... below SPINS
    if task[0] == "tiny":
        return task[1]
    return [spin(STEPS) for _ in range(task[1], SPINS, task[2])]
```

1. **`os.sched_setaffinity(0, {2})`** pins the coordinator to CPU 2. The in-process baseline then runs
   64 spins in turn, with no pool: 345.6–354.1 ms. One `spin(200_000)` is 200,000 interpreter loop
   steps, about 5.3 ms. It touches almost no memory, so it measures the cores and nothing else.
2. **`Pool(handler, 2)`** forks two workers. They inherit CPU 2 from the coordinator, so
   `zip(CPUS, pool.workers.values())` pins them elsewhere: `os.sched_setaffinity(pid_A, {4})` and
   `os.sched_setaffinity(pid_B, {3})`. On this machine CPUs *i* and *i*+6 are two hardware threads of
   one physical core. CPUs 2, 4, 3, 5 and 1 are five different cores, so no worker shares a core with
   the coordinator or with another worker.
3. **Tiny tasks:** `pool.map(tiny)` sends `("tiny", 0)` … `("tiny", 9999)`, and each worker returns
   `task[1]`. `bench` times 7 maps, and the median divided by 10,000 is the time per task: 7.75–8.05 µs
   with two workers.
4. **Coordinator CPU:** `time.process_time()` reads `CLOCK_PROCESS_CPUTIME_ID`, the CPU time this
   process has used, user plus kernel, not counting time asleep. The difference over the 7 maps,
   divided by 70,000 tasks, is the coordinator's own work per task: 7.20–7.37 µs with two workers.
5. **Spins:** `("spin", i, 64)` for `i` in 0–63 runs `range(i, 64, 64)`, which is exactly one spin. So
   `pool.map(spins)` is 64 tasks of about 5.3 ms, handed out one at a time: 185.4–186.1 ms with two
   workers.
6. **Shares:** `("spin", w, 2)` for `w` in 0 and 1 runs `range(w, 64, 2)`, 32 spins each. That is one
   big task per worker, so the pool hands out work only once: 181.0–182.4 ms. The difference from step
   5 is the cost of handing out 64 tasks instead of 2.
7. **`pool.close()`** stops and reaps both workers before the four-worker round.

## The C change: CPU time per round trip

```c
static double cpu(void) {  // this process's CPU time, user and system
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
```

The round-trip loop now prints the parent's CPU time per trip next to the wall time: **2.65 µs** of
CPU in a 3.88 µs round trip. That number sets the ideal for many workers. A coordinator must send
and receive every task itself, so even in C it cannot hand out tasks faster than one per 2.65 µs of
its own CPU, however many workers wait.

## What it measured, against the ideal and the practical (record 006, quiet host)

**Tiny tasks**, per task:

| Workers | Ours | Coordinator CPU | Practical | Ideal |
| --- | --- | --- | --- | --- |
| 1 | 15.7–15.8 µs | 9.01 µs | 12.04 µs | 3.87 µs, the C round trip |
| 2 | 7.75–8.05 µs | 7.20–7.37 µs | 5.98 µs | 2.65 µs (estimate) |
| 4 | 5.79–5.90 µs | 5.81–5.92 µs | 4.47 µs | 2.65 µs (estimate) |

The practical code is the same loop with raw pickles and one `recv` per message. It is only correct
because the messages are tiny and one is in flight per worker.

With four workers, **the coordinator's CPU per task equals the wall time per task**: it is busy all
the time, and the workers wait for it. Ours is 1.30–1.32× the practical and 2.2× the ideal.

**64 spins:**

| Workers | Ours | Shares | Practical | Ideal (estimate) |
| --- | --- | --- | --- | --- |
| 1 | 366–383 ms | 353–365 ms | 345.6–354.1 ms in-process | 342.4 ms |
| 2 | 185–186 ms | 181–182 ms | 178.0 ms | 173.9 ms |
| 4 | 93.7–95.2 ms | 92.2–92.8 ms | 91.2–93.3 ms | 88.1 ms |

- **The ideal** is 64 ÷ n spins times the time per spin *with n cores busy*. A spin takes 5.35 ms with
  one core busy, 5.435 ms with two and 5.505 ms with four: with more cores busy, the clock falls from
  4.35–4.50 GHz to 4.27–4.30 GHz. So 16 × 5.505 = 88.1 ms for four workers.
- **The practical** is n pinned forks that each run a fixed share, timed from the first fork to the
  last reap.
- **Four workers ran the spins 3.6–3.8× faster than one process** (345.6 ÷ 95.2 = 3.63 and
  354.1 ÷ 93.7 = 3.78). That is within 0–4% of the free-running forks and 6–8% from the ideal.

## How to verify it yourself

```sh
python3 -m bench.scheduler
gcc -O2 -o work/unix_limits bench/unix_limits.c && work/unix_limits
```

While it runs, `top -1` in another terminal shows CPUs 2, 4, 3, 5 and 1 busy and their siblings idle.

## How it fits the project

The tiny-task result marks where this design stops scaling: a task must be much longer than the
coordinator's 6–9 µs of work per task. Word count tasks read megabytes each and run for tens of
milliseconds, so they are far from that limit. The spin result shows that the pool itself costs almost
nothing once tasks are long. The remaining distance to the ideal is the time cores spend waiting for
the last task.

## A question to reason through

With four workers and tiny tasks, would a fifth worker on CPU 0 make tiny tasks faster? Use the
coordinator's CPU time per task.

**Answer, to check after trying:** no. The coordinator already spends 5.8–5.9 µs of CPU on each task,
which is the whole wall time per task: it is busy all the time, and a fifth worker would only wait
longer for its turn. To go faster, the coordinator itself must do less per task: fewer system calls
and less Python per task, or more work in each task.
