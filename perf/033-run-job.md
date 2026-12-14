# Perf record 033: the sort as a general job

| | |
| --- | --- |
| Measured code | `dagrun/sort.py` at `c0b7bf9` "Share the sort job's scaffolding as run_job", against `cc010d5`, its parent, loaded from `work/code-c0b7bf9` and `work/code-cc010d5` |
| Command | From the repository root: `taskset -c 2-5 python3 -u work/sort_versions.py` (`work/sort-versions.txt`) |
| Ideal | Record 025's for the same job on the same log: 1,116.0–1,117.6 ms (an estimate) |
| Practical baseline | Record 025's: the same tasks on `multiprocessing.get_context("fork").Pool(4)`, 2,448.9 ms at the median, measured on 2026-12-14 at 20:41 |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, GNU sort 9.7; CPUs 2–5 |
| State | 2026-12-15 01:27:18: load 0.29, package 63 °C, MemAvailable 3,283 MiB; at 01:21:41 `top` showed only itself and nothing paged. 01:28:41: load 0.98, package 94 °C |
| Workload | The 256 MiB log, 268,842,039 bytes, 5,580,000 lines. `external_sort(path, out, 4, budget=64 MiB, cap=128 MiB)`. Each run had a fresh process, the two versions alternating, 5 rounds, each after `sync` and a 5 s rest, as record 025 ran. Every output's SHA-256 was compared with `LC_ALL=C gnusort`'s |

## Before and after

| Round | `cc010d5` | `c0b7bf9` | Difference |
| --- | --- | --- | --- |
| 1 | 2,496.5 ms | 2,416.5 ms | −80.0 ms |
| 2 | 2,419.1 ms | 2,468.1 ms | +49.0 ms |
| 3 | 2,450.9 ms | 2,442.3 ms | −8.6 ms |
| 4 | 2,424.8 ms | 2,468.4 ms | +43.6 ms |
| 5 | 2,474.9 ms | 2,508.8 ms | +33.9 ms |
| **Median [range]** | **2,450.9 ms [2,419.1–2,496.5]** | **2,468.1 ms [2,416.5–2,508.8]** | +17.2 ms, 0.7% |

**No change can be told from noise.**
- The rounds differ by −80 to +49 ms, both ways, and the medians by 0.7%.
- Every run wrote 48 runs of 57,764,424 bytes.
- Each worker peaked at 64.1–65.7 MiB.
- All ten outputs had GNU sort's SHA-256, `0c8dd72e30dea964…`.

**The refactor moved code but added no work.**
- `external_sort` now samples its bounds, then calls `run_job` with
  `functools.partial(map_task, bounds=bounds)`.
- Each of the four map tasks pickles the partial. It pickles as a reference to `map_task`, plus the
  bounds that were pickled as an argument before. That is a few dozen bytes more per task, against
  2.4 s of work.

## Gap

| | Ratio |
| --- | --- |
| `c0b7bf9` ÷ ideal (est.) | 2,468.1 ÷ 1,117.6 = **2.21×**; `cc010d5`: 2,450.9 ÷ 1,117.6 = 2.19× |
| `c0b7bf9` ÷ practical | 2,468.1 ÷ 2,448.9 = **1.01×** |

**Record 025 measured both the ideal and the practical a session earlier,** on the same log with the
same method. Its own runs gave 2,414.0 ms, 2.16× the ideal. This session's medians are 1.5% (before)
and 2.2% (after) slower.

**Record 025 traced where the gap lies:**
- **66% in the map stage,** which loses 1.52× to CPython and 1.41× to running four tasks at once as the
  clock falls;
- **27% in the reduce's per-record merge;**
- **3% in concatenating the parts.**

The two changes proposed for the last two, a block-wise merge (record 023) and writing parts at known
offsets, are still the user's to decide.
