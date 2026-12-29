# W6-07 · Keep a healthy sibling after a failed speculative attempt

The new failure tests first reproduced a premature FileExistsError and an unlogged peer. Suppress another backup after failure and cancel all peers on terminal exit.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 4eb827f

`commit 4eb827f with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 3558 MiB; swap used 43983 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 159.224/78.886, 146.91/70.838, 125.22/78.207, 122.682/72.237, 124.284/64.97.
DAG median 125.22 [122.682–159.224], practical median 72.237 [64.97–78.886].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 131.4× that floor and 1.73× the practical (+52.983 ms).

Membership checks are expected constant time. The error path scans active sockets, kills and reaps peers and unlinks files. Clean timing overlaps fixture generation in the clean checkout.
