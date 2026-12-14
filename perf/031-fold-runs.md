# Perf record 031: folding sorted runs

| | |
| --- | --- |
| Measured code | `dagrun/combine.py` `fold_runs` at `f293509` "Fold the partials of sorted runs by key", loaded from `work/code-f293509` |
| Command | From the repository root: `CODE=work/code-f293509 taskset -c 3 python3 -u work/foldruns_probe_f293509.py`, twice: `work/foldruns-probe-f293509.txt` (small groups only) and `work/foldruns-probe-f293509-2.txt` (both workloads) |
| Ideal | zlib's own decompression of the same blocks, measured; record 023's measured C merge rate, an upper bound; perf/000's C parsing and an add per pair (estimates) |
| Practical baseline | The cheapest CPython fold found that gives the same partials, in the same order, from the same streaming reads |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 22:29:29: load 0.15, package 68 °C, MemAvailable 1,727 MiB. 22:47:14: load 0.00, package 64 °C, MemAvailable 1,753 MiB; it ended at 22:49:00 at 93 °C. Other programs held 7.6 GiB in swap without paging |
| Workload | **Small groups:** 8 sorted runs of 250,000 `(key, int)` pairs with 19-byte keys, where each run shares half its keys with the next. Every key is in two runs: 2,000,000 pairs in, 1,000,000 out. 7,092,516 bytes on disk, 1,288 blocks, 68,006,440 bytes marshalled. **Large groups:** 8 runs of 250,000 pairs over 300 keys of 15 bytes, so about 6,667 pairs a key: 5,779,074 bytes, 1,168 blocks. A `deque(maxlen=0)` consumes each output. Each case 7 times, interleaved |

## Where the time goes

**Each row adds one stage to the one above.** The second run's medians:

| Stage | Small groups | Added | Large groups | Added |
| --- | --- | --- | --- | --- |
| Reading the 8 runs alone (`zlib`, `marshal`, a yield a pair) | 199.4 ms | | 190.8 ms | |
| … and `heapq.merge(key=first)` | 619.1 ms | **419.7 ms, 210 ns a pair** | 655.3 ms | **464.5 ms, 232 ns a pair** |
| … and `itertools.groupby` | 722.5 ms | 103.4 ms | 701.6 ms | 46.3 ms |
| … and the fold: **`fold_runs`, `operator.add`** | **1,033.2 ms [1,009.3–1,070.0]** | 310.7 ms, **311 ns a key** | **778.7 ms [766.7–854.9]** | 77.1 ms, 39 ns a pair |
| `fold_runs`, `min` | 1,041.9 ms | | 778.9 ms | |

The first run gave 1,028.1 ms [1,006.8–1,032.1] for small groups.

**The merge is the largest cost,** 41% of small groups' time and 60% of large groups'. `heapq.merge` is
Python code.
- For each pair it calls the key function and replaces the heap's top entry, a list
  `[key, order, value, next]`.
- It then compares that list with the others.

**With repeated keys a comparison costs more.** Equal keys compare all 15 bytes, then the `order`
field. That is probably why the merge takes 22 ns more a pair on large groups.

**On small groups the fold costs 311 ns per key, for two values.** Each group creates a `map` object
and calls `functools.reduce`, which pulls two values through `itemgetter` and makes one call to `add`.
Then the generator yields a new tuple. Per value, on large groups, the fold costs 39 ns.

**Reading costs 100 ns a pair:**
- `zlib.decompress`, 35 ns;
- `marshal.loads`, 47 ns (164.1 − 70.5 ms, dropping each block's list);
- the generator's yield, 18 ns.

A first version of the probe kept every block's list alive. That took 1,252 ms, most likely because
2,000,000 live tuples lengthen each pass of the garbage collector, and their memory had to be faulted
in.

## Alternatives

| Variant | Small groups | Large groups | Same work? |
| --- | --- | --- | --- |
| **`fold_runs` (ours): `reduce(fold, map(second, group))`** | **1,033.2 ms** | **778.7 ms** | — |
| The fold as a Python loop: `_, partial = next(group)`, then `partial = fold(partial, value)` | 849.0 ms [846.7–859.2] | 788.9 ms [777.3–796.7] | yes |
| SUM only: `sum(map(second, group))` | 910.3 ms | 730.3 ms | SUM only |
| `heapq.merge` without `key=` | 1,039.4 ms | 911.4 ms | no: equal keys fold in value order, not run order |
| Every partial in one dict, then `sorted` | 656.6 ms | 419.3 ms | no: memory grows with the keys |

**The loop is 1.22× faster on small groups and 1.3% slower on large ones,** inside the spread.
- On small groups it skips the `map` object and the `reduce` call per group.
- On large groups each value costs about 39 ns either way. The loop's bytecodes cost what `map`'s and
  `itemgetter`'s C calls cost.

**Leaving out `key=` is no faster even on distinct keys,** and 17% slower on repeated keys.
- Without it, `heapq.merge` compares `(key, value)` tuples.
- Equal keys then compare their values too.

**Folding in one dict is 1.57–1.86× faster,** but it is hash aggregation, with memory that grows with
the partition's keys. Sorted runs are what keep a reduce within a budget.

## Ideal on this host

| Part | Small groups | Large groups | Source |
| --- | --- | --- | --- |
| zlib decompression of the blocks | 70.5 ms [68.8–71.1] | 62.5 ms [61.3–62.6] | measured, each output dropped |
| Parsing 2,000,000 records in C | 7.0 ms | 7.0 ms | perf/000's 3.5 ns a row (estimate) |
| Merging 2,000,000 records in C | 182.5 ms | 182.5 ms | record 023's measured `merge_rows`, 198.6 ms ÷ 2,176,388 rows = 91.25 ns a row (estimate; an upper bound, since it rescans each line's length and writes its output) |
| Folding: an add a pair | 2.0 ms | 2.0 ms | 1 ns a pair (estimate) |
| Reading the runs from the page cache | 0.7 ms | 0.6 ms | 7,092,516 and 5,779,074 bytes at perf/000's 9.71 GB/s (estimate) |
| **Total** | **262.7 ms** | **254.6 ms** | an estimate, and an upper bound |

## Practical in CPython

- **Small groups:** the Python loop, 849.0 ms.
- **Large groups:** ours, 778.7 ms. The loop took 788.9 ms.
- **Record 023's block-wise merge,** 1.71× faster than `heapq.merge` on rows, would also apply here.
  It is one of the two changes left to the user, and is not counted.

## Gap

| Workload | Measured | Ideal | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Small groups, `add` | 1,028.1–1,033.2 ms | ≤ 262.7 ms (est.) | ≥ 3.91–3.93× | 849.0 ms | 1.21–1.22× |
| Large groups, `add` | 778.7 ms | ≤ 254.6 ms (est.) | ≥ 3.06× | 778.7 ms | 1.00× |

**The aggregate job's reduces see either case.**
- **With a combiner:** a few hundred keys, in one partial per map task and spill. The reduce is then
  milliseconds either way.
- **Without one:** groups of thousands, where the two folds cost the same.

So `reduce` stays for now. **The loop is the change to make** when a job reduces many distinct keys,
such as milestone 4's joins and group-bys.
