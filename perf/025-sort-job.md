# Perf record 025: the external sort as a job

| | |
| --- | --- |
| Measured code | `dagrun/sort.py` at `2485125` "Run the external sort as a job" |
| Commands | From the repository root: `taskset -c 2-5 python3 -u work/job_probe_2485125.py` (`work/job-probe-2485125.txt`) and `python3 -u work/map_scaling_2485125.py` (`work/map-scaling-2485125.txt`) |
| Ideal | Records 023 and 024's single-core ideals, scaled to this input and spread over four cores at the clock they ran at; perf/000's fork, memcpy and deletion rates (all estimates) |
| Practical baseline | The same tasks on the standard library's pool: `multiprocessing.get_context("fork").Pool(4)`, each worker capped with the same `RLIMIT_AS`, with the same concatenation |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, zlib 1.3.1, GNU coreutils 9.7 `gnusort`; CPUs 2–5, four separate cores (CPUs 6–11 are their hyperthread siblings); files under `work/` on ext4 |
| State | 20:41:31: load 0.10, package 61 °C, MemAvailable 5,400 MiB, 79 GB free on disk. `top` showed only the Claude Code client, at 10% |
| Workload | The 256 MiB seeded log, 268,842,039 bytes, 5,580,000 lines. `external_sort(path, out, 4, budget=64 MiB, cap=128 MiB)` |
| Method | Each variant runs in a fresh interpreter, or as GNU sort, five times, interleaved. Before each run the parent calls `sync` and rests 5 s; package temperature before runs was 53–63 °C. Every output was compared with `LC_ALL=C gnusort`'s byte for byte, then deleted |

## What the job does

1. **Samples three range bounds** from 10,000 lines.
2. **Forks four workers,** each capped at 128 MiB of address space. The coordinator's address space at
   fork was 25,862,144 bytes.
3. **Map stage.** Each worker runs one map task over a quarter of the file. It spills three times into
   four ranges: 48 runs, 57,764,424 bytes.
4. **Reduce stage.** Each worker merges one range's 12 runs into a part file.
5. **Concatenation.** The coordinator closes the pool and appends the four parts to the output with
   `sendfile`.
6. **Cleanup.** The coordinator deletes the spill directory.

## Results

**Medians of five, with the range in brackets.** "Largest process" is `wait4`'s `ru_maxrss` for the
variant's process tree. That is the largest single process, not their sum.

| Variant | Time | Largest process |
| --- | --- | --- |
| **The job: four capped workers** | **2,414.0 ms** [2,376.0–2,451.4] | **65.9–66.1 MiB** |
| The same tasks on `multiprocessing`'s pool (practical) | 2,448.9 ms [2,424.6–2,462.5] | 66.0–66.1 MiB |
| The same tasks one after another in one process | 6,910.4 ms [6,833.1–6,924.4] | 68.9–69.2 MiB |
| CPython in memory: `read().split()`, `sort()`, `join` | 4,390.7 ms [4,323.2–4,472.1] | 1,204.5–1,204.6 MiB |
| `LC_ALL=C gnusort` (C, four threads, in memory) | 1,950.4 ms [1,937.4–1,977.9] | 768.8–769.0 MiB |
| `LC_ALL=C gnusort -S 256M -T work --parallel=4` | 2,110.0 ms [2,025.5–2,332.5] | 257.6–257.8 MiB |

**All 31 outputs were identical to GNU sort's.** The Python variants' times exclude interpreter
start-up; the GNU sort times include the start of a C program.

**The workers' memory:**

| Measure | Values for the four workers | Against the cap |
| --- | --- | --- |
| Peak RSS (`ru_maxrss`) | 67,788,800–69,132,288 bytes: 64.6–65.9 MiB | — |
| Peak address space (`VmPeak`), a sixth run | 79,450,112–79,818,752 bytes: 75.8–76.1 MiB | 51.9–52.2 MiB of the 128 MiB cap left, about 40% |

**The job's stages, timed inside the coordinator** over the same five runs:

