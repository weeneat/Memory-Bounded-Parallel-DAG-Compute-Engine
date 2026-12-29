# W6-03 · Verify scaling and fault logs against sorted CSV

Pin the same worker pool to different CPU sets to isolate parallel capacity from partition count.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 9be80d4

`commit 9be80d4; cpython 3.14.4; 4 CPUs; MemAvailable 2512 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 121.515/64.355, 109.143/63.817, 115.464/59.311, 127.358/63.58, 107.155/64.756.
DAG median 115.464 [107.155–127.358], practical median 63.817 [59.311–64.756].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 121.2× that floor and 1.81× the practical (+51.647 ms).

The fixed control above uses four splits. Scaling uses twelve, O(attempts) set membership and JSON/SVG output outside the trial. sched_setaffinity precedes fork and the child cap is read back.
