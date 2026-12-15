# Perf record 049: grouping and joining a hash shuffle's runs

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `merge_pairs`, `group_runs` and `join_groups` at `f13c352` "Group and join a hash shuffle's runs", loaded from `work/code-f13c352` |
| Command | From the repository root, twice: `CODE=work/code-f13c352 taskset -c 3 python3 -u work/readers_probe_f13c352.py` (`work/readers-probe-f13c352.txt`) |
| Ideal | zlib's measured decompression, perf/000's C parse rate and C merging, grouping and emitting at a few ns a pair: estimates except the first |
| Practical baseline | A stable block-wise merge by key, record 023's made stable, with the same `groupby`; the same join loop over its groups, with nested `for` loops. Each was checked equal to ours before timing |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 03:24:17: load 0.24, package 70 °C, MemAvailable 2,664 MiB; `top` at 03:23:35 showed nothing busy. At 03:24:25: load 0.36, package 84 °C |
| Workload | **The reference job's shuffle.** Four map tasks each take a quarter of the 16 MiB slice's 99,375 error pairs `(path, 1)`, 300 distinct paths, and spill them into 4 partitions. **Budgets:** 64 MiB gives each partition 4 runs and 48 blocks in all, 37,707 bytes compressed and 2,806,290 marshalled; 1 MiB gives each partition 24 runs. **The join's right side** is each path's count over all 348,218 rows, 300 pairs, shuffled the same way; the join gives 99,375 pairs. Each case covers all 4 partitions; outputs are drained with `deque(maxlen=0)`. `gc.collect()` before each run, with `gc.callbacks` counting collections; 7 runs per case, interleaved |

## Correction: rerun without the input held

**The runs below held the probe's 99,375 input pairs in a list while timing.** Record 050 found that
every collection walks such a list. The probe now deletes it before timing, and was run twice more.
- **When:** 2026-12-15 03:35:12, load 0.42, package 79 °C, MemAvailable 2,624 MiB; at 03:35:20, load 0.51,
  package 94 °C.
- **Files:** the rerun is `work/readers-probe-f13c352.txt`; the first runs are in
  `work/readers-probe-f13c352-errors-held.txt`.

| Case | Rerun 1 | Rerun 2 | First runs, input held |
| --- | --- | --- | --- |
| Runs drained, 64 MiB | 9.76 ms [9.57–10.84] | 10.02 ms [9.94–10.08] | 12.50–12.53 ms |
| Merge drained, 64 MiB | 29.26 ms [29.08–30.45] | 29.84 ms [29.37–31.40] | 32.73–33.61 ms |
| **`group_runs`, 64 MiB** | **33.18 ms** [32.71–34.73] | **34.29 ms** [33.83–35.38] | 36.39–36.84 ms |
| Practical: block-wise, 64 MiB | 15.28 ms [15.20–16.59] | 15.52 ms [15.31–17.25] | 19.00–19.09 ms |
| In memory, unbounded, 64 MiB | 17.01 ms [16.82–19.11] | 17.17 ms [17.01–19.35] | 21.31–21.34 ms |
| Runs drained, 1 MiB | 8.98 ms [8.97–9.32] | 9.36 ms [9.26–9.56] | 8.85–9.05 ms |
| Merge drained, 1 MiB | 48.10 ms [45.60–49.12] | 47.68 ms [46.24–49.44] | 51.50–52.59 ms |
| **`group_runs`, 1 MiB** | **50.10 ms** [49.41–54.69] | **50.91 ms** [49.50–58.90] | 55.71–57.57 ms |
| Practical: block-wise, 1 MiB | 19.87 ms [19.58–24.09] | 20.02 ms [19.66–28.95] | 24.94–25.16 ms |
| In memory, unbounded, 1 MiB | 20.89 ms [20.58–23.36] | 21.01 ms [20.67–23.48] | 25.85–26.14 ms |
| **`join_groups`, 64 MiB** | **41.86 ms** [41.25–42.85] | **43.02 ms** [41.82–43.43] | 45.04–45.12 ms |
| The same join with nested loops | 41.14 ms [39.97–41.94] | 39.84 ms [39.73–41.72] | 43.32–43.56 ms |
| Practical join: block-wise, nested | 22.12 ms [22.06–22.30] | 23.64 ms [22.34–24.22] | 25.67–25.88 ms |
| `zlib.decompress` of the 48 blocks | 1.41 ms [1.40–1.44] | 1.41 ms [1.40–1.47] | 1.39–1.40 ms |
| `marshal.loads` of them, all kept | 12.30 ms [12.25–13.67] | 12.20 ms [12.09–12.85] | 16.55–17.08 ms |

