# W5-09 · Interrupt two active workers during the reference job

Choose the second worker from current output owners to exercise loss of a committed map as well as running tasks.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on a397dac

`commit a397dac; cpython 3.14.4; 4 CPUs; MemAvailable 2472 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 118.588/62.26, 90.834/40.923, 77.053/45.406, 76.884/41.529, 77.662/43.176.
DAG median 77.662 [76.884–118.588], practical median 43.176 [40.923–62.26].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 81.5× that floor and 1.80× the practical (+34.486 ms).

The injector uses a bounded selector wait and kill. Set construction scans committed maps, with O(workers) choices. The fixed clean control above excludes injection. See the paired recovery measurement below.
