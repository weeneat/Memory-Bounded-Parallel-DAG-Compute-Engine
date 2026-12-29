# W6-01 · Report attempt output and worker memory counters

Send a compact report with each successful frame so the coordinator can distinguish missing metrics from zeros.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on f0b1a61

`commit f0b1a61 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2473 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 100.877/40.848, 80.569/42.913, 81.761/45.972, 80.448/43.823, 82.912/43.246.
DAG median 81.761 [80.448–100.877], practical median 43.246 [40.848–45.972].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 85.8× that floor and 1.89× the practical (+38.515 ms).

One dictionary per attempt, batch length increments for shuffled rows and a FOR_ITER loop for CSV. Two resource calls report the worker high water mark and current address limit. Aggregation is linear in run count.

## Verified revision `f751523` · W6-01

`commit f751523; cpython 3.14.4; 4 CPUs; MemAvailable 2478 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 80.095/43.421, 79.687/43.815, 79.738/43.664, 81.675/44.336, 83.725/46.743.
DAG median 80.095 [79.687–83.725], practical median 43.815 [43.421–46.743].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 84.0× that floor and 1.83× the practical (+36.280 ms).