**Only the cases that set off collections changed.** The 1 MiB runs, which set off none, drain in the same
time. Walking the 99,375-slot list cost about 0.086 ms per collection: (12.50 − 9.76) ÷ 32.

**The corrected gaps:**

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| `group_runs`, 64 MiB | 33.18 / 34.29 ms | 3.23 ms | 10.3× / 10.6× | 15.28 / 15.52 ms | **2.17× / 2.21×** |
| `group_runs`, 1 MiB | 50.10 / 50.91 ms | 4.52 ms | 11.1× / 11.3× | 19.87 / 20.02 ms | **2.52× / 2.54×** |
| `join_groups`, 64 MiB | 41.86 / 43.02 ms | 3.73 ms | 11.2× / 11.5× | 22.12 / 23.64 ms | **1.89× / 1.82×** |

**The conclusions stand.**
- `heapq.merge` takes 19.50–19.82 ms of `group_runs` with 4 runs a partition, and 38.32–39.12 ms with 24,
  by subtraction.
- The block-wise merge is now the larger share faster.
- Nested loops in the join saved 0.72 and 3.18 ms, too unsteady to act on.

## Results, first runs (input held)

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 | A pair | Collections, 7 runs |
| --- | --- | --- | --- | --- |
| Runs drained, 64 MiB | 12.50 ms [12.39–15.79] | 12.53 ms [12.46–16.14] | 126 ns | 224 |
| Merge drained, 64 MiB | 33.61 ms [32.24–36.22] | 32.73 ms [32.47–35.73] | 329–338 ns | 252 |
| **`group_runs`, 64 MiB** | **36.84 ms** [36.27–38.43] | **36.39 ms** [36.18–39.21] | 366–371 ns | 252 |
| Practical: block-wise, 64 MiB | 19.09 ms [18.48–21.48] | 19.00 ms [18.90–23.54] | 191–192 ns | 259 |
| In memory, unbounded, 64 MiB | 21.31 ms [20.91–21.63] | 21.34 ms [21.14–24.62] | 214–215 ns | 224 |
| Runs drained, 1 MiB | 8.85 ms [8.80–9.28] | 9.05 ms [9.02–9.08] | 89–91 ns | 0 |
| Merge drained, 1 MiB | 51.50 ms [50.01–52.91] | 52.59 ms [50.57–57.52] | 518–529 ns | 322 |
| **`group_runs`, 1 MiB** | **55.71 ms** [54.50–60.33] | **57.57 ms** [54.92–64.41] | 561–579 ns | 322 |
| Practical: block-wise, 1 MiB | 25.16 ms [24.74–28.70] | 24.94 ms [24.77–28.10] | 251–253 ns | 322 |
| In memory, unbounded, 1 MiB | 25.85 ms [25.66–30.67] | 26.14 ms [25.55–28.63] | 260–263 ns | 322 |
| **`join_groups`, 64 MiB** | **45.12 ms** [44.68–47.37] | **45.04 ms** [44.79–49.63] | 453–454 ns | 252 |
| The same join with nested loops | 43.56 ms [42.97–46.87] | 43.32 ms [43.04–47.18] | 436–438 ns | 252 |
| Practical join: block-wise, nested | 25.67 ms [25.58–30.61] | 25.88 ms [25.66–29.29] | 258–260 ns | 259 |
| `zlib.decompress` of the 48 blocks | 1.39 ms [1.38–1.56] | 1.40 ms [1.38–1.46] | 14 ns | 0 |
| `marshal.loads` of them, all kept | 17.08 ms [16.79–20.44] | 16.55 ms [16.44–19.32] | 167–172 ns | 224 |

## Where `group_runs`'s time goes

**By subtraction of medians:**

| Part | 64 MiB, 4 runs a partition | 1 MiB, 24 runs a partition |
| --- | --- | --- |
| Reading the runs: zlib, `marshal.loads`, `yield from` | 12.50–12.53 ms | 8.85–9.05 ms |
| `heapq.merge` | 20.20–21.11 ms, 203–212 ns a pair | 42.65–43.54 ms, 429–438 ns a pair |
| `groupby` and each key's list | 3.23–3.66 ms | 4.21–4.98 ms |