| Stage | Median | Range | Share |
| --- | --- | --- | --- |
| `sample_bounds` | 15.8 ms | 15.5–17.7 | 0.7% |
| Fork four workers | 1.8 ms | 1.7–2.0 | 0.1% |
| **Map stage** | **1,634.7 ms** | 1,622.5–1,703.4 | **67.7%** |
| **Reduce stage** | **632.5 ms** | 619.9–642.5 | **26.2%** |
| Close the pool and reap the workers | 1.9 ms | 1.8–2.6 | 0.1% |
| `sendfile` the four parts into the output | 72.8 ms | 72.4–75.0 | 3.0% |
| Delete the spill directory | 53.4 ms | 18.5–61.8 | 2.2% |
| The rest: creating the output and the directory | 0.8 ms | 0.7–0.8 | 0.0% |

## Ideal on this host

All of these are estimates.

**Scale.** The input is 268,842,039 ÷ 104,857,557 = 2.5639 times the 100 MiB on which records 023 and
024 derived their single-core ideals.

**Clock.** perf/000's sustained-clock row gives 3.90–4.18 GHz for four busy cores. That was measured
with pure-Python spins. The map tasks here ran faster, as `work/map-scaling-2485125.txt` shows:

| Tasks at once | Clock of each busy core |
| --- | --- |
| one | 4,608–4,620 MHz, mean 4,615.7 |
| four | 4,413–4,419 MHz, mean 4,416.3 |

So four busy cores slow per-core work by 4,615.7 ÷ 4,416.3 = **1.045×**. The reduce stage's clock was
not sampled, and the same factor is assumed for it.

