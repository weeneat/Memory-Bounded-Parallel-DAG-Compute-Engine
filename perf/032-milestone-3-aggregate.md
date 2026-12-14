# Perf record 032: milestone 3's combiner check, 2 GiB

| | |
| --- | --- |
| Measured code | `dagrun/` at `f1c7d20` "Let the aggregate job run without its combiner", run by `bench/aggregate.py` at `dccd537`; also `502819f` "Aggregate a field by key on forked workers", the job before the switch, from `work/code-502819f` |
| Commands | From the repository root: `taskset -c 2-5 python3 -u -m bench.aggregate` (`work/aggregate-bench-dcad2af.txt`, with `vmstat -t 2` in `work/aggregate-bench-vmstat-dcad2af.txt`); `taskset -c 2-5 python3 -u work/aggregate_practical.py pool 2048` (`work/aggregate-practical-2048.txt`); `taskset -c 2-5 python3 -u work/aggregate_versions.py 2048` (`work/aggregate-versions-2048.txt`); on CPU 3, `work/aggregate_practical.py pick` (`work/aggregate-practical-pick.txt`) and `work/aggregate_maptask_probe.py` (`work/aggregate-maptask-probe.txt`) |
| Ideal | perf/000's C word count for the counting, its four-copy speedup, and its NVMe and DRAM read rates (estimates) |
| Practical baseline | Four forked processes, each counting its quarter of the log with the cheapest CPython count of five tried; the parent adds the four `Counter`s and writes the lines |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, GNU sort 9.7, uutils uniq 0.10.0, GNU Awk 5.3.2; CPUs 2–5; `work/` on ext4 |
| State | **Bench, 2026-12-14 22:50:53:** load 0.32, package 67 °C, MemAvailable 1,974 MiB, other programs' 8,037 MiB in swap; `top` showed only itself. It ended at 22:53:36 at 94 °C. **Probes, 2026-12-15 01:22–01:25:** load 0.08–1.00 at their starts, MemAvailable 3,277–3,289 MiB, 53–65 °C, each ending at 85–94 °C |
| Workload | `work/access-2048MiB-seed7.csv`: 2,147,839,961 bytes, 44,580,000 rows, 300 paths. `aggregate(path, out, 4, 2, "count", combine=..., budget=64 MiB, cap=128 MiB)`; the bench's three rounds each run the pipeline, then the job with and without its combiner |

## The check

**DESIGN.md's milestone 3 check:** "Sort a 1–2 GiB file with four workers capped at 128 MiB. The output
equals `LC_ALL=C gnusort` byte for byte. Record peak RSS per worker, run count and spilled bytes, with
and without the combiner." Record 027 passed the sort.

**This record passes the combiner half.**
- `bench.aggregate` counted the log's rows per path three ways in each of three rounds.
- After each job it compared every count with `awk -F, '{print $3}' | gnusort | uniq -c`'s.
- All 300 counts were equal every time.

| Round | `awk \| gnusort \| uniq -c` | **With the combiner** | Without it |
| --- | --- | --- | --- |
| 1 | 20.69 s, 258.0 MiB | **4.68 s** | 26.56 s |
| 2 | 21.41 s, 258.2 MiB | **5.14 s** | 27.71 s |
| 3 | 22.38 s, 257.7 MiB | **5.41 s** | 28.80 s |
| Runs | — | **16** | 576 |
| Spilled | — | **7,654 bytes** | 11,559,940 bytes |
| Peak RSS of each worker | — | **15.4–16.4 MiB** | 64.4–67.4 MiB |

**What the combiner saves:**
- **runs:** 36 times fewer;
- **spilled bytes:** 1,510 times fewer;
- **worker memory:** 4.1 times less;
- **time:** 5.3–5.7 times less, round by round.

**Where those numbers come from:**
- **With the combiner,** each map task holds 300 entries and spills once, at its end: 4 tasks × 4
  partitions = 16 runs.
- **Without it,** each task's 11,145,000 pairs fill its 51.2 MiB limit every 310,000 pairs or so. That
  makes 36 spills, so 36 × 16 = 576 runs, as explanation 051 predicted.

**The pipeline's peak is gnusort's 256 MiB buffer.**
- It is far above the 20 MiB floor that `pipeline` inherits from the bench process (explanation 051).
- **The combining job beats the C pipeline by 4.1–4.4× a round.** It folds the rows as they arrive,
  where the pipeline sorts 44.6 million lines first.

**The page cache could not hold the log.**
- `vmstat` counted 17,390 MiB read from disk over the run's nine passes: nearly the whole 2 GiB log
  each time.
- Other programs' pages also went to swap, about 500–600 MiB, mostly while gnusort first filled its
  buffer (43 MiB/s at 22:50:59).
- All three contenders met the same state in turn. The package also heated, from 67 to 94 °C, so each
  contender slowed a little round by round.

## The switch costs nothing

**Each run below had a fresh process,** alternating, at 01:23:13:

