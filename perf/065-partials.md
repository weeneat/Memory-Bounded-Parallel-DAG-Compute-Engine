# W5-05 · Fold associative sums before the hash shuffle

Give SUM its own identity so strict left folds and joins sharing a raw producer keep every row.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on af659c5

`commit af659c5 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2476 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 109.603/61.239, 99.883/58.605, 98.335/40.089, 74.894/44.823, 112.835/60.652.
DAG median 99.883 [74.894–112.835], practical median 58.605 [40.089–61.239].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 104.8× that floor and 1.70× the practical (+41.278 ms).

Expected linear dictionary probes (CONTAINS_OP, BINARY_SUBSCR or BINARY_OP) charge shallow object sizes against a quarter budget. Fewer pairs reach zlib and write. The focused test reduces 9,000 pairs to 13.

## Verified revision `20de6b8` · W5-05

`commit 20de6b8; cpython 3.14.4; 4 CPUs; MemAvailable 2507 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 76.277/55.604, 99.759/58.394, 105.255/60.418, 73.42/41.129, 75.938/40.348.
DAG median 76.277 [73.42–105.255], practical median 55.604 [40.348–60.418].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 80.0× that floor and 1.37× the practical (+20.673 ms).
