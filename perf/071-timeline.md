# W6-02 · Render every attempt on a shared SVG clock

Keep one lane per attempt so overlapping copies stay visible and print outcomes alongside colors.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on df7baff

`commit df7baff; cpython 3.14.4; 4 CPUs; MemAvailable 2500 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 85.188/44.781, 81.822/42.306, 81.617/45.51, 82.62/43.535, 80.626/43.234.
DAG median 81.822 [80.626–85.188], practical median 43.535 [42.306–45.51].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 85.9× that floor and 1.88× the practical (+38.287 ms).

The common path excludes rendering. In the standalone probe below sorting A attempts costs O(A log A), FORMAT_SIMPLE and BUILD_STRING produce O(output bytes) memory, and no files are opened.

## Verified revision `270135e` · W6-02

`commit 270135e; cpython 3.14.4; 4 CPUs; MemAvailable 2527 MiB; swap used 42843 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 81.279/44.459, 98.668/59.6, 113.646/59.857, 106.867/60.429, 111.42/58.97.
DAG median 106.867 [81.279–113.646], practical median 59.6 [44.459–60.429].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 112.1× that floor and 1.79× the practical (+47.267 ms).

Render 24 rows on CPU 3, five batches of 1,000, µs per SVG
107.93, 96.83, 96.38, 96.61, 96.12. Median 96.61 µs.
Ideal output copy estimate 12,292 / 7.98 GB/s = 1.54 µs (000), 62.7× gap.
Practical estimate uses the best observed equivalent CPython batch
96.12 ms / 1,000 = 96.12 µs, 1.005×. This is a repeatability comparison
with the same generator, not an independent minimum.

```sh
taskset -c 3 python3 - <<'PY'
from dagrun.telemetry import timeline
from timeit import repeat
rows=[(0,i,i,42,i,i+1,{"records":17},"committed") for i in range(24)]
print(len(timeline(rows).encode()))
print([round(s*1000,2) for s in repeat(lambda:timeline(rows),number=1000,repeat=5)])
PY
```
