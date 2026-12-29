# W6-04 · Verify exact transfer sizes and portable sort digests

Trim the last IPC row to count payload bytes exactly. Stream SHA-256 on Python 3.10 and allow one acceptance iteration.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 95d1969

`commit 95d1969; cpython 3.14.4; 4 CPUs; MemAvailable 2498 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 89.481/45.319, 82.181/45.273, 83.524/43.155, 83.286/45.817, 82.344/44.804.
DAG median 83.286 [82.181–89.481], practical median 45.273 [43.155–45.817].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 87.4× that floor and 1.84× the practical (+38.013 ms).

The control above excludes harness setup. payload uses O(bytes) split objects and repeated list pop operations before the clock. Digest uses bounded 1 MiB reads. Full IPC timing follows in acceptance.
