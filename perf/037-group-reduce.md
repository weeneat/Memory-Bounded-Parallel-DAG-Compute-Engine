# Perf record 037: grouping and reducing by key in the reference run

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `run_local`, `group_local` and the `reduce` operator at `a9dbff9` "Group and reduce records by key", loaded from `work/code-a9dbff9` |
| Command | From the repository root: `CODE=work/code-a9dbff9 taskset -c 3 python3 -u work/group_probe_a9dbff9.py` (`work/group-probe-a9dbff9.txt`) |
| Protocol | As record 036: `gc.collect()` before each timed run, and `gc.callbacks` to count and time the collections inside it. 7 runs of each case, interleaved within each of three groups |
| Ideal | Reading and parsing at perf/000's C rate, 8.75 ns a row; filtering and projecting at 5 ns a row; counting at perf/000's C word count rate, 17.3 ns a key; sorting at 5 ns a comparison. All estimates except the first |
| Practical baseline | The cheapest CPython code found that gives the same list: each error row's path split from the right, counted by `collections.Counter` from a list, then sorted |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 01:54:45: load 0.26, package 65 °C, MemAvailable 4,061 MiB, and `top` showed nothing busy. At 01:54:53: load 0.32, package 84 °C |
| Workload | Record 036's 16 MiB slice: 348,218 rows, 99,375 of them errors, over 300 distinct paths. DESIGN's reference job: `read_csv`, `filter` of statuses starting with 5, `map` to `(path, 1)`, `group_by_key`, `reduce(SUM)`, `sort_by((-count, path))`. The top paths: `/api/orders/98` and `/api/users/85` with 380 errors each |

## Results

| Case | Median [range] | Per unit | Collections; time in them |
| --- | --- | --- | --- |
| **`run_local`, the reference job (ours)** | **322.22 ms [317.44–326.06]** | **925 ns a row** | **174; 43.6 ms** |
| `run_local`, collector off | 277.64 ms [274.47–280.51] | 797 ns a row | 0 |
| **Practical: `rsplit`, `Counter` of a list, sorted** | **106.23 ms [105.17–108.68]** | **305 ns a row** | **0** |
| `rsplit`, `Counter` of a generator, sorted | 106.60 ms [105.91–108.59] | 306 ns a row | 0 |
| `rsplit`, a `dict.get` loop, sorted | 107.99 ms [107.56–109.39] | 310 ns a row | 0 |
| `group_by_key` alone, 99,375 pairs | 4.45 ms [4.41–4.86] | 44.8 ns a pair | 0 |
| `reduce(SUM)` alone, 300 groups | 1.24 ms [1.23–1.30] | 12.4 ns a value | 0 |
| `group_by_key` and `reduce` together | 5.74 ms [5.66–7.19] | 57.7 ns a pair | 0 |
| Folding the pairs as they come, a Python loop calling `SUM` | 7.90 ms [7.88–9.25] | 79.5 ns a pair | 0 |
| The last `sort_by` alone, 300 paths | 0.07 ms [0.06–0.07] | 222 ns a path | 0 |

## What the new operators cost

**Grouping and reducing take 5.74 ms, 1.8% of the job.**

**`group_by_key` is 44.8 ns a pair.** For each pair, it does:
- a tuple unpack in a Python `for` loop;
- a dict lookup, which calls `defaultdict`'s `__missing__` to make a list for each new key;
- a list append.

**`reduce(SUM)` is 12.4 ns a value.** `functools.reduce` loops in C and calls `operator.add`, a C
function, with no Python frame per value.

**The job's time is still in reading,** which record 036 measured at 231 ms of a similar run.

**This run is 82 ms shorter than record 036's.** That is mostly because its last sort orders 300
counts rather than 99,375 records, which took 83.2 ms there.

**The collector took 43.6 ms here, against record 036's 65.2 ms, in the same 174 collections.**
- This process holds a 300-entry reference result, where record 036's held 99,375 records.
- That fits record 036's guess that what else the process holds sets a collection's cost. The other
  objects also differ, so it is not proof.

## Grouping, or folding as the pairs come

**A combiner folds each pair into its key's partial as it arrives,** with no list per key. Here that
is a plain Python loop, and it took 7.90 ms against 5.74 ms for grouping then reducing.
- Each pair costs the loop a membership test, a lookup, a call of `SUM` and a store, all from Python
  bytecode.
- Grouping appends in C and reduces in C.

**So in one process, the combiner's case is not CPU time.** It is memory and shuffle volume:
- grouping holds every value until the key's list is reduced, 99,375 list slots here;
- folding holds one partial per key, 300 here.

Record 032 measured the same trade in the parallel engine. On a 2 GiB count, the combiner cut the
shuffle from 576 runs to 16, and the workers' peaks from 64.4–67.4 MiB to 15.4–16.4 MiB.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Reading and parsing 348,218 rows | 3.05 ms | perf/000: C reads and parses 64 KiB blocks of log rows at 8.7–8.8 ns a row |
| Filtering and projecting | 1.74 ms | 5 ns a row (estimate) |
| Counting 99,375 keys | 1.72 ms | perf/000's C word count, 17.3 ns a word, splitting included (estimate) |
| Sorting 300 counts | 0.01 ms | about 2,500 comparisons, 300 × log₂ 300, at 5 ns (estimate) |
| **Total** | **6.52 ms** | |

## Gap

| | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| The reference job, 16 MiB, one process | 322.22 ms | 6.52 ms | 49.4× | 106.23 ms | 3.03× |

**The 216.0 ms between `run_local` and the practical, as differences of medians (estimates):**
- the collector, 44.6 ms (322.22 − 277.64);
- the rest, building a namedtuple of every field of every row, calling the user's two functions, and
  freeing it all, as record 036 found.

The new operators account for at most 5.7 ms of it.

**`run_local` stays the oracle.** The parallel engine runs this job's middle as `aggregate` does, with
the combiner. Records 029–032 measured that.
