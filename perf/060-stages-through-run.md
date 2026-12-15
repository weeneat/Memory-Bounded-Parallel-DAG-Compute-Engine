# Perf record 060: `run_stages` through `Run`

| | |
| --- | --- |
| Measured code | `dagrun/execute.py` `run_stages` and `dagrun/lineage.py` `Run` with its log at `fd34186` "Run pooled plans through Run and log each attempt", from `work/code-fd34186`, against `30035c3`'s `run_stages` (one `Pool.map` per stage) from `work/code-30035c3` |
| Command | From the repository root, alternately with `CODE=work/code-30035c3` and `CODE=work/code-fd34186`, three times each: `CODE=… taskset -c 2-5 python3 -u work/stages_probe_fd34186.py` (`work/stages-probe-fd34186-same-cases.txt`). A first run, twice each, gave the practicals only to the new code and is set aside below (`work/stages-probe-fd34186.txt`) |
| Ideal | Record 054's 24.01 ms for the reference job; record 059's estimate of 85.30 ms for the join |
| Practical baseline | Record 059's, run in every process in the same rounds as ours: record 054's hand-written tasks for the reference job, and two in-memory phases on a fork pool of 4 for the join |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPUs 2–5, four distinct cores; spills on ext4 under `work/` |
| State | 2026-12-15 08:27:43: load 0.46, 838 tasks, MemAvailable 2,661 MiB, package 60 °C. From the second process on, the package stayed at 94–95 °C and the load rose to 3.0 |
| Workload | **`work/access-64MiB-seed7.csv`**, 4 tasks a stage, 4 partitions, a 64 MiB budget, a fresh pool and spill directory per run. **Cases:** the reference job on 4 workers and in this process, record 053's join on 4 workers, and both practicals. 7 rounds per process, interleaved, `gc.collect()` before each run. Every process checks the reference job's 300 records equal across 4 workers and in this process, and the join's SHA-256 is `2b59f0fc329792fa…` under both codes |

## Results

Medians in ms, in time order:

| Code | Reference, 4 workers | Join, 4 workers | Reference, this process | Reference, practical | Join, practical |
| --- | --- | --- | --- | --- | --- |
| `30035c3` | 405.50 | 1,585.04 | 1,239.77 | 247.28 | 785.77 |
| `fd34186` | 422.12 | 1,612.22 | 1,346.73 | 257.49 | 794.59 |
| `30035c3` | 425.69 | 1,635.83 | 1,340.27 | 254.35 | 795.65 |
| `fd34186` | 433.46 | 1,651.31 | 1,369.33 | 258.77 | 801.25 |
| `30035c3` | 434.28 | 1,664.34 | 1,290.30 | 256.83 | 803.03 |
| `fd34186` | 441.41 | 1,676.27 | 1,375.96 | 261.35 | 810.05 |

- **Everything slows with time, the practicals too** (247 → 261 ms, 786 → 810 ms). The package sat at
  94–95 °C after the first process. So comparing neighbours measures heat as much as code.
- **Divided by its own process's practical, which ran in the same rounds,** the two codes cannot be told
  apart:

| Code | Reference ÷ its practical | Join ÷ its practical |
| --- | --- | --- |
| `30035c3`, one `map` per stage | 1.640, 1.674, 1.691 | 2.017, 2.056, 2.073 |
| `fd34186`, `Run` | 1.639, 1.675, 1.689 | 2.029, 2.061, 2.069 |

  The pairs differ by at most 0.6%, in either direction. Record 059's 0.2–1.0% gain on the join does not
  show here.
- **What the log adds** is two `time.monotonic()` calls, a tuple and an append per committed attempt. That
  is under 1 µs for each of a job's 12 attempts (an estimate), far below these spreads.
- **Four workers against one process:** 3.19, 3.16 and 3.12× with `Run`, and 3.06, 3.15 and 2.97× before.
  That is the résumé's 3.0×.

**The first run is set aside.** It gave the two practicals only to the new code's processes. Their rounds
did more work, and their 4-worker cases ran right after the join's practical. They came out 21 and 25 ms
slower than the old code's (367.06, 388.38, 384.25 and 409.71 ms in time order), a difference that the
same-cases rerun does not show.

## Gap

| Job | `fd34186` | ÷ ideal | ÷ practical |
| --- | --- | --- | --- |
| Reference, 4 workers | 422.12–441.41 ms | 17.6–18.4× (÷ 24.01) | 1.64–1.69× |
| Join, 4 workers | 1,612.22–1,676.27 ms | 18.9–19.7× (÷ 85.30, an estimate) | 2.03–2.07× |

The ratios to the practicals are record 059's (1.60–1.64× and 2.00–2.02×) shifted by the heat, which
slows our runs slightly more than the practicals. Records 059 and 057 explain what separates them.

## Decision

Keep it. `run_stages` now runs pooled plans through `Run` at no measurable cost. This is the scheduler that
the next commit teaches to delete a dead worker's outputs and rerun only the lost tasks still needed.

For later measurements: wait for the package to cool between processes, or interleave both codes'
practicals as here and compare ratios. A three-minute run at 94–95 °C moved every median by 6–9%.
