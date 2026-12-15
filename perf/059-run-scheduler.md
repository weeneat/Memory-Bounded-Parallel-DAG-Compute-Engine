# Perf record 059: scheduling a plan's tasks across stages

| | |
| --- | --- |
| Measured code | `dagrun/lineage.py` `Run` at `30035c3` "Schedule a plan's tasks across stages as their parents commit", from `work/code-30035c3`, against `run_stages`'s one `Pool.map` per stage at the same commit. `Run` is not yet behind `run_stages`, so both are called directly |
| Command | From the repository root, twice: `CODE=work/code-30035c3 taskset -c 2-5 python3 -u work/run_probe_30035c3.py` (`work/run-probe-30035c3.txt`). Then twice the reference job alone with `Run` first in each round: `work/run_order_30035c3.py` (`work/run-order-30035c3.txt`) |
| Ideal | Record 054's 24.01 ms for the reference job, and an estimate for the join built from the same parts (below) |
| Practical baseline | Record 054's hand-written tasks on a `multiprocessing` fork pool of 4, run from `work/pool_probe_4028ff7.py`'s definitions. For the join, new: two phases on a fork pool of 4. Map tasks return each range's error pairs and per-path counts in 4 crc32 partitions, in memory; reduce tasks sum each partition's counts and pair its errors with them |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPUs 2–5, four distinct cores; spills on ext4 under `work/` |
| State | 2026-12-15 08:19:48: load 0.19, 837 tasks, MemAvailable 2,665 MiB, package 55 °C. `top` showed nothing busy. The package reached 92–94 °C during the runs |
| Workload | **`work/access-64MiB-seed7.csv`** (1.4 M rows), 4 tasks a stage, 4 partitions, a 64 MiB budget, 4 workers, a fresh pool and spill directory per run. **The reference job** has three stages and returns 300 records. **Record 053's join** has four stages and returns 399,678 records: each error's `(path, ms)` joined with its path's count over all rows. Results are checked equal first, the join's as sorted lists. 7 rounds, interleaved, `gc.collect()` before each run. `Run.inputs` is wrapped to time it |

## Results

Medians [min–max] in ms; the coordinator's CPU time in the last column:

| Case | Run 1 | Run 2 | Coordinator CPU |
| --- | --- | --- | --- |
| Reference, one `map` per stage | 365.88 [362.41–390.70] | 382.06 [371.26–388.09] | 4.16–4.23 |
| Reference, `Run` | 370.88 [363.61–397.17] | 386.91 [376.06–392.54] | 4.38–4.50 |
| Reference, practical | 231.28 [223.34–232.04] | 236.36 [233.62–240.75] | 7.01–7.81 |
| Join, one `map` per stage | 1,472.51 [1,448.10–1,519.91] | 1,526.13 [1,510.01–1,536.13] | 109.53–111.49 |
| Join, `Run` | 1,469.32 [1,448.15–1,480.48] | 1,510.10 [1,496.04–1,548.15] | 109.52–111.90 |
| Join, practical | 735.53 [727.87–740.21] | 745.90 [735.39–770.88] | 435.37–437.60 |

`Run.inputs` took 0.62 ms per run (median, [0.35–1.14] over 14 runs of both jobs).

- **On the reference job the two schedulers are level.**
  - In the main probe `Run` came out about 5 ms slower, but it always ran right after the `map` case.
  - With `Run` first in each round, it took 373.34 [364.20–375.46] and 380.34 [376.23–412.25] ms, against
    377.50 [367.74–409.32] and 379.24 [377.57–384.30] ms for `map`.
  - So the 5 ms belonged to the second place in a round, not to `Run`. A likely cause, not verified, is the
    previous run's spill files being deleted on ext4 as the next run starts.
  - Its plan is a chain, so no two stages can overlap.
- **On the join `Run` is 0.2–1.0% faster** (3.19 and 16.03 ms).
  - The errors stage and the counts' map stage read the same file independently. `Run` gives their 8 tasks
    to the 4 workers as they free up, where `map` waits at the end of the first stage for its slowest task.
  - The 4 tasks of a stage cover equal byte ranges and finish close together, so the barrier wastes
    little.
- **The coordinator's CPU** grows by 0.15–0.34 ms on the reference job. `Run.inputs` is recomputed at every
  dispatch, including the sort's 1,364-key sample sorted once per task.
- **The run-to-run drift** of 15–50 ms between the two runs, in both schedulers and both practicals,
  follows the package temperature (55 °C at the first run's start, 92 °C at the second's).

## Gap

**Ideal for the join on 4 cores**, an estimate from record 054's per-row figures:

| Part | Four cores | Source |
| --- | --- | --- |
| Reading 67,451,445 bytes twice (errors stage, counts stage) | 7.62 ms | 2 × record 054's 3.81 ms |
| Parsing 1.4 M rows twice | 6.12 ms | 2 × 3.06 ms |
| Filtering and mapping both | 3.50 ms | 2 × 1.75 ms |
| Shuffling 1.4 M `(path, 1)` pairs, the engine having no combiner | 36.28 ms | 103.65 ns a pair ÷ 4 |
| Shuffling 399,678 `(path, ms)` pairs | 10.36 ms | as record 054 |
| Grouping 1.4 M pairs and folding them | 13.13 ms | 32.50 + 5 ns a pair ÷ 4 |
| Grouping 399,678 errors and pairing them | 3.75 ms | 32.50 + 5 ns a pair ÷ 4 |
| Returning 399,678 records, about 16 MB pickled (an estimate) | 3.26 ms | perf/000: a socket moves 4.91 GB/s |
| Forking the workers | 1.28 ms | as record 054 |
| **Sum** | **85.30 ms** | an estimate |

| Job | `Run` | ÷ ideal | ÷ practical (same run) |
| --- | --- | --- | --- |
| Reference | 370.88 / 386.91 ms | 15.4× / 16.1× (÷ 24.01) | 1.60× / 1.64× |
| Join | 1,469.32 / 1,510.10 ms | 17.2× / 17.7× (÷ 85.30) | 2.00× / 2.02× |

- **The reference job's 1.60–1.64×** matches records 054 and 057.
- **The join's 2.0× is mostly work the practical does not do.**
  - The practical counts paths in a dict inside each map task, a combiner, and so moves 4 partitions of at
    most 300 counts.
  - The engine spills and merges all 1.4 M `(path, 1)` pairs: 36.28 + 13.13 ms of the ideal alone, and far
    more in CPython.
  - The map-side combiner that record 053 put off would remove that.
- **The practical's coordinator does 4× the CPU work of ours** (435–438 ms against 110–112 ms). It
  unpickles every map output and pickles it again for the reduce tasks, where ours passes only paths
  between stages.

## Decision

Put `Run` behind `run_stages`, the next commit: it costs nothing measurable on a chain of stages and
gains up to 1% on a join. What it is for is still to come: rerunning only what a dead worker took, which
needs a finished stage to become runnable again.

Two things stay recorded:
- **`Run.inputs` could be cached per stage**, and dropped when a parent's task is committed again, if its
  0.35–1.14 ms per run ever matters.
- **The map-side combiner for `reduce(SUM)`** would close most of the join's gap to its practical.
