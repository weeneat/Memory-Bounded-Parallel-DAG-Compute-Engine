# Perf record 040: cutting a plan into stages

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `stages` at `67f1483` "Cut a plan into stages", loaded from `work/code-67f1483` |
| Command | From the repository root: `CODE=work/code-67f1483 taskset -c 3 python3 -u work/stages_probe_67f1483.py` (`work/stages-probe-67f1483.txt`) |
| Ideal | A C walk that keys each node in a hash table once: 10 ns a node (an estimate; perf/000 measures no graph walk) |
| Practical baseline | A hand-written cutter that gives the same stages, checked stage by stage: an iterative depth-first search with sets to reject cycles, then each narrow chain walked by appending and reversed once |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 02:13:02: load 0.33, package 62 °C, MemAvailable 4,115 MiB, and `top` showed nothing busy. At 02:13:18: load 0.48, package 86 °C |
| Workload | DESIGN's reference job (6 nodes, 3 stages); record 038's diamond join (7 nodes, 4 stages); chains of a `read_csv` and 1,000, 5,000 or 20,000 `map`s (1 stage). Each call is repeated 20,000, 20,000, 50, 10 and 3 times a run; 7 runs, interleaved |

## Results

| Plan | `stages` (ours) | `order` alone | Practical |
| --- | --- | --- | --- |
| Reference job, 6 nodes | **16.36 µs [15.77–16.52]** | 11.02 µs [10.77–11.09] | 5.37 µs [5.06–5.87] |
| Diamond join, 7 nodes | **19.80 µs [19.10–19.98]** | 12.52 µs [12.29–12.66] | 6.99 µs [6.74–7.48] |
| Chain, 1,001 nodes | **1,846 µs [1,758–1,893]** | 1,697 µs [1,631–1,749] | 328 µs [288–376] |
| Chain, 5,001 nodes | **10,662 µs [10,376–10,730]** | 8,561 µs [8,162–8,655] | 1,713 µs [1,406–1,993] |
| Chain, 20,001 nodes | **70,412 µs [69,639–71,365]** | 36,540 µs [35,927–37,302] | 8,389 µs [7,159–9,587] |

## Where the time goes

**`stages` is `order` plus the walks,** so its time less `order`'s is the walks' cost:

| Plan | `stages` − `order` | A node |
| --- | --- | --- |
| Reference job | 5.34 µs | 0.89 µs |
| Chain, 1,001 | 149 µs | 0.15 µs |
| Chain, 5,001 | 2,102 µs | 0.42 µs |
| Chain, 20,001 | 33,873 µs | 1.69 µs |

**The walk is quadratic.**
- Each `nodes.insert(0, node)` moves every pointer already in the list one slot along.
- A chain of n narrow nodes costs n²/2 moves: 12.5 million for 5,000 nodes, 200 million for 20,000.
- From 5,001 to 20,001 nodes, 4× the nodes, the walks' time grew 16.1×.

**The practical appends instead, and reverses once at the end,** which is linear: 342.6 ns a node at
5,001 nodes, 419.4 at 20,001.

**On small plans, most of the time is `order`'s `graphlib`:** 11.02 of 16.36 µs. Record 035 measured
that `graphlib` always searches for a cycle and makes an object per node. The practical's set-based
search costs much less.

## Ideal on this host (estimates)

**A C walk at 10 ns a node:**
- 0.06 µs for the reference job's 6 nodes;
- 50 µs for 5,001 nodes;
- 200 µs for 20,001 nodes.

## Gap

| Plan | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Reference job, 6 nodes | 16.36 µs | 0.06 µs | 273× | 5.37 µs | 3.05× |
| Chain, 5,001 nodes | 10,662 µs | 50 µs | 213× | 1,713 µs | 6.22× |
| Chain, 20,001 nodes | 70,412 µs | 200 µs | 352× | 8,389 µs | 8.39× |

## Decision

**Planning is negligible for real plans.** The reference job is cut in 16.36 µs, against the 4.4 s that
record 032's 2 GiB count took.

**The quadratic walk is still a defect with a three-line fix:** append, then reverse. The fix is
recorded here and made in its own commit. `graphlib` stays, for the reasons in record 035.
