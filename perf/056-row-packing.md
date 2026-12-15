# Perf record 056: sending a last stage's `Row`s as tuples

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` `work(..., pack=True)` and `unpack` at `808454e` "Send a last stage's Rows from workers as tuples", loaded from `work/code-808454e`, against `45b62f0` from `work/code-45b62f0` |
| Command | From the repository root, alternately with `CODE=work/code-45b62f0` and `CODE=work/code-808454e`, twice each: `CODE=… taskset -c 2-5 python3 -u work/collect_probe_808454e.py` (`work/collect-probe-808454e.txt`) |
| Ideal | Record 055's, 63.52 ms (an estimate) |
| Practical baseline | Record 055's: a `multiprocessing` fork pool of 4 whose tasks return each error row's fields as a plain tuple, made into `Row`s in the coordinator with `Row._make`. All results were checked equal first, and the `Row` cases checked to be `Row`s of `read_csv`'s class |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPUs 2–5, four distinct cores; spills on ext4 under `work/` |
| State | 2026-12-15 07:18:09: load 0.63, package 67 °C, MemAvailable 2,051 MiB; 838 tasks, and `top` showed nothing busy. At 07:19:52: load 1.76, package 94 °C |
| Workload | **`Dataset.collect` of `work/access-64MiB-seed7.csv`'s 399,678 error rows,** on 4 workers with a 64 MiB budget: as `Row`s, as tuples with `.map(tuple)`, and as `Row`s with `workers=0`. **Method:** `gc.collect()` before each run; 7 runs per case, interleaved; every result dropped before the next run |

## Results

**Medians of 7, two runs of each commit, alternating:**

| Case | `45b62f0`, run 1 | `808454e`, run 1 | `45b62f0`, run 2 | `808454e`, run 2 |
| --- | --- | --- | --- | --- |
| **`Row`s, 4 workers** | 1,276.43 ms [1,269.11–1,280.25] | **815.41 ms** [808.39–838.95] | 1,286.62 ms [1,274.58–1,296.87] | **823.44 ms** [813.24–832.67] |
| Tuples, 4 workers | 647.62 ms | 645.35 ms | 654.30 ms | 657.50 ms |
| `Row`s, this process | 796.06 ms | 791.19 ms | 835.43 ms | 825.31 ms |
| Practical, 4 processes | 655.84 ms | 659.31 ms | 659.92 ms | 663.76 ms |

**Collecting `Row`s on workers is 1.56 times as fast:** 1,276.43 → 815.41 ms and 1,286.62 → 823.44 ms.
- It is now level with running in this process, 791.19–825.31 ms, where nothing is pickled.
- The other cases did not move: tuples, this process and the practical.

**`Row`s still cost 166–170 ms more than tuples on workers.** The steps measured in record 055 add up to
about 118 ms (estimates from those measurements):
- about 96 ms rebuilding 400,000 rows in the coordinator, with `partial(tuple.__new__, Row)`;
- about 18 ms of `tuple()` in each worker, in parallel;
- about 4 ms checking that every record is a `Row` of one class.

The rest is not measured.

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| `Row`s, 4 workers, before | 1,276.43 / 1,286.62 ms | 63.52 ms | 20.1× / 20.3× | 655.84 / 659.92 ms | 1.95× / 1.95× |
| **`Row`s, 4 workers, after** | **815.41 / 823.44 ms** | 63.52 ms | 12.8× / 13.0× | 659.31 / 663.76 ms | **1.24× / 1.24×** |

**The practical stays ahead.** Its workers send the fields of each line as they split them. Ours first
make each line a `Row`, filter it with a Python call, and turn it back into a tuple. Record 043 measured
making a `Row` at 232 ns, about 81 ms for a worker's 350,000 lines.

**The coordinator's serial unpickling bounds any job that collects many records.** The tuples case,
645–658 ms on 4 workers against about 790–830 ms in this process, shows how little 4 workers gain when
the records outweigh the work.

## Decision

**Keep the packing.**

**For outputs as large as their inputs, DESIGN.md's design is the remedy:** sort tasks write their part
files on the workers, and nothing passes through the coordinator. That belongs with `write`, later.

**The résumé's hot-path bullet gains this fix.**
