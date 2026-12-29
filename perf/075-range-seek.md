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

## Verified revision `5712f52` · W6-06

`commit 5712f52; cpython 3.14.4; 4 CPUs; MemAvailable 2546 MiB; swap used 42899 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 105.237/56.133, 123.243/63.037, 110.207/63.529, 113.145/46.198, 87.631/45.022.
DAG median 110.207 [87.631–123.243], practical median 56.133 [45.022–63.529].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 115.6× that floor and 1.96× the practical (+54.074 ms).

CPU 3, 200,000 sorted pairs, final 20,000 requested, seven warm reads.
Indexed median 2.628 ms [2.601–2.689], unindexed 30.996 [30.641–31.171]
on a hard link to the same bytes. Ratio 0.085× the previous practical.
Ideal lower estimate 20,000 × 15 decoded bytes / 17.3 GB/s = 17.34 µs
from 000, omitting inflation and objects. Gap 152×. One favorable late
range, excluding writes, gives no whole-job speedup estimate.

```sh
taskset -c 3 python3 - <<'PY'
import os, tempfile, timeit
from dagrun.shuffle import range_of, write_run
with tempfile.TemporaryDirectory(dir="work") as d:
 p=d+"/a.range"
 write_run(p,[(i//4,i) for i in range(200000)],lambda p:10,indexed=True)
 os.link(p,d+"/scan")
 for path in [p,d+"/scan"]:
    def read():
        return list(range_of([path],45000,None))
    assert read()==list(range(180000,200000))
    print([round(1000*t,3) for t in timeit.repeat(read,number=1,repeat=7)])
PY
```
