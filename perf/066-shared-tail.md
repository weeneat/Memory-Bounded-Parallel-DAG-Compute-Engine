# W5-06 · Store a sorted partition in bounded mapped blocks

Fall back as a unit when the tail exceeds its allowance to preserve run ordering.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 3aba74c

`commit 3aba74c with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2488 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 109.122/41.145, 76.619/40.569, 116.65/54.875, 91.487/40.074, 78.01/40.918.
DAG median 91.487 [76.619–116.65], practical median 40.918 [40.074–54.875].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 96.0× that floor and 2.24× the practical (+50.569 ms).

This common-path control precedes activation. The focused test below covers repeated marshal CALLs, pwrite and mmap. For bounded records the work is linear with one descriptor per block and at most 1,024 candidate pairs.
