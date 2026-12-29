# W6-08 · Test crash limits and verify only winning files survive

Use observed winner IDs so legitimate speculation cannot break the test. Leave a partial file in the sleeping attempt to expose missed deletion.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 972e17b

`commit 972e17b; cpython 3.14.4; 4 CPUs; MemAvailable 3318 MiB; swap used 43961 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 265.602/151.827, 243.578/165.094, 233.457/123.144, 256.39/108.41, 189.93/130.34.
DAG median 243.578 [189.93–265.602], practical median 130.34 [108.41–165.094].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 255.6× that floor and 1.87× the practical (+113.238 ms).

The clean control overlaps the preliminary acceptance suite on the same CPUs. These values measure contention. The tests allocate O(attempts) sets and exercise nine waitpid/replacement cycles.

## Verified revision `e103c31` · W6-08

`commit e103c31; cpython 3.14.4; 4 CPUs; MemAvailable 3348 MiB; swap used 43954 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 260.917/149.315, 272.295/169.134, 233.098/151.66, 255.955/141.399, 258.347/151.098.
DAG median 258.347 [233.098–272.295], practical median 151.098 [141.399–169.134].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 271.1× that floor and 1.71× the practical (+107.249 ms).

`taskset -c 8,9 python3 -m unittest discover -s tests -p test_lineage.py -k death_limit -k negative_worker -k backup_beats`
three times on e103c31. 85, 80, 71 ms excluding interpreter startup.
The ideal estimate for nine serial replacements alone is 9 × 320 µs
(000, 16 MiB fork/exit/reap) = 2.88 ms. The 80 ms suite takes 27.8×
that partial floor. Best identical CPython suite 71 ms gives a 1.13×
repeatability gap, with no claim of an independent lower bound.
The preliminary full sort was running on CPUs 2–5 during this check.
