# W5-07 · Route pooled shuffle tails through shared memory

Reserve up to 4 MiB for each of the first 16 attempts so retries cannot exceed 64 MiB per job. Overflow still spills.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 8430780

`commit 8430780 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2477 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 108.766/60.432, 100.756/61.543, 107.285/59.041, 100.952/56.967, 102.695/58.833.
DAG median 102.695 [100.756–108.766], practical median 59.041 [56.967–61.543].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 107.8× that floor and 1.74× the practical (+43.654 ms).

The partition loop uses CALL to try one bounded shared run before zlib. Descriptor frames scale with blocks and read_block maps one at a time. Disk spills during extend remain unchanged.

## Verified revision `d5a01e5` · W5-07

`commit d5a01e5; cpython 3.14.4; 4 CPUs; MemAvailable 2512 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 111.365/62.136, 102.24/60.867, 104.324/70.506, 104.67/62.031, 106.476/60.733.
DAG median 104.67 [102.24–111.365], practical median 62.031 [60.733–70.506].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 109.8× that floor and 1.69× the practical (+42.639 ms).
