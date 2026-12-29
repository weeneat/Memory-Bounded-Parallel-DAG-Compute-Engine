# W5-04 · Race slow attempts against an idle worker

Wake epoll at twice the stage median so silence cannot postpone the backup. Controlled retirement preserves earlier commits.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on c482cae

`commit c482cae with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2470 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 139.258/55.749, 151.478/49.562, 152.674/55.022, 137.976/57.632, 141.138/55.999.
DAG median 141.138 [137.976–152.674], practical median 55.749 [49.562–57.632].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 148.1× that floor and 2.53× the practical (+85.389 ms).

Each scan counts active copies in O(workers²) and sorts elapsed samples for median. CALL enters epoll_wait with a deadline. Cancellation adds kill, waitpid, fork and unlink. The sleep test forces that path.

## Verified revision `3ba65a8` · W5-04

`commit 3ba65a8; cpython 3.14.4; 4 CPUs; MemAvailable 2516 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 132.14/39.76, 113.572/61.98, 145.482/58.994, 147.096/58.894, 146.013/58.228.
DAG median 145.482 [113.572–147.096], practical median 58.894 [39.76–61.98].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 152.7× that floor and 2.47× the practical (+86.588 ms).
