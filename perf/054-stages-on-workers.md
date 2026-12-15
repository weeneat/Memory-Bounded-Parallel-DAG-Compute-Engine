# Perf record 054: running a plan's stages on forked workers

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` `run_stages(..., workers)` at `4028ff7` "Run each stage's tasks on forked workers", loaded from `work/code-4028ff7` |
| Commands | From the repository root:<br>- **Timings,** twice: `CODE=work/code-4028ff7 taskset -c 2-5 python3 -u work/pool_probe_4028ff7.py` (`work/pool-probe-4028ff7.txt`).<br>- **Memory and stages:** `work/pool_breakdown_4028ff7.py rss W` for W = 0, 1, 2 and 4, then `stages 0` and `stages 4` (`work/pool-breakdown-4028ff7.txt`).<br>- **Contention:** `taskset -c 2-5 python3 -u work/allcore_probe.py` (`work/allcore-probe.txt`) |
| Ideal | perf/000's rates, records 046 and 049's per-pair ideals and perf/000's fork cost, on 4 cores: estimates except perf/000's |
| Practical baseline | Record 052's hand-written map and reduce tasks, with the final sort of 300 records done in the coordinator. They run in this process, and on a `multiprocessing` fork pool of 4 made for each run, as ours is. All results were checked equal first |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4. `taskset -c 2-5`: CPUs 2–5 are four distinct cores (`core id` 2–5), and CPUs 8–11 are their hyperthreads. Runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 06:58:23: load 0.25, package 60 °C, MemAvailable 1,986 MiB; 838 tasks, and `top` showed nothing busy. At 06:59:39: load 1.20, package 92 °C. The breakdown ran 07:00:39–07:00:51 and the contention probe 07:01:28–07:01:46, ending at 94 °C |
| Workload | **The reference job, `sort_by` included, over `work/access-64MiB-seed7.csv`:** 67,451,445 bytes and 1,400,000 rows, of which 399,678 are errors on 300 paths, giving 300 records. **Engine settings:** 4 tasks a stage, 4 partitions and a 64 MiB budget, so each map task spills once into 4 runs. **Method:** each run goes in a new directory under `work/`, removed afterwards. `gc.collect()` before each run; 7 runs per case, interleaved |

## Results

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 | Speedup over this process |
| --- | --- | --- | --- |
| Ours, in this process | 1,121.63 ms [1,108.62–1,169.29] | 1,142.88 ms [1,131.71–1,202.80] | |
| Ours, 1 worker | 1,151.12 ms [1,135.08–1,176.96] | 1,175.77 ms [1,132.79–1,198.84] | 0.97× |
| Ours, 2 workers | 633.23 ms [623.88–643.34] | 644.55 ms [634.27–668.47] | 1.77× |
| **Ours, 4 workers** | **368.32 ms** [364.26–371.65] | **375.85 ms** [373.05–382.43] | **3.05× / 3.04×** |
| Practical, in this process | 624.43 ms [619.55–628.55] | 657.37 ms [632.67–660.30] | |
| Practical, 4 processes | 229.81 ms [227.18–232.89] | 232.28 ms [230.60–234.61] | 2.72× / 2.83× |

**Four workers run the job 3.0 times as fast as this process does,** and 3.13 times as fast as one worker.
- One worker costs 2.6–2.9% more than running here, within the runs' spread.
- The practical scales less, 2.72–2.83×, though an empty `multiprocessing` pool costs only 4.08 ms
  against our pool's 2.50 ms (`work/mp-pool-cost.txt`).

## Where the time goes on 4 workers

**From the breakdown's runs:**

| | In this process | 4 workers |
| --- | --- | --- |
| Forking the pool | | 1.49–1.75 ms |
| Map stage | 1,030–1,070 ms: 4 tasks of 254–290 ms | 310–314 ms: 4 tasks of 307–314 ms |
| Reduce stage | 148–151 ms: 4 tasks of 35–40 ms | 50–53 ms: 4 tasks of 48–53 ms |
| Sort stage, 300 records | 1.3–1.4 ms | 2.8–3.0 ms |
| **Whole job** | 1,181–1,222 ms | **364–371 ms** |

**The engine's own costs are small.**
- Forking the pool and the sort stage take about 5 ms of 368.
- The four map tasks finish within 4 ms of one another, since `split_ranges` cuts equal byte ranges.

**What keeps it from 4× is that each task runs slower when four run at once.**
- A map task takes 1.20 times as long and a reduce task about 1.34 times.
- **Measured by `work/allcore_probe.py`:**
  - a loop that touches no memory takes 1.084 times as long with four copies running, so the
    four-core clock costs about 8%;
  - streaming 16 MiB of the file through `split`, as a map task does, takes 1.200 times as long, which
    adds sharing the 12 MiB L3 and the memory bus;
  - each copy is pinned to its own CPU among 2–5.
- **If tasks kept their solo speed,** 4 workers would take about 308 ms. That is the slowest solo map and
  reduce tasks, 263 and 40 ms, plus the fork and the sort stage. Against the breakdown's 1,181–1,222 ms in
  this process, that would be 3.8–4.0 times as fast.

## Memory

**Peaks from `work/pool_breakdown_4028ff7.py rss`:**

| Case | Coordinator before the job | Coordinator peak, VmHWM | Largest worker's peak RSS |
| --- | --- | --- | --- |
| In this process | 16.2 MiB | 31.0 MiB | |
| 1, 2 or 4 workers | 16.3 MiB | 16.7–17.4 MiB | 28.0–28.3 MiB |

**With workers, the coordinator stays within about 1 MiB of where it started.**

**Each worker's peak counts the 16.3 MiB it shares with the coordinator from the fork,** so its own data
adds about 12 MiB.

**`ru_maxrss` survives `execve` on Linux, but VmHWM does not.**
- The probe's first pass read the coordinator's peak with `getrusage(RUSAGE_SELF)` in a fresh
  interpreter. It got 33.8–34.3 MiB for every case: the peak of the probe process that forked it.
- VmHWM belongs to the address space, which `execve` replaces, so the table uses it.

## Ideal on this host (estimates)

| Part | One core | Four cores | Source |
| --- | --- | --- | --- |
| Reading 67,451,445 bytes | 6.95 ms | 3.81 ms | perf/000: 9.71 GB/s on one core, but 17.7 GB/s for 4 processes bounds 4 cores |
| Parsing 1,400,000 rows | 12.25 ms | 3.06 ms | perf/000's 8.75 ns a row |
| Filtering and mapping | 7.00 ms | 1.75 ms | 5 ns a row (estimate) |
| Shuffling 399,678 pairs | 41.43 ms | 10.36 ms | record 046's ideal, 103.65 ns a pair (estimate) |
| Grouping them | 12.99 ms | 3.25 ms | record 049's ideal, 32.50 ns a pair (estimate) |
| Folding | 2.00 ms | 0.50 ms | 5 ns a value (estimate) |
| Forking the workers | | 1.28 ms | perf/000: 320 µs a fork with 16 MiB resident |
| **Sum** | **82.62 ms** | **24.01 ms** | an estimate |

**The 300-record sort is under 0.1 ms** and is left out.

**Two workers' ideal is 42.29 ms:** 3.81 ms to read, 37.84 to compute and 0.64 to fork.

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Ours, in this process | 1,121.63 / 1,142.88 ms | 82.62 ms | 13.6× / 13.8× | 624.43 / 657.37 ms | 1.80× / 1.74× |
| Ours, 2 workers | 633.23 / 644.55 ms | 42.29 ms | 15.0× / 15.2× | | |
| **Ours, 4 workers** | **368.32 / 375.85 ms** | 24.01 ms | 15.3× / 15.7× | 229.81 / 232.28 ms | **1.60× / 1.62×** |

**The gap to the practical is record 051's:** making `Row`s, the buffer's charge and `heapq.merge`.

**The gap to the ideal grows by about an eighth on 4 cores.** The ideal assumes each core keeps its solo
speed.

## Decision

**Keep the pool as it is.**
- It adds about 5 ms to a job of 368.
- The tasks' slowdown under load is the host's, as record 008 found for the word count.

**Next, `Dataset.collect` and `write` run on the engine,** which completes milestone 4.

**The résumé gains a bullet for the DAG engine** with this record's numbers.