| Part | Calculation | Ideal |
| --- | --- | --- |
| Sampling, one core | record 024 | 6.6 ms |
| Fork, exit and reap of four workers | 4 × (68 µs + 0.062 µs × 4,531 pages of the coordinator's 17.7 MiB RSS) | 1.4 ms |
| Map stage | record 024's 1,157.1–1,158.2 ms × 2.5639 ÷ 4 cores × 1.045 | 775.2–775.9 ms |
| Reduce stage | record 023's 414.4–414.6 ms × 2.5639 ÷ 4 cores × 1.045 | 277.6–277.7 ms |
| Concatenation | 268,842,039 bytes at perf/000's 7.98 GB/s memcpy | 33.7 ms |
| Deleting the runs and parts | 326,606,463 bytes = 79,738 pages × perf/000's 0.27–0.28 µs to free a page of a deleted `/dev/shm` file | 21.5–22.3 ms |
| **Sum** | | **1,116.0–1,117.6 ms** |

**Two caveats:**
- **The reduce ideal scales record 023's C merge by rows alone.** That merge scanned 5 runs: 4
  comparisons a row. A tree over 12 runs needs about log₂ 12 = 3.6, so row scaling is fair, if
  slightly lenient.
- **The ideal assumes the four cores share the L3 cache and DRAM without slowing each other.** The
  measurement below shows they do not, even for Python. C would be slowed too, by an unmeasured amount.

## Practical in CPython

**The same tasks on `multiprocessing`'s forked pool, capped the same way:** 2,448.9 ms
[2,424.6–2,462.5].

## Gap

| | Ratio |
| --- | --- |
| **Ours ÷ practical** | medians 2,414.0 ÷ 2,448.9 = **0.99×**; extremes 2,376.0 ÷ 2,462.5 = 0.96× and 2,451.4 ÷ 2,424.6 = 1.01× |
| **Ours ÷ ideal** (est.) | 2,414.0 ÷ 1,117.6 = **2.16×**; extremes 2,376.0 ÷ 1,117.6 = 2.13× and 2,451.4 ÷ 1,116.0 = 2.20× |

**The engine's own machinery costs nothing measurable here.** Its pool, socket frames and `sendfile`
concatenation run the job as fast as the standard library's pool does.

## Where the time goes

**The gap to the ideal, 1,296–1,298 ms at the medians, by stage:**

| Stage | Measured | Ideal | Gap |
| --- | --- | --- | --- |
| Map stage | 1,634.7 ms | 775.2–775.9 ms | 858.8–859.5 ms, 66% |
| Reduce stage | 632.5 ms | 277.6–277.7 ms | 354.8–354.9 ms, 27% |
| Concatenation | 72.8 ms | 33.7 ms | 39.1 ms, 3% |
| Deleting the spill directory | 53.4 ms | 21.5–22.3 ms | 31.1–31.9 ms, 2% |
| Sampling, fork, reap and the rest | 20.3 ms | 8.0 ms | 12.3 ms, 1% |

**The map stage loses 1.52× to CPython and 1.41× to running four tasks at once.**

`work/map-scaling-2485125.txt` ran the job's map tasks alone and together, each pinned to its own core,
three times each:

| Map tasks at once | Mean task time | Slowest task |
| --- | --- | --- |
| one | 1,129 ms [1,126–1,143] | — |
| two | 1,302 ms [1,286–1,316] | 1,307 ms |
| four | 1,592 ms [1,582–1,628] | 1,618 ms |

- **One task alone is 1.52× its single-core ideal of 741.7–742.4 ms,** as record 024 found for a single
  map task.
- **Four at once are 1.41× slower each.** The clock explains 1.045× of that. The other **1.35×** comes
  from what the four cores share: the 12 MiB L3 cache and DRAM. Even two tasks are 1.15× slower, with
  a clock only 0.4% lower.
- **Each spill sorts about 520,000 rows.** That is the 53,687,091-byte limit ÷ (47.2 + 56) bytes a row,
  where 47.2 is the mean line without its newline.
  Their `bytes` objects, 96 bytes each with the allocator's rounding, are scattered over about 50 MB,
  so a comparison usually misses the cache. Four tasks at once each get about a quarter of the L3.
- **The job's map stage, 1,634.7 ms, is within 1% of the slowest of four pinned tasks,** 1,618 ms. Its
  workers are not pinned one to a core.

**The reduce stage is `heapq.merge`.**
- The same four reduces run back to back in 2,254–2,289 ms, 563–572 ms each. That figure is the
  sequential run's 6,910.4 ms less three things:
  - its sampling and map tasks, 4,530.5 ms;
  - 72.8 ms concatenating;
  - 18.5–53.4 ms deleting, both taken from the job.
- The parallel stage, 632.5 ms, is 1.11–1.12× one reduce alone.
- Record 023 put a block-wise merge at 1.71× faster than `heapq.merge`. Here that would save about
  260 ms, 11% of the job.

**The coordinator's serial work is 6% of the job: 146.5 ms.** That is sampling, forking, reaping,
concatenating and deleting.
- Concatenation copies 268.8 MB at 3.7 GB/s, against 7.98 GB/s for `memcpy`. The page cache must
  allocate a page for each 4 KiB it receives.
- Deleting took 18.5–19.8 ms in the first two runs and 53.4–61.8 ms in the last three. That is probably
  writeback still holding earlier files, though it was not measured.
- Reduce tasks that wrote straight into the output at known offsets would save the concatenation and
  the deletion of the parts, about 100 ms. They need each range's byte count before merging.

## Against the other variants

| Comparison | Speed | Memory |
| --- | --- | --- |
| The same tasks in one process | 6,910.4 ÷ 2,414.0 = **2.86×** slower | — |
| CPython in memory | 4,390.7 ÷ 2,414.0 = **1.82×** slower | 1,204.6 ÷ 66.1 = **18.2×** more in its one process; 4.3× the four workers' peaks together with the coordinator's, 262.0 + 17.7 = 279.7 MiB (the coordinator's from a trial run) |
| GNU sort in memory | 1,950.4 ÷ 2,414.0 = **0.81×** the job's time | 769 MiB |
| GNU sort with a 256 MiB buffer and four threads | 0.87× the job's time | 258 MiB |

## Next steps

1. **Check the budget against the cap at startup,** as DESIGN.md asks: `budget` must fit under the cap
   less the coordinator's address space. Here 64 MiB fitted under 128 − 24.7 = 103.3 MiB, and the
   workers peaked at 76 MiB of address space.
2. **Run milestone 3's check:** a 2 GiB log against `gnusort`, recording peak RSS per worker, runs and
   spilled bytes.
3. **The decision on a block-wise merge** in place of `heapq.merge` is the user's. DESIGN.md names
   `heapq.merge`.

## Résumé impact

**A bullet for the external sort, from the medians above:**
- four workers capped at 128 MiB sort 256 MiB in 2.41 s, byte-identical to GNU sort;
- 2.86× faster than the same tasks in one process;
- 1.82× faster than an in-memory CPython sort that peaks at 1.2 GB;
- within 1.24× of GNU sort's 1.95 s.

The milestone check's 2 GiB run will replace these numbers.
