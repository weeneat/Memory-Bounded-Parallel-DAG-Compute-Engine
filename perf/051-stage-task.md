# Perf record 051: running one task of a stage

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` `stage_input` and `run_task` at `7e9a4c1` "Run one task of a stage", loaded from `work/code-7e9a4c1` |
| Command | From the repository root, twice: `CODE=work/code-7e9a4c1 taskset -c 3 python3 -u work/task_probe_7e9a4c1.py` (`work/task-probe-7e9a4c1.txt`) |
| Ideal | perf/000's page-cache read and C parse rates, 5 ns a row to filter and map, record 046's ideal for the buffer and record 049's for grouping, plus 5 ns a pair to fold: estimates except the read rate |
| Practical baseline | **Map:** a hand-written task that splits each line, tests the status, places `(path, 1)` by `crc32` into four lists, sorts them and writes them with `write_run`. It writes the same runs, checked before timing. **Reduce:** record 049's stable block-wise merge, `groupby` and `functools.reduce`, giving the same records, also checked |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 06:33:18: load 0.26, package 57 °C, MemAvailable 1,657 MiB. 840 tasks, about 360 more than at 03:30, but `top` showed nothing busy. At 06:33:33: load 0.42, package 85 °C |
| Workload | **The reference job's first two stages over the 16 MiB slice, 348,218 rows:** <br>- **Map tasks:** `read_csv -> filter -> map`, hash-shuffled into 4 partitions with a 64 MiB budget, over `split_ranges`' 4 ranges of about 4.19 MB. That gives 16 runs holding the 99,375 error pairs. <br>- **Reduce tasks:** `group_by_key -> reduce(SUM)`, one per partition over its 4 runs, giving 300 records, equal to `collect()`'s when sorted. <br>- **How:** the tasks run in this process, one at a time. Each case runs in a new directory under `work/`, removed afterwards, and a reduce case first writes its input untimed. `gc.collect()` before each run, with `gc.callbacks` counting collections; 7 runs per case, interleaved |

## Results

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 | Collections, 7 runs |
| --- | --- | --- | --- |
| **4 map tasks (ours)** | **228.58 ms** [226.72–264.65] | **231.88 ms** [230.36–233.63] | 0 |
| **4 reduce tasks (ours)** | **33.99 ms** [33.75–35.22] | **34.49 ms** [33.57–35.12] | 266 / 259 |
| Practical map | 130.52 ms [129.38–131.96] | 130.17 ms [129.70–167.79] | 0 |
| Practical reduce | 16.40 ms [16.23–16.71] | 16.08 ms [16.03–16.26] | 266 / 259 |
| The fused stage alone, 4 ranges | 162.62 ms [161.20–163.37] | 163.87 ms [161.84–165.69] | 0 |

## Where the time goes

**`run_task` adds nothing measurable of its own.**
- **The map tasks are the fused stage plus the buffer:** 228.58 − 162.62 = 65.96 ms, and 68.01 in run 2,
  for the buffer and `run_task`'s few calls.
- **Record 047 timed the buffer alone at 65.75–66.99 ms** on the same 99,375 pairs.
- **The reduce tasks match record 049's corrected `group_runs`,** 33.18–34.29 ms for 4 runs a partition.
  The fold of 300 groups adds too little to tell apart.

**The fused stage is 71% of the map tasks.** It reads, decodes and splits 348,218 lines, makes a `Row`
of each and runs the filter and the map.
- **Reading through `read_blocks`, 128 KiB at a time, is faster than reading the whole file:** 162.62–163.87
  ms here, against record 044's 183.34–185.84 ms with `f.read().split("\n")`. Each block's lines fit in
  the CPU's caches, unlike a 16 MiB string and its list of 348,218 lines.
- **The practical makes no `Row`.** Record 043 put `_make` at 232 ns a row: about 81 ms here.

**No collection runs during the map tasks.**
- Each `Row` is freed as soon as the filter drops it or the map has read it.
- The `(path, 1)` tuples, built by a display from untracked objects, start untracked.

**The reduce tasks' 37–38 collections a run come from the blocks' tuples** (record 049).

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Reading 16,777,199 bytes from the page cache | 1.73 ms | perf/000's 9.71 GB/s |
| Parsing 348,218 rows in C | 3.05 ms | perf/000's 8.75 ns a row |
| Filtering and mapping | 1.74 ms | 5 ns a row (estimate) |
| Placing, charging, sorting, serializing and compressing 99,375 pairs | 10.3 ms | record 046's ideal (estimate) |
| **Map tasks** | **16.82 ms** | an estimate |
| Grouping the 4 runs of each partition | 3.23 ms | record 049's ideal (estimate) |
| Folding 99,375 values | 0.50 ms | 5 ns a value (estimate) |
| **Reduce tasks** | **3.73 ms** | an estimate |

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Map tasks | 228.58 / 231.88 ms | 16.82 ms | 13.6× / 13.8× | 130.52 / 130.17 ms | **1.75× / 1.78×** |
| Reduce tasks | 33.99 / 34.49 ms | 3.73 ms | 9.1× / 9.3× | 16.40 / 16.08 ms | **2.07× / 2.14×** |
| Both | 262.57 / 266.37 ms | 20.54 ms | 12.8× / 13.0× | 146.92 / 146.25 ms | **1.79× / 1.82×** |

## Decision

**Keep `run_task` as it is. Its gaps are those of its parts, each already measured:**
- **Making `Row`s:** about 81 ms, from record 043.
- **The buffer's charge:** 15 ms, from record 047.
- **`heapq.merge`:** about 20 ms here, from record 049.

**Next is the driver,** which gives each task its input and runs the stages in order.
