# W6-06 · Seek directly to relevant range-shuffle blocks

Follow ledger entry 185 before full acceptance. Last keys keep ties crossing block boundaries visible.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 9c573f4

`commit 9c573f4 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2453 MiB; swap used 42899 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 84.79/58.935, 114.155/62.406, 114.632/63.234, 80.512/44.438, 85.834/66.658.
DAG median 85.834 [80.512–114.632], practical median 62.406 [44.438–66.658].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 90.1× that floor and 1.38× the practical (+23.428 ms).

The control usually uses shared tails. On disk seek loads O(blocks) index entries then bisects in O(log blocks), paying two trailer reads to avoid zlib calls on excluded blocks.
