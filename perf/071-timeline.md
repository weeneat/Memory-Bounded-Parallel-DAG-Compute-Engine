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
