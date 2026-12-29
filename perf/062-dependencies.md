# W5-02 · Track committed inputs and schedule only demanded partitions

Walk back from unfinished consumers to avoid rebuilding ancestors whose results are no longer needed.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on d73a03d

`commit d73a03d with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2488 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 131.723/38.056, 107.881/53.568, 131.683/37.745, 106.215/48.919, 143.456/54.659.
DAG median 131.683 [106.215–143.456], practical median 48.919 [37.745–54.659].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 138.2× that floor and 2.69× the practical (+82.764 ms).

The reverse walk costs O(tasks + edges) per pass. FOR_ITER and CONTAINS_OP check busy slots in memory. Parent tuples retain one reference per input attempt edge. No extra IPC.

## Verified revision `e9cebe3` · W5-02

`commit e9cebe3; cpython 3.14.4; 4 CPUs; MemAvailable 2505 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 140.416/40.874, 105.188/39.84, 107.748/38.634, 140.637/55.635, 140.247/46.449.
DAG median 140.247 [105.188–140.637], practical median 40.874 [38.634–55.635].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 147.2× that floor and 3.43× the practical (+99.373 ms).
