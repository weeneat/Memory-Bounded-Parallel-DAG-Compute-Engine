# W5-08 · Stream terminal CSV partitions and publish in order

Keep output rows off the control sockets and replace the destination only after all part copies succeed.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 4fc5f75

`commit 4fc5f75 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2468 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 106.003/64.169, 109.364/61.15, 107.487/38.84, 77.995/41.457, 77.958/40.502.
DAG median 106.003 [77.958–109.364], practical median 41.457 [38.84–64.169].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 111.2× that floor and 2.56× the practical (+64.546 ms).

The regular collect probe controls for planner changes. Streaming uses csv.writer in C, O(parts) names and repeated sendfile calls until EOF, followed by rename. See the direct write comparison below.
