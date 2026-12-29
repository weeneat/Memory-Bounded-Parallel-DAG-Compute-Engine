# W6-09 · Audit each worker limit and count every replay

A set hides a third replay of a twice-lost task. Check the full list and require actual kill events for the targeted pids.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 314354c

`commit 314354c; cpython 3.14.4; 4 CPUs; MemAvailable 3480 MiB; swap used 43946 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 224.593/149.674, 240.447/122.041, 208.962/113.481, 211.72/135.127, 202.285/126.339.
DAG median 211.72 [202.285–240.447], practical median 126.339 [113.481–149.674].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 222.2× that floor and 1.68× the practical (+85.381 ms).

Sorting repeated and lost pairs adds O(A log A) coordinator work outside timed trials. The benchmark now times the practical count separately. Control timings overlap the preliminary aggregate on CPUs 2–5.

## Verified revision `e97fc5c` · W6-09

`commit e97fc5c; cpython 3.14.4; 4 CPUs; MemAvailable 3418 MiB; swap used 43944 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 259.953/144.644, 278.006/130.031, 256.602/143.529, 265.782/119.057, 248.121/148.601.
DAG median 259.953 [248.121–278.006], practical median 143.529 [119.057–148.601].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 272.8× that floor and 1.81× the practical (+116.424 ms).

`taskset -c 8-11 python3 -m bench.scaling work/check-scale 16` on e97fc5c,
3399–3416 MiB available, swap 43944 MiB, preliminary run on other CPUs.
Single smoke trial in ms, 653.25 / 367.53 / 206.17, fault 241.52 (+17.14%).
Tasks 1, 2, 4 repeated. The clean four-CPU result was 216× the estimated
scan time and 2.06× the separately timed 100.20 ms direct count.
All four CSV hashes agreed. This is a functional cross-check under load.
