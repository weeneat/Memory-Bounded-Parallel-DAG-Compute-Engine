# Perf record 038: the join, in the first diamond plan

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `join_local` and `run_local` at `dcf37e3` "Join two Datasets by key", loaded from `work/code-dcf37e3` |
| Command | From the repository root: `CODE=work/code-dcf37e3 taskset -c 3 python3 -u work/join_probe_dcf37e3.py` (`work/join-probe-dcf37e3.txt`). The tuple-tracking check below: `python3 work/tuple_tracking_check.py`, its output appended to the same file |
| Protocol | As record 036: `gc.collect()` before each timed run, and `gc.callbacks` to count and time the collections inside it. 7 runs of each case, interleaved within each of two groups |
| Ideal | Reading and parsing at perf/000's C rate, 8.75 ns a row; filtering and projecting at 5 ns a row; counting at perf/000's C word count rate, 17.3 ns a key; a join probe at 5 ns. All estimates except the first |
| Practical baseline | The cheapest CPython code found that gives the same list: every row split from the right into `(path, status, ms)`, paths counted by `collections.Counter`, then each error row looked up in the counts |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 01:59:28: load 0.24, package 64 °C, MemAvailable 4,128 MiB, and `top` showed nothing busy. At 01:59:40: load 0.41, package 75 °C |
| Workload | Record 036's 16 MiB slice, 348,218 rows. A diamond: `errors` is the error rows as `(path, int(ms))`; `requests` is every row as `(path, 1)`, then `group_by_key().reduce(SUM)`; the job is `errors.join(requests)`. That gives 99,375 records such as `('/api/orders/37', (1098, 1181))` |

## The plan

`order` gives `[read_csv#1, map#4, filter#2, group_by_key#5, map#3, reduce#6, join#7]`.
- **Both branches read the one `read_csv` node,** so the file is read once.
- **`join#7` reads `map#3`, the errors, and `reduce#6`, the counts,** in that order.

## Results

| Case | Median [range] | Per unit | Collections; time in them |
| --- | --- | --- | --- |
| **`run_local`, the diamond job (ours)** | **424.05 ms [413.14–426.16]** | **1,218 ns a row** | **224; 63.4 ms** |
| `run_local`, collector off | 365.85 ms [356.70–377.95] | 1,051 ns a row | 0 |
| **Practical: `rsplit` triples, a `Counter`, lookups** | **216.24 ms [214.07–221.83]** | **621 ns a row** | **49; 25.6 ms** |
| `rsplit` heads, a `Counter`, lookups | 223.57 ms [220.15–228.09] | 642 ns a row | 49; 34.0 ms |
| `join_local(errors, counts)`: index the 300 | 35.41 ms [34.88–38.73] | 356 ns an output record | 49; 16.1 ms |
| `join_local(counts, errors)`: index the 99,375 | 37.07 ms [34.69–40.38] | 373 ns an output record | 49; 18.4 ms |
| A dict lookup, the 300 indexed by `dict()` | 34.61 ms [31.49–35.87] | 348 ns an output record | 49; 17.7 ms |

## What the join costs

**`join_local` is 35.41 ms, 8.4% of the job, and 1.02× a plain dict lookup.**
- The dict lookup gives the same records only because the counts' keys are unique.
- `join_local` also handles repeated keys, by holding a list of values per key.

**Indexing the larger side instead costs 1.66 ms more,** 37.07 against 35.41 ms.
- Each output record costs the same either way.
- What changes is building a 99,375-value index instead of a 300-value one.
- A planner could index the smaller side, but the gain here is small.

**Nearly half of the join's time is in the collector:** 16.1 ms of 35.41, in 49 collections.
- **Each output record `(key, (ms, count))` is a tuple holding a tuple.** CPython tracks it when it is
  created.
- **A flat `(str, int)` or `(str, int, int)` tuple is not tracked.** The check appended to
  `work/join-probe-dcf37e3.txt` shows `gc.is_tracked` false for both, and true for the nested tuple
  until a collection untracks it.
- **So 99,375 outputs ÷ 2,000 gives 49 collections.**
- **The practical pays the same,** since it builds the same nested records.

**The whole job's 224 collections are about 174 for the rows held,** as in record 036, and about 50 for
the join's records and the 300 group lists.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Reading and parsing 348,218 rows | 3.05 ms | perf/000: C reads and parses 64 KiB blocks of log rows at 8.7–8.8 ns a row |
| Filtering and projecting the errors | 1.74 ms | 5 ns a row (estimate) |
| Counting 348,218 paths | 6.02 ms | perf/000's C word count, 17.3 ns a word, splitting included (estimate) |
| Probing 99,375 errors into 300 counts | 0.50 ms | 5 ns a probe, in cache (estimate) |
| **Total** | **11.31 ms** | |

## Gap

| | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| The diamond job, 16 MiB, one process | 424.05 ms | 11.31 ms | 37.5× | 216.24 ms | 1.96× |
| The join alone, 99,375 outputs | 35.41 ms | 0.50 ms (est.) | 71× | 34.61 ms, a dict lookup | 1.02× |

**The new operator is at its practical,** so the job's gap to the practical sits where record 036
found it:
- a namedtuple of every field of every row;
- the user's functions called per row;
- the collector.

**For the parallel join (record 036's list of candidates gains one).**
- A join's output of nested tuples is tracked until its first collection.
- Emitting flat records would avoid that, but it changes the API's shape. Record it as a candidate for
  milestone 6's measurements, not a change now.
