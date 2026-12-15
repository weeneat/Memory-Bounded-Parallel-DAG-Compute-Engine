# Perf record 053: running join and sort stages

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` at `e8a59c0` "Run join and sort stages", loaded from `work/code-e8a59c0` |
| Command | From the repository root, twice: `CODE=work/code-e8a59c0 taskset -c 3 python3 -u work/jobs_probe_e8a59c0.py` (`work/jobs-probe-e8a59c0.txt`) |
| Ideal | perf/000's read and parse rates; C sorting, marshalling, compressing and merging at the rates below; records 046 and 049's per-pair ideals for a shuffle and a grouping: estimates except perf/000's |
| Practical baseline | **Sort:** bounded hand-written map tasks that key, sort, sample and write each range's run, then record 050's block-wise range reads. **Join:** a `Counter` and lookups in memory, which is not bounded. Each was checked against `run_local` first |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 06:42:43: load 0.24, package 61 °C, MemAvailable 1,795 MiB; 837 tasks, and `top` showed nothing busy. At 06:44:32: load 0.88, package 87 °C |
| Workload | **Three jobs over the 16 MiB slice's 348,218 rows, run with `run_stages` in this process:** 4 tasks a stage, 4 partitions and a 64 MiB budget. Each run goes in a new directory under `work/`, removed afterwards. <br>- **Sort:** every row as `(ms, path)`, sorted by `ms`. <br>- **Join:** the 99,375 errors as `(path, ms)`, joined with each path's count over all rows. <br>- **Reference:** the reference job with its `sort_by`. <br>**Method:** `gc.collect()` before each run, with `gc.callbacks` counting collections; 7 runs per case, interleaved. Then one run of ours and of `run_local` for each job under `tracemalloc` |

## Results

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 | Collections a run | Peak allocated |
| --- | --- | --- | --- | --- |
| **Sort: `run_stages` (ours)** | **1,051.77 ms** [1,045.29–1,059.30] | **1,080.51 ms** [1,076.50–1,115.39] | 680 | **54.21 MiB** |
| Sort: `run_local` | 415.36 ms [410.89–424.00] | 423.82 ms [421.82–425.61] | 174 | 157.15 MiB |
| Sort: practical, bounded | 782.25 ms [778.61–822.38] | 786.24 ms [784.56–789.24] | 683 | |
| Sort: `sorted()` in memory | 408.82 ms [407.14–411.23] | 415.39 ms [414.85–415.96] | 174 | |
| **Join: `run_stages` (ours)** | **837.39 ms** [832.69–851.60] | **843.41 ms** [839.27–851.55] | 227–228 | **16.92 MiB** |
| Join: `run_local` | 395.31 ms [393.19–397.54] | 406.18 ms [403.28–412.46] | 224 | 166.81 MiB |
| Join: practical, in memory | 187.40 ms [185.13–192.02] | 190.82 ms [187.77–191.20] | 49 | |
| **Reference: `run_stages` (ours)** | **266.39 ms** [264.07–269.75] | **269.16 ms** [266.25–302.56] | 32 | **3.52 MiB** |
| Reference: `run_local` | 314.57 ms [312.08–316.36] | 319.23 ms [316.38–322.00] | 174 | 149.23 MiB |

**All three jobs give `run_local`'s results, the sort and the reference job in its exact order.** The join
matches when sorted.

**Every staged job allocates less at its peak:** 2.9 times less for the sort, 9.9 for the join and 42 for
the reference job.
- **The sort's and the join's peaks are almost all their results,** which `run_stages` returns as one
  list. 51.45 of the sort's 54.21 MiB and 15.66 of the join's 16.92 MiB are still allocated when it
  returns.
- **Without its result,** the sort's largest stage is its map, whose buffers hold about 87,000 keyed
  records a task: it peaks at 19.21 MiB. The join's is its counts' map, at 11.27 MiB.
- These come from `work/peaks_probe_e8a59c0.py` (`work/peaks-probe-e8a59c0.txt`), which runs each stage's
  tasks alone under `tracemalloc`.

## The sort

**Ours is 1.34–1.37× the bounded practical and 2.53–2.55× `run_local`, which sorts in memory.**

**The gap to the practical is the parts measured before:**

| Part | Cost | Source |
| --- | --- | --- |
| Making a `Row` of each line | about 81 ms | record 043: 232 ns a row |
| The buffer's charge | about 53 ms | record 047: 152.8 ns a pair |
| `range_of` against block-wise ranges | about 192 ms | record 050: 323 against 131 ms |

**Their sum, 326 ms, is more than the gap of 270–294 ms.** The parts overlap a little in time saved by
caching (an estimate).

**Ours and the practical set off about 680 collections a run, counted stage by stage in the same probe.**
- **509 come from the sort stage's range reads,** which read about 2.5 times the records (record 050),
  each as two tuples that `marshal` makes tracked.
- **172 come from the map stage's buffers.**
  - Each `(key, record)` pair holds a tuple, so CPython tracks it, and the buffers hold 348,218 of them.
  - The record `(ms, path)` itself is not tracked, and neither is a `(path, 1)` pair. So the join's map
    stages set off none.

## The join

**Ours is 2.08–2.12× `run_local`.** The plan has four stages:
- the errors' source stage, hash-shuffled;
- the counts' source stage, which shuffles every row's `(path, 1)`: 348,218 pairs;
- the counts' group and reduce, hash-shuffled again: 300 pairs;
- the join.

**So the file is read twice, once per source stage.**
- `stages` computes a narrow part once per stage that needs it, as Spark does (explanation 057).
- `run_local` reads it once, since both branches share the `read_csv` node.

**Most of the join's time is the counts' shuffle of 348,218 pairs that `reduce(SUM)` folds to 300.**
- Milestone 3's map-side combiner, `CombineBuffer` (explanation 044), would send at most 300 per map
  task: 1,200 instead of 348,218.
- `dag.py`'s comment on `SUM` already says that a planner may fold it on the map side.

## Ideal on this host (estimates)

**Sort, 348,218 records:**

| Part | Time | Source |
| --- | --- | --- |
| Reading 16 MiB and parsing it | 4.78 ms | perf/000: 1.73 ms at 9.71 GB/s and 3.05 ms at 8.75 ns a row |
| Making each record | 1.74 ms | 5 ns a row (estimate) |
| Sorting 4 runs of 87,055 | 11.43 ms | n log₂ n comparisons of ints at 2 ns (estimate) |
| Marshalling about 10.4 MB | 1.31 ms | about 30 bytes a record at perf/000's 7.98 GB/s memcpy (estimate) |
| Compressing it | 11.54 ms | record 046's measured zlib rate, 2.8 MB in 3.10 ms (estimate) |
| Decompressing | 14.83 ms | record 050's measured zlib on these runs |
| Parsing, merging 4 runs and emitting | 4.35 ms | 3.5 ns a record, 2 comparisons at 2 ns, 5 ns (estimate) |
| **Sum** | **50.0 ms** | an estimate |

**Join:** 74.5 ms (an estimate).
- Two reads and parses, with filtering or mapping: 13.0 ms.
- Shuffling 447,593 pairs at record 046's ideal of 104 ns a pair: 46.4 ms.
- Grouping them at record 049's 32.5 ns a pair: 14.5 ms.
- Emitting: 0.5 ms.

## Gap

| Job | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Sort | 1,051.77 / 1,080.51 ms | 50.0 ms | 21.0× / 21.6× | 782.25 / 786.24 ms, bounded | **1.34× / 1.37×** |
| Join | 837.39 / 843.41 ms | 74.5 ms | 11.2× / 11.3× | 187.40 / 190.82 ms, in memory | 4.47× / 4.42× |
| Reference | 266.39 / 269.16 ms | | | `run_local` 314.57 / 319.23 ms | 0.85× / 0.84× |

**The bounded practical is itself 15.7× the sort's ideal (est.).** CPython makes two tuples for every
record it reads back.

## Decision

**Move the tasks onto workers next, as planned.** Milestone 4's check, that results match the
single-process reference, then holds for the engine itself.

**After that, fold `reduce(SUM)` on the map side** with milestone 3's `CombineBuffer`, where a
`group_by_key` is followed by a `reduce` whose function is `SUM`. The join and the reference job shuffle
348,218 and 99,375 pairs where at most 1,200 would do.

## Correction

**This record first put the sort's peak down to its map buffers, and all its collections down to reading
the runs.**
- **Peak:** measured stage by stage, the peak is mostly the returned result.
- **Collections:** a quarter of them come from the map stage's tracked pairs.
- **Timings:** these are unchanged.