| Round | `502819f` | `f1c7d20` |
| --- | --- | --- |
| 1 | 4.57 s | 4.52 s |
| 2 | 4.46 s | 4.50 s |
| 3 | 4.55 s | 4.59 s |

Both wrote 16 runs of 7,654 bytes, and the workers peaked at 14.2–15.3 MiB.
- **This is lower than in the bench,** where each worker forks from a process that has already run the
  pipeline.
- **The switch only chooses the buffer:** a conditional expression once per map task.

## Ideal on this host

**Counting (estimate).**
- **One core:** perf/000's word count in C does one hash update a word, at 17.3 ns. For 44,580,000 rows
  that is 771.2 ms.
- **Four cores:** four copies at once ran 2.42× faster than one (717.6 ÷ 297.0 ms), as the clock fell
  to 2.9 GHz. So 771.2 ÷ 2.42 = **319 ms**.

**Reading (estimate).**
- **From the NVMe drive:** 2,147,839,961 bytes ÷ 2.17 GB/s = **0.99 s**.
- **From the page cache:** four readers at perf/000's 17.7 GB/s take 0.12 s.

**Reading and counting overlap,** so the ideal is the larger part:
- **in the bench's state,** where nearly the whole log came from the drive: **0.99 s**;
- **in the probes' state,** where 6,682 MiB of 12,288 came from the drive over six passes, 54% a pass:
  1,168 MB ÷ 2.17 GB/s + 980 MB ÷ 17.7 GB/s = **0.59 s**.

## Practical in CPython

**Five single-core counts of the 256 MiB log's third field** (CPU 3, 5 runs each):

| Count | A row |
| --- | --- |
| `re.findall` of the third field, `Counter.update` | 445.4 ns |
| `line.split(b",", 3)[2]` in a generator | 288.2 ns |
| `map(bytes.split, ...)`, then `itemgetter(2)` | 273.1 ns |
| The same, with at most 3 splits | 267.2 ns |
| **A list comprehension of `line.split(b",", 3)[2]`** | **251.6 ns** |

**The list comprehension is cheapest.** Since CPython 3.12, a comprehension runs inline in its function,
with no generator frame per item. `Counter.update` then counts the list in C.

**On four forked processes over the same newline-aligned quarters as the job,** alternating with
`aggregate` at 01:22:14:

| Round | Practical | `aggregate`, combiner on |
| --- | --- | --- |
| 1 | 2.90 s | 4.39 s |
| 2 | 2.88 s | 4.36 s |
| 3 | 2.89 s | 4.44 s |

**A first attempt ran both in one process, and the job refused to start.** The practical's
`multiprocessing.Pool` had left helper threads' malloc arenas mapped: 257,716,224 bytes of address
space. Every forked worker would have inherited that against its 128 MiB `RLIMIT_AS` cap. `run_job`'s
budget check (record 026) caught it before forking.

**The gap is in the map task.** Single-core over the 256 MiB log, 5 runs each, at 01:24:37:

| Single-core | A row |
| --- | --- |
| The practical's count | 240.6 ns [1,334.6–1,346.5 ms in all] |
| **`map_task`, combiner on** | **370.2 ns** [2,048.9–2,081.1 ms] |
| `map_task`, combiner off | 1,030.1 ns [5,712.2–5,785.4 ms] |

**Why the combining map task costs 130 ns a row more (estimates):**

| Cost | A row |
| --- | --- |
| Splitting all five fields instead of four | about 15 ns |
| Two generator expressions, rows and pairs | perf/000's 13.8 ns an item each, 28 ns |
| A pair tuple | about 15 ns |
| `extend`'s three probes and a fold call (record 029: 110 ns), against `Counter`'s C loop | about 65 ns |

## Gap

| Run | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Bench, combiner on | 4.68–5.41 s | 0.99 s | 4.7–5.5× | — | — |
| Probes, combiner on | 4.36–4.44 s | 0.59 s | 7.4–7.5× | 2.88–2.90 s | 1.51–1.54× a round |
| Bench, combiner off | 26.56–28.80 s | 0.99 s | 26.8–29.1× | about 2.9 s, from the probes | about 9–10× |
| Bench, `awk \| gnusort \| uniq -c` | 20.69–22.38 s | 0.99 s | 20.9–22.6× | — | — |

**The practical ran in a warmer cache than the bench,** so the uncombined job's ratio to it is
approximate. Both are bound by the CPU, not the disk: the practical needs about 2.8 s of CPU per
worker at single-core speed.

**The job is within 1.54× of the cheapest CPython count while keeping what the count cannot.**
- Its memory is bounded by a budget.
- It spills when keys outnumber the budget.
- It handles any associative fold, and a partitioned, sorted output.

**The remaining 1.5× is per-row interpreter work.** A map task that counted with `Counter.update` would
close most of it. That trades the general fold for COUNT and SUM only.

**Without a combiner, every row crosses the shuffle.** The job then costs 5.3–5.7× as much, and 26.8–29.1×
the ideal. That is the measured case for folding before the shuffle.
