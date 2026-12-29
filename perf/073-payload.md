# W6-04 · Verify exact transfer sizes and portable sort digests

Trim the last IPC row to count payload bytes exactly. Stream SHA-256 on Python 3.10 and allow one acceptance iteration.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 95d1969

`commit 95d1969; cpython 3.14.4; 4 CPUs; MemAvailable 2498 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 89.481/45.319, 82.181/45.273, 83.524/43.155, 83.286/45.817, 82.344/44.804.
DAG median 83.286 [82.181–89.481], practical median 45.273 [43.155–45.817].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 87.4× that floor and 1.84× the practical (+38.013 ms).

The control above excludes harness setup. payload uses O(bytes) split objects and repeated list pop operations before the clock. Digest uses bounded 1 MiB reads. Full IPC timing follows in acceptance.

## Verified revision `b7acfa2` · W6-04

`commit b7acfa2; cpython 3.14.4; 4 CPUs; MemAvailable 2518 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 84.882/43.944, 82.458/44.489, 81.007/44.319, 83.787/47.853, 86.698/44.338.
DAG median 83.787 [81.007–86.698], practical median 44.338 [43.944–47.853].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 87.9× that floor and 1.89× the practical (+39.449 ms).

`taskset -c 2,3 python3 -m bench.transfer`, b7acfa2, available/swap
2644/42876 MiB. 2,222,518 rows per 100 MiB. Wall s median [min,max],
then producer + consumer CPU s. Seven pairs at 100 MiB and three at 500.

| MiB | Descriptor | Queue |
|---|---|---|
|100|.226 [.223,.231], .130+.095|.212 [.207,.217], .212+.114|
|500|.747 [.744,.780], .648+.527|1.122 [1.076,1.150], 1.122+.576|

The practical queue ratio is .226/.212=1.07× and .747/1.122=.67×.
A write-only ideal at 000's tmpfs ceiling is 104857600/5.2e9=20.16 ms
or 100.82 ms for five passes, omitting serialization and reads.
Descriptor gaps are 11.2× and 7.4×. Earlier 019 used whole rows only.
