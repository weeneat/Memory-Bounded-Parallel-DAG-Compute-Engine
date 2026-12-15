# Perf record 052: running a plan's stages in order, in one process

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` `task_inputs` and `run_stages` at `46c8fd8` "Run a plan's stages in order in this process", loaded from `work/code-46c8fd8` |
| Command | From the repository root, twice: `CODE=work/code-46c8fd8 taskset -c 3 python3 -u work/stages_probe_46c8fd8.py` (`work/stages-probe-46c8fd8.txt`) |
| Ideal | Record 051's, for the same two stages: 20.54 ms (an estimate) |
| Practical baseline | Record 051's hand-written map and reduce tasks, run one after the other: the same runs and the same records |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 06:37:21: load 0.35, package 62 °C, MemAvailable 1,695 MiB; 835 tasks, and `top` showed nothing busy. At 06:37:41: load 0.53, package 85 °C |
| Workload | **The reference job's counts per path over the 16 MiB slice:** `filter`, `map`, `group_by_key` and `reduce(SUM)`, giving 300 records from 99,375 errors. The `sort_by` is left out because the driver cannot run it yet. **`run_stages`:** 4 tasks a stage, 4 partitions and a 64 MiB budget, in a new directory under `work/` that is removed afterwards. **Compared with:** `run_local` and the practical, all three checked to give the same records first. `gc.collect()` before each run, with `gc.callbacks` counting collections; 7 runs per case, interleaved. **Memory:** one more run of each under `tracemalloc` gives its peak of memory allocated |

## Results

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 | Collections, 7 runs | Peak allocated |
| --- | --- | --- | --- | --- |
| **`run_stages` (ours)** | **261.21 ms** [259.08–297.15] | **263.93 ms** [262.91–267.96] | 224 | **3.52 MiB** |
| `run_local` | 322.36 ms [319.89–323.28] | 321.41 ms [320.45–325.75] | 1,218 | 149.23 MiB |
| Practical: hand-written tasks | 140.02 ms [137.88–141.67] | 143.50 ms [142.26–156.09] | 224 | 4.18 MiB |

**The staged run is 18–19% faster than `run_local` and allocates 42 times less at its peak.**
- **Why less memory:** `run_local` holds every stage's output as a list, starting with 348,218 `Row`s.
  A task holds one input block, one batch and the pairs its buffer charges for.
  - The pairs come to a map task's quarter of the 99,375 errors, about 24,800.
  - Tasks run one at a time, and each frees its buffer when it spills.
- **Why faster:** `run_local`'s lists of tracked `Row`s set off 174 collections a run, against 32 for
  the staged run's blocks.
  - The staged run's `Row`s die as soon as the filter or the map has read them.
  - Its blocks of input fit in the CPU's caches (record 051).

**`tracemalloc` counts the bytes Python allocates.** It does not count the interpreter or the page cache.
So these peaks compare the two runners' own data, not their resident sizes.

## The driver's own cost

**`run_stages` is record 051's tasks and nothing more.**
- Record 051's 4 map and 4 reduce tasks, run by hand, took 262.57 and 266.37 ms (228.58 + 33.99 and
  231.88 + 34.49).
- `run_stages` takes 261.21 and 263.93 ms.
- **What it adds** is `split_ranges`, `task_inputs`' lists of paths and the final list of 300 records,
  less than the runs' spread.

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| `run_stages` | 261.21 / 263.93 ms | 20.54 ms | 12.7× / 12.8× | 140.02 / 143.50 ms | **1.87× / 1.84×** |

**The gap to the practical is record 051's:** making `Row`s, the buffer's charge and `heapq.merge`.

## Decision

**Keep the driver and move its tasks onto workers.**
- Join and sort stages come next.
- Then the pool of forked workers will run `run_task` in place of this process.

**The résumé bullets stay as they are until the workers run the reference job end to end.** This
record's 42-fold lower peak can then enter them, measured again on the pool.
