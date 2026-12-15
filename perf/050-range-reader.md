# Perf record 050: reading a key range of a range shuffle's runs

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `range_of` at `2930266` "Read a key range of a range shuffle's runs", loaded from `work/code-2930266` |
| Command | From the repository root, twice: `CODE=work/code-2930266 taskset -c 3 python3 -u work/range_probe_2930266.py` (`work/range-probe-2930266.txt`). The first runs, with the input held while timing, are in `work/range-probe-2930266-pairs-held.txt` |
| Ideal | zlib's measured decompression, perf/000's C parse rate, and C merging and emitting at a few ns a pair, with each pair read once: estimates except the first |
| Practical baseline | Record 049's stable block-wise merge by key, giving each range in chunks. It starts each run at its first block that reaches `low`, reading and dropping the blocks before it, and ends at the first round past `high`. A second version seeks past those blocks instead, with an index of each block's offset and last key built by a pass that is not timed. Both were checked equal to ours before timing |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs on ext4 under `work/`, in the page cache |
| State | 2026-12-15 03:34:01: load 0.56, package 72 °C, MemAvailable 2,627 MiB; `top` at 03:30:11 showed nothing busy. At 03:34:37: load 0.75, package 92 °C |
| Workload | **A range shuffle of the 16 MiB slice:** four map tasks each take a quarter of its 348,218 rows as `(ms, path)` pairs and spill them into one partition, sorted, sampling every 256th key. **Budgets:** 64 MiB gives 4 runs of about 38 blocks each, 151 blocks and 1,507,383 compressed bytes in all; 2 MiB gives 40 runs of about 4 blocks, 163 in all. **Ranges:** 3 bounds at the sorted sample's quarters, 501, 1002 and 1502 for 64 MiB and 487, 978 and 1480 for 2 MiB, cut 4 ranges; with 64 MiB they hold 87,052, 87,128, 87,227 and 86,811 pairs. A case reads all 4 ranges, unless it names one, and drains them with `deque(maxlen=0)`. `gc.collect()` before each run, with `gc.callbacks` counting collections; 7 runs per case, interleaved. Nothing large is held while timing (see below) |

## Results

**Medians of 7, from two runs of the probe.** "A pair" divides by all 348,218 pairs.

| Case | Run 1 | Run 2 | A pair | Collections, 7 runs |
| --- | --- | --- | --- | --- |
| **`range_of`, 4 ranges, 64 MiB** | **323.08 ms** [318.98–330.58] | **325.67 ms** [321.22–325.95] | 928–935 ns | 2,646 |
| `merge_pairs` once, 64 MiB | 111.58 ms [109.54–118.52] | 113.58 ms [111.71–121.81] | 320–326 ns | 1,036 |
| The runs read once, 64 MiB | 49.74 ms [48.71–55.25] | 49.73 ms [49.17–50.93] | 143 ns | 1,036 |
| Practical: block-wise, 64 MiB | 130.92 ms [130.02–136.94] | 133.29 ms [132.05–139.17] | 376–383 ns | 2,660 |
| Practical with a block index, 64 MiB | 66.76 ms [64.92–68.59] | 66.50 ms [65.46–68.13] | 191–192 ns | 1,148 |
| **`range_of`, 4 ranges, 2 MiB** | **515.98 ms** [510.80–522.35] | **518.79 ms** [516.77–523.55] | 1,482–1,490 ns | 2,807 |
| `merge_pairs` once, 2 MiB | 183.61 ms [180.43–185.72] | 185.43 ms [182.23–191.84] | 527–533 ns | 1,050 |
| The runs read once, 2 MiB | 51.46 ms [50.17–52.53] | 51.03 ms [50.09–52.94] | 147–148 ns | 1,029 |
| Practical: block-wise, 2 MiB | 206.89 ms [203.49–208.18] | 203.75 ms [201.77–207.79] | 585–594 ns | 2,814 |
| Practical with a block index, 2 MiB | 163.17 ms [158.33–169.51] | 163.01 ms [160.40–166.29] | 468–469 ns | 1,883 |
| Range 0 alone, 64 MiB | 32.51 ms [32.39–34.61] | 32.77 ms [32.40–33.99] | | 280 |
| Range 1 alone, 64 MiB | 65.30 ms [64.88–67.82] | 65.18 ms [64.55–66.44] | | 539 |
| Range 2 alone, 64 MiB | 97.30 ms [95.13–100.31] | 98.02 ms [96.95–101.85] | | 784 |
| Range 3 alone, 64 MiB | 124.92 ms [123.04–127.76] | 126.68 ms [125.09–128.34] | | 1,036 |
| `zlib.decompress` of the 151 blocks | 14.83 ms [14.73–15.54] | 14.93 ms [14.79–15.30] | 43 ns | 0 |

