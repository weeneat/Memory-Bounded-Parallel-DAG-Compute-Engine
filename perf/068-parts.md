# W5-08 · Stream terminal CSV partitions and publish in order

Keep output rows off the control sockets and replace the destination only after all part copies succeed.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 4fc5f75

`commit 4fc5f75 with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2468 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 106.003/64.169, 109.364/61.15, 107.487/38.84, 77.995/41.457, 77.958/40.502.
DAG median 106.003 [77.958–109.364], practical median 41.457 [38.84–64.169].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 111.2× that floor and 2.56× the practical (+64.546 ms).

The regular collect probe controls for planner changes. Streaming uses csv.writer in C, O(parts) names and repeated sendfile calls until EOF, followed by rename. See the direct write comparison below.

## Verified revision `1009e96` · W5-08

`commit 1009e96; cpython 3.14.4; 4 CPUs; MemAvailable 2504 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 76.19/41.526, 78.811/41.416, 77.095/42.832, 84.184/44.757, 79.291/45.866.
DAG median 78.811 [76.19–84.184], practical median 42.832 [41.416–45.866].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 82.7× that floor and 1.84× the practical (+35.979 ms).

Direct CSV check, milliseconds in paired order, 76.37/45.87, 119.24/63.89,
103.84/66.84, 111.15/63.40, 111.35/63.20. Median 111.15 ms = 116.6×
the scan estimate and 1.75× the practical 63.40 ms. The latter assumes
simple paths requiring no quoting. Both write through page cache.

```sh
taskset -c 2-5 python3 - <<'PY'
import time, pathlib, tempfile
from bench.reference import errors, direct
p="work/access-16MiB-seed7.csv"
with tempfile.TemporaryDirectory(dir="work") as d:
 out=pathlib.Path(d)/"out"
 for _ in range(5):
    a=time.monotonic()
    errors(p).write(out)
    b=time.monotonic()
    data="".join(f"{k},{n}\n" for k,n in direct(p)).encode()
    (out.parent/"ref").write_bytes(data)
    print(round(1000*(b-a),2), round(1000*(time.monotonic()-b),2))
    assert data==out.read_bytes()
PY
```
