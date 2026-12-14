# Perf record 036: the single-process reference run

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `run_local` and its operators at `6cb42ce` "Build pipelines lazily with Dataset", loaded from `work/code-6cb42ce` |
| Command | From the repository root: `CODE=work/code-6cb42ce taskset -c 3 python3 -u work/local_run_probe_6cb42ce.py` (`work/local-run-probe-6cb42ce.txt`). Two checks of the collector, run the same way: `work/local_run_gc_checks_6cb42ce.py` (`work/local-run-gc-timing-6cb42ce.txt`), at 01:48:56 |
| Protocol | `gc.collect()` before each timed run, so each starts the collector from the same state. `gc.callbacks` count the collections inside each run and time them. 7 runs of each case, interleaved |
| Ideal | Reading and parsing at perf/000's C rate, 8.75 ns a row; filtering and projecting at 5 ns a row; sorting at 5 ns a comparison. The last two are estimates |
| Practical baseline | The cheapest CPython code found that gives the same list: split off only each row's last two fields, take the path from the rows kept, and sort twice by C key functions |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 01:46:02: load 0.13, package 62 °C, MemAvailable 3,484 MiB, and `top` showed nothing busy. At 01:46:26: load 0.58, package 83 °C |
| Workload | `work/access-16MiB-slice.csv`, the 256 MiB log's first 16,777,199 bytes: 348,218 rows. The reference pipeline: `read_csv`; a `filter` of statuses starting with 5, which keeps 99,375 rows; a `map` to `(path, int(ms))`; then `sort_by((-ms, path))` |

## Results

| Case | Median [range] | A row | Collections; time in them |
| --- | --- | --- | --- |
| **`run_local`, the whole pipeline (ours)** | **404.5 ms [396.4–410.1]** | **1,162 ns** | **174; 65.2 ms [62.7–67.4]** |
| `run_local`, collector off | 341.9 ms [340.1–345.0] | 982 ns | 0 |
| `read_local` alone (ours), `Row(*fields)` | 231.1 ms [228.7–232.9] | 664 ns | 174; 66.1 ms [63.0–68.4] |
| `read_local` alone, collector off | 168.8 ms [164.0–170.7] | 485 ns | 0 while timed (see below) |
| Reading with `Row._make(fields)` | 221.1 ms [211.6–225.2] | 635 ns | 174; 66.2 ms |
| Reading plain lists of fields | 182.2 ms [175.8–185.6] | 523 ns | 174; 89.0 ms |
| `filter` alone, 348,218 rows | 25.2 ms [25.0–27.5] | 72.5 ns | 0 |
| `map` alone, 99,375 records | 22.9 ms [22.3–25.4] | 231 ns a record | 0 |
| `sort_by` alone, 99,375 records | 83.2 ms [80.5–91.4] | 837 ns a record | 0 |
| Lists, with the predicate and projection inlined, sorted once by the same key | 337.5 ms [332.5–340.9] | 969 ns | 174; 91.0 ms |
| The same, sorted twice by C key functions | 285.3 ms [281.4–298.5] | 819 ns | 174; 89.9 ms |
| **Practical: `rsplit`, then two C-key sorts** | **143.2 ms [139.1–147.3]** | **411 ns** | **0** |

**The collector-off read reports one collection a run, but outside the timed span.** It started 27.1–31.1
ms after the timer stopped, just after freeing the rows ended.

## Where `run_local`'s time goes

### 1. Reading: 231.1 ms, 57% of the run

**For each row, `line.split(",")` makes a list and five `str` objects.**

**`Row(*fields)` then calls the namedtuple's generated `__new__`.** That is a Python lambda which packs
its five arguments into a tuple and passes it to `tuple.__new__`.

**Plain lists cost 140 ns a row less.**

**`Row._make(fields)` saves 29 ns a row of that.** It is a classmethod that passes the list straight to
`tuple.__new__` and checks the length.

### 2. The collector: 65.2 ms in 174 collections, 16% of the run

**Turning the collector off saves 62.6 ms.**

