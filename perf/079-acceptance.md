# 079 · Acceptance on 2 GiB · W6-12

On 2026-12-29, `taskset -c 2-5 ./bench.sh` at `6a87b9f` passed all four workloads.
Four forked workers capped at 128 MiB, i7-10750H, Linux 7.0, ext4, GNU sort 9.7.
commit 6a87b9f; cpython 3.14.4; 4 CPUs; MemAvailable 3263 MiB; swap used 43827 MiB. Inputs reused under work/, ordinary caching.
See `work/accept-2048-p2pl29lp/summary.json` and sibling logs for commands and attempts.
Each job ran once. The IPC lines report seven paired transfers at 100 MiB and three
at 500 MiB, medians with min/max. The other times are observations without error bars.

## Captured output

```text
commit 6a87b9f; cpython 3.14.4; 4 CPUs; MemAvailable 3273 MiB; swap used 43827 MiB
input work/access-2048MiB-seed7.csv: 2,147,839,961 bytes
gnusort         30.38 s; peak RSS 257.8 MiB
external_sort   34.43 s; 352 runs, 459,531,546 bytes spilled; peak RSS per worker 61.6, 61.7, 61.9, 62.1 MiB; same bytes as gnusort: True
commit 6a87b9f; cpython 3.14.4; 4 CPUs; MemAvailable 3808 MiB; swap used 44301 MiB
input work/access-2048MiB-seed7.csv: 2,147,839,961 bytes
awk | gnusort | uniq -c   26.56 s; peak RSS 257.8 MiB
combiner on     7.58 s; 16 runs, 7,654 bytes spilled; peak RSS per worker 15.7, 15.8, 15.9, 16.2 MiB; same: True
combiner off   37.34 s; 576 runs, 11,559,940 bytes spilled; peak RSS per worker 64.7, 64.7, 65.8, 67.0 MiB; same: True
commit 6a87b9f; cpython 3.14.4; 2 CPUs; MemAvailable 3759 MiB; swap used 44293 MiB
descriptor 100.0 MiB, 2,222,518 rows: wall 0.261 s [0.235-0.270], 383.5 MiB/s; CPU 0.141 s producer + 0.120 s consumer [0.235-0.270 s in all]
queue      100.0 MiB, 2,222,518 rows: wall 0.263 s [0.228-0.273], 379.8 MiB/s; CPU 0.244 s producer + 0.173 s consumer [0.347-0.425 s in all]
descriptor 500.0 MiB, 11,112,590 rows: wall 0.797 s [0.782-0.810], 627.6 MiB/s; CPU 0.688 s producer + 0.559 s consumer [1.228-1.270 s in all]
queue      500.0 MiB, 11,112,590 rows: wall 1.221 s [1.191-1.273], 409.5 MiB/s; CPU 1.222 s producer + 0.689 s consumer [1.883-1.963 s in all]
commit 6a87b9f; cpython 3.14.4; 1 CPUs; MemAvailable 3709 MiB; swap used 44293 MiB one [2]
38.539949722005986 93afb3bba67fb2fda3085735f49f9b08a066c9bd663bca859a468a1f0cea5abb
commit 6a87b9f; cpython 3.14.4; 2 CPUs; MemAvailable 3809 MiB; swap used 44293 MiB two [2, 3]
19.907457838999107 93afb3bba67fb2fda3085735f49f9b08a066c9bd663bca859a468a1f0cea5abb
commit 6a87b9f; cpython 3.14.4; 4 CPUs; MemAvailable 3811 MiB; swap used 44293 MiB four [2, 3, 4, 5]
11.816635263967328 93afb3bba67fb2fda3085735f49f9b08a066c9bd663bca859a468a1f0cea5abb
commit 6a87b9f; cpython 3.14.4; 4 CPUs; MemAvailable 3816 MiB; swap used 44293 MiB fault [2, 3, 4, 5]
14.89239119994454 93afb3bba67fb2fda3085735f49f9b08a066c9bd663bca859a468a1f0cea5abb
replayed [(0, 1), (0, 3), (0, 4)] overhead 0.2602903336922118
direct seconds 6.901722798938863
```

## Interpreting the checks

The CSV contains 300 distinct paths and 12,737,034 server errors, sorted by
descending count then path. The fault run and all CPU counts agree byte for byte
with each other and logically with an independent forked Counter. The DAG uses
12 source tasks, 4 reducers and 4 ranges. Seconds include startup, stage execution
and cleanup. Hashing, SVG and CSV formatting follow the clock. Workers report
cumulative RSS on success, so a killed worker can have an unobserved peak.

- Scaling 38.540/11.817 = 3.26×. Recovery 14.892/11.817 − 1 = 26.03%.
- Ideal four-core scan estimate from [000](000-host-ceilings.md) = 2,147,839,961 /
  17.7 GB/s = .12135 s, omitting compute, output and cache misses. The DAG takes
  97.4× this floor and 1.71× the timed direct CPython count (6.902 s).
- For byte sort, [027](027-milestone-3-sort.md) estimates 8.75–9.41 s including
  merge work. 34.43/9.41 = 3.66× and 34.43/24.39 = 1.41× its historical
  CPython pool practical. For aggregation [032](032-milestone-3-aggregate.md)
  estimates .99 s from disk and measures a 2.88 s Counter. Combined time is
  7.66× and 2.63× those figures. Disabling combining cost 4.93×.
  Prior host loads differ. These ratios cannot isolate implementation changes.
- Descriptor/queue wall ratios are 0.99× and 0.65×.
  Against the ideal write-only estimates in [073](073-payload.md) the gaps
  are 12.9× and 7.9×. Row and byte counts are checked. No IPC content hash.

## Clean checkout cross-check

On the earlier `4eb827f`, the same command from a fresh local clone generated
both inputs. Initial available/swap 2594/42899 MiB. Raw files under
`work/clean-4eb827f/work/accept-2048-6dxa0nf7/`. Concurrent checks shared the
machine during sort and aggregation. Sort 38.04 s matched GNU's 27.68 s output.
Combined/uncombined 8.63/39.46 s matched the pipeline. DAG 39.294 / 19.668 /
11.790 s, two kills 13.845 s (+17.43%). Only maps 1, 2 and 4 repeated.
The CSV hash matched the final revision. Treat this as correctness evidence.