## Every range reads the runs from their starts

**Range p's time grows with p:** 32.51, 65.30, 97.30 and 124.92 ms, or 1.00, 2.01, 2.99 and 3.84 times
range 0.
- Range p merges every pair below its upper bound, and `dropwhile` throws away those below its lower
  bound.
- So the four ranges merge 870,857 pairs, 2.50 times the 348,218 they give, and take 2.80–2.90 times
  one merge of everything.
- **With P ranges, the runs are merged (P + 1) ÷ 2 times:** 2.5 times for 4 ranges, 4.5 for 8.

**Parallel tasks do not hide this.** The last range merges every run from start to end, so a sort stage
can take no less than one whole merge, however many workers share it. Milestone 6 measures scaling over
1, 2 and 4 CPUs, so this must be fixed before then.

## What an index would save

**The practical with an index seeks each run to the first block that reaches `low`:**
- 66.50–66.76 ms instead of 130.92–133.29 for 4 runs, 49–50% less;
- 163.01–163.17 ms instead of 203.75–206.89 for 40 runs, 20–21% less.

**The saving is smaller with 40 runs because their blocks are few.**
- A run of about 4 blocks has a block at each bound, which the two ranges that share the bound both read.
- Counted from the runs' blocks: with an index, the 4 ranges read 283 of the 163 blocks, 1.74 times. With
  4 runs of about 38 blocks they read 163 of 151, 1.08 times.

## Holding a list while timing

**The first runs of this probe kept its 348,218 input pairs in a list while timing**
(`work/range-probe-2930266-pairs-held.txt`).
- `range_of`'s 4 ranges took 437.07–453.06 ms, and one read of the runs 99.49–101.85 ms.
- Without the list they take 323.08–325.67 and 49.73–49.74 ms.

**The pairs are not the cause, the list is.**
- CPython 3.14 creates a tuple of untracked objects untracked when a display such as `(a, b)` builds it;
  `gc.is_tracked` confirms it.
- A tuple that `marshal.loads` makes starts tracked, and a collection later untracks it.
- **The list itself is tracked,** and the old-generation part of each collection walks all of its
  348,218 slots: about 0.34 ms each time, by the difference.
- A read of the runs sets off one collection per block, since a block makes about 2,300 tracked tuples
  against a threshold of 2,000. So the list doubled the read.

**The probe's own check then left a list of 86,811 values alive,** which added 14 ms to a read of the
runs. The probe now deletes both before timing.

**Record 049's probe held its 99,375 input pairs the same way.** Its correction gives the rerun.

## Ideal on this host (estimates)

| Part | 64 MiB | 2 MiB | Source |
| --- | --- | --- | --- |
| zlib decompression, each block once | 14.83 ms | 14.9 ms | measured for 64 MiB; about the same bytes for 2 MiB (estimate) |
| Parsing the pairs in C | 1.22 ms | 1.22 ms | 348,218 × perf/000's 3.5 ns a row (estimate) |
| Merging in C | 3.48 ms | 9.27 ms | log₂ of the runs, 2 or 5.3 comparisons, at 5 ns each (estimate) |
| Emitting the values | 1.74 ms | 1.74 ms | 5 ns a pair (estimate) |
| **Sum** | **21.27 ms** | **27.13 ms** | an estimate |

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| 4 ranges, 64 MiB | 323.08 / 325.67 ms | 21.27 ms | 15.2× / 15.3× | 130.92 / 133.29 ms | **2.47× / 2.44×** |
| 4 ranges, 2 MiB | 515.98 / 518.79 ms | 27.13 ms | 19.0× / 19.1× | 206.89 / 203.75 ms | **2.49× / 2.55×** |

**With the index, the practical is 3.1× the ideal for 4 runs** (66.76 ÷ 21.27), and ours is 4.84–4.90×
it.

## Decision

**Give each run an index of its blocks before milestone 6, and finish the executor first.**
- **The index can sit in each run's file, after its end marker,** as each block's offset and last record.
  - `read_run` stops at the end marker and would not see it.
  - `range_of` would keep its arguments, so the executor need not change when it comes.
- **The question already put to the user covers the merge itself.** Record 049's stable block-wise merge
  would take most of the rest.
- **In the executor, a task must not keep large lists alive while it reads,** or must take them out of
  the collector's view with `gc.freeze()`.