**`heapq.merge` is most of it,** and it grows with the number of runs.
- **It is Python code:** `Lib/heapq.py` has no C version of `merge`.
- **Every pair costs a resumed generator,** a key call and a `heapreplace` over a heap of `[key, order,
  value, next]` lists.
- **The heap's depth is log₂ of the runs:** 2 for 4 runs, about 4.6 for 24.

**The block-wise merge does the per-pair work in C.**
- Each round cuts every held block with `bisect`, joins the slices and sorts them with `list.sort`.
- Timsort finds the sorted slices as runs and merges them.
- Python's own work is a few operations per block, not per pair.
- **It is faster than sorting the whole partition in memory,** 19.09 against 21.31 ms, and it holds one
  block per run.

**Stability needs one change from record 023's version.**
- A round takes the pairs equal to the bound only from runs up to the first whose block ends at it, using
  `bisect_right`; later runs keep theirs for a later round, using `bisect_left`.
- So equal keys come in the runs' order, and each round uses up exactly one block.
- The probe checked its groups equal ours, value order included, for both budgets.

## Collections

**Blocks of more than 2,000 pairs set off a collection as they are read.**
- A 64 KiB block holds about 2,070 of these pairs, and the young generation's threshold is 2,000 new
  tracked objects.
- `marshal.loads` makes each pair's tuple as a tracked object.
- So the 64 MiB runs take 32 collections per drain, and the 1 MiB runs, one block of about 1,024 pairs
  each, none.
- **That is why 64 MiB runs read slower,** 12.50 against 8.85 ms: about 0.11 ms a collection.

**The first run of this probe held the slice's 348,218 rows as lists while timing.**
- Every collection then cost about 0.49 ms, since CPython 3.14's incremental collector scans part of the
  old generation at each young collection.
- `group_runs` took 47.95 ms instead of 36.84 (`work/readers-probe-f13c352-rows-held.txt`).
- The probe now keeps no rows. **A reduce task that holds many tracked objects would pay the same.**

## Ideal on this host (estimates)

| Part | 64 MiB | 1 MiB | Source |
| --- | --- | --- | --- |
| zlib decompression | 1.39 ms | 1.40 ms | measured for 64 MiB; the same marshalled bytes for 1 MiB (estimate) |
| Parsing the pairs in C | 0.35 ms | 0.35 ms | 99,375 × perf/000's 3.5 ns a row (estimate) |
| Merging in C | 0.99 ms | 2.28 ms | log₂ of the runs, 2 or 4.6 comparisons of 13-character keys, at 5 ns each (estimate) |
| Grouping | 0.50 ms | 0.50 ms | 5 ns a pair (estimate) |
| **Sum** | **3.23 ms** | **4.52 ms** | an estimate |

**The join adds 0.50 ms for emitting 99,375 pairs at 5 ns (estimate),** so its ideal is 3.73 ms. The right
side's 300 pairs are negligible.

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| `group_runs`, 64 MiB | 36.84 / 36.39 ms | 3.23 ms | 11.4× / 11.3× | 19.09 / 19.00 ms | **1.93× / 1.92×** |
| `group_runs`, 1 MiB | 55.71 / 57.57 ms | 4.52 ms | 12.3× / 12.7× | 25.16 / 24.94 ms | **2.21× / 2.31×** |
| `join_groups`, 64 MiB | 45.12 / 45.04 ms | 3.73 ms | 12.1× / 12.1× | 25.67 / 25.88 ms | **1.76× / 1.74×** |

**The practical is itself 5.6–5.9× the ideal (est.).** CPython makes a tuple for every pair, and
`marshal.loads` takes 167–172 ns a pair with the collections it sets off.

**The join's own work is 8.28–8.65 ms** (45.12 − 36.84 and 45.04 − 36.39), 83–87 ns per output pair.
Nested `for` loops instead of a generator expression under `yield from` save 1.56–1.72 ms, or 3.5–3.8%.

## Decision

**No change in this record.**
- **Replacing `heapq.merge` would halve `group_runs`:** a stable block-wise merge would save 17–32 ms here,
  and more with more runs. That is the question already put to the user, and this record gives it
  numbers. The work goes on with the range reader, the stage tasks and the driver meanwhile, which do not
  depend on how a partition's runs are merged.
- **Nested loops in `join_groups`** are a 3.5–3.8% gain. That is not worth a commit alone; take it if the
  join changes.
- **The collector's cost depends on what a worker holds.** Watch it when a reduce task runs in a worker.
