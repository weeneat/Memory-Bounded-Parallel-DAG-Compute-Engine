# W5-03 · Replay missing shuffle partitions on worker death

Invalidate outputs immediately but let live readers finish before unlinking, since their lazy opens could still fail.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on a7dc734

`commit a7dc734 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2477 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 112.662/40.379, 106.362/40.467, 110.871/39.929, 107.76/40.712, 112.191/38.656.
DAG median 110.871 [106.362–112.662], practical median 40.379 [38.656–40.712].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 116.3× that floor and 2.75× the practical (+70.492 ms).

Normal passes build a pinned set over live edges (FOR_ITER, SET_ADD). Death snapshots O(tasks) slots, scans the directory per removed attempt and unlinks files. The SIGKILL test exercises that extra path separately.

## Verified revision `4545d9d` · W5-03

`commit 4545d9d; cpython 3.14.4; 4 CPUs; MemAvailable 2499 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 109.629/42.498, 110.128/40.884, 112.389/40.6, 165.185/58.332, 143.576/39.818.
DAG median 112.389 [109.629–165.185], practical median 40.884 [39.818–58.332].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 117.9× that floor and 2.75× the practical (+71.505 ms).
