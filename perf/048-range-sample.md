# Perf record 048: sampling a range shuffle's keys

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `ShuffleBuffer` with `stride` at `e2814eb` "Sample a range shuffle's keys as runs spill", loaded from `work/code-e2814eb` |
| Command | From the repository root: `CODE=work/code-e2814eb taskset -c 3 python3 -u work/sample_probe_e2814eb.py` (`work/sample-probe-e2814eb.txt`) |
| Ideal | Slicing every 256th key out of each sorted run in C: about 10 ns a sampled key (an estimate) |
| Practical baseline | The same slice, `pairs[::256]`. It is what the code does, so the comparison is the buffer with and without a stride |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs written to ext4 under `work/` |
| State | 2026-12-15 03:15:26: load 0.38, package 66 °C, MemAvailable 2,673 MiB, and `top` showed nothing busy. At 03:15:33: load 0.59, package 87 °C |
| Workload | **A range shuffle's map side:** all 348,218 rows of `work/access-16MiB-slice.csv` as `(int(ms), path)` pairs, in one partition. The `ms` values run from 1 to 1,999, all 1,999 present. **Budgets:** 64 MiB (2 runs, since the pairs charge about 62 MB against a 53.7 MB limit) and 2 MiB (38 runs). **Stride:** none, or 256. Each run goes to a fresh directory, removed afterwards. `gc.collect()` before each run; 7 runs, interleaved |

## Results

| Case | No stride | Stride 256 | Difference |
| --- | --- | --- | --- |
| 64 MiB budget, 2 runs | 229.81 ms [227.73–244.34] | 230.18 ms [227.94–253.81] | 0.37 ms |
| 2 MiB budget, 38 runs | 193.13 ms [191.75–195.95] | 193.79 ms [191.26–196.56] | 0.66 ms |

**The sample's cost is below this probe's resolution.** Both differences are smaller than each case's
own spread between runs.

**The ideal for 1,361 sampled keys is about 14 µs** (1,361 × 10 ns, estimate). No measurement here can
separate that from noise, so no gap is reported.

**The 38-run case is the faster one.** It sorts 38 lists of about 9,200 pairs rather than 2 of about
174,000. That takes fewer comparisons in all, and each list fits in the CPU's caches.

## How evenly the sampled bounds split the pairs

**From each sample, the probe took three bounds at its quarters,** as the driver will, and counted the
pairs in each of the four ranges. Range p holds keys from bound p − 1 up to, but not including, bound p.

| Budget | Runs | Sample | Bounds | Pairs per range | Largest ÷ an even share |
| --- | --- | --- | --- | --- | --- |
| 64 MiB | 2 | 1,361 keys | 500, 1000, 1498 | 86,863; 86,938; 86,920; 87,497 | 1.005 |
| 2 MiB | 38 | 1,361 keys | 482, 977, 1483 | 83,651; 86,063; 88,386; 90,118 | 1.035 |

**Each sampled key stands for 256 pairs,** so bounds at the sample's quarters split the pairs evenly:
within 0.5% with 2 runs.

**With 38 runs the split is 3.5% uneven.**
- Each run's first sampled key is its smallest, and stands for fewer pairs than 256 above it.
- So the sample leans to small keys, and the bounds come out low.
- A range shuffle's slowest task does 3.5% more than a quarter: an acceptable price for a sample that
  costs nothing per pair.

## Decision

**Keep it.** Next, the reduce side reads the runs:
- merging a partition's runs and grouping each key's values;
- joining two sides;
- reading one key range for a sort.