**Why 174 collections.**
- CPython starts a collection each time the number of tracked objects grows by 2,000. That is
  `gc.get_threshold()[0]`, which gives `(2000, 10, 0)`.
- A row's split list is freed at once, so each row leaves one tracked object alive: its `Row`.
- 348,218 ÷ 2,000 = 174.1, so 174 collections.

**Tuples of `str` and `int` start none.**
- CPython 3.14.1 stopped tracking most tuples whose items are untracked, such as `str` and `int`, and
  now counts only tracked objects (NEWS, gh-139951).
- So `map`'s `(path, ms)` pairs and `sort_by`'s key tuples start no collections.
- Namedtuple rows, a subclass of tuple, and lists do.
- That is also why the practical variant makes none: it keeps only `(path, ms)` tuples.

**Each collection is incremental.** It takes the young generation and part of the old (NEWS, gh-108362, in
3.13.0a6). 3.14.4 still runs it: its gh-148144 fixes a bug in this "incremental GC".
- A collection here averages 0.37 ms.
- A collection over lists costs more: 0.51 ms, probably because a list keeps its items in a second
  block of memory that the collector also reads.

**What a collection costs depends on what else the process holds.**
- A fresh process holding only the rows spent 40.4–43.8 ms in the same 174 collections.
- The first 20 averaged 0.22–0.24 ms each, the middle 20 0.43–0.54 ms, and the last 20 0.001 ms.
- Why the probe's process spends more is not pinned down. It also holds the 99,375-record reference
  list and the pipeline's objects.

### 3. Filter: 25.2 ms, 72.5 ns a row

One call of the user's function through `node.args["fn"]`, a field read and `str.startswith`.

### 4. Map: 22.9 ms, 231 ns a record

A call, two field reads, `int()` parsing the digits, and a new tuple.

### 5. Sort_by: 83.2 ms, 837 ns a record

**It calls the key function 99,375 times,** each call making a `(-ms, path)` tuple.

**It then makes 1,521,573 comparisons of those tuples.** They were counted with a wrapper class whose
`__lt__` adds one; 99,375 × log₂ 99,375 is 1.65 million.

**Sorting twice gives the same list and saves 52.2 ms** (337.5 → 285.3 ms).
- First by path, then stably by ms, descending, both with `operator.itemgetter` keys.
- `reverse=True` keeps equal keys in their order, so records with equal ms stay in path order.

### 6. The rest

**The parts add to 362.4 ms.** The other 42.1 ms is probably mostly freeing the 348,218 rows when
`run_local` returns: freeing them took 27.1–31.1 ms in the timing check.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Reading and parsing 348,218 rows | 3.05 ms | perf/000: C reads and parses 64 KiB blocks of 47.2-byte log rows at 8.7–8.8 ns a row. These rows average 48.2 bytes |
| Filtering and projecting | 1.74 ms | 5 ns a row (estimate) |
| Sorting | 7.61 ms | 1,521,573 comparisons at 5 ns each (estimate) |
| **Total** | **12.4 ms** | |

## Gap

| | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| The reference pipeline, 16 MiB | 404.5 ms | 12.4 ms | 32.6× | 143.2 ms | 2.82× |

**The 261.3 ms between `run_local` and the practical, as differences of medians (estimates):**
- the collector, 62.6 ms;
- sorting by a Python key function, 52.2 ms;
- about 146.5 ms building and freeing a namedtuple of every field of every row, and calling the user's
  functions. The practical makes objects only for the fields it keeps.

**The practical is itself 11.5× the ideal.** CPython still makes a list and three `str` objects for
every row.

## What carries over

**`run_local` is the test oracle, not the parallel path.** Its speed matters only for test time.

**Three findings apply to the parallel stages, as candidates for milestone 6's measurements:**
1. **Records held as namedtuples or lists cost a collection per 2,000 held; tuples of `str` and `int`
   cost none.** A stage that holds records, such as a sort run or a group, should hold plain tuples,
   or pause the collector while it fills.
2. **Sort by C key functions** where the key allows.
3. **Build rows with `Row._make`,** which saves 29 ns a row.
