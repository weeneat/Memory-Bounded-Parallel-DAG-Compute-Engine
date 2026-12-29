# W5-01 · Check the reference DAG against forked Counters

Use independent byte parsing so a shared executor defect cannot validate itself.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 69eaea8

`commit 69eaea8; cpython 3.14.4; 4 CPUs; MemAvailable 2578 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 130.674/53.726, 135.995/52.44, 136.754/52.836, 142.255/36.822, 100.225/39.087.
DAG median 135.995 [100.225–142.255], practical median 52.44 [36.822–53.726].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 142.7× that floor and 2.59× the practical (+83.555 ms).

The inner loop uses FOR_ITER and CALL for each split, then Counter increments in C.
For N input bytes and K paths the oracle scans O(N), retains O(K) per worker
plus one block and sorts in O(K log K). pread feeds blocks and the pool pipes
carry partial counts. The DAG additionally spills, merges and logs attempts.

## Verified revision `5851cc9` · W5-01

`commit 5851cc9; cpython 3.14.4; 4 CPUs; MemAvailable 2536 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 136.576/54.059, 129.641/53.68, 129.964/55.402, 134.939/53.727, 135.948/53.731.
DAG median 134.939 [129.641–136.576], practical median 53.731 [53.68–55.402].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 141.6× that floor and 2.51× the practical (+81.208 ms).
