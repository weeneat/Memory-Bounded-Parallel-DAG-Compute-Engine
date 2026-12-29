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

## Verified revision `0e67199` · W5-09

`commit 0e67199; cpython 3.14.4; 4 CPUs; MemAvailable 2490 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 80.014/42.082, 79.512/44.373, 82.231/62.852, 126.388/63.658, 108.35/62.73.
DAG median 82.231 [79.512–126.388], practical median 62.73 [42.082–63.658].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 86.3× that floor and 1.31× the practical (+19.501 ms).

### Milestone 5 · 0e67199

64 MiB seed 7 (1.4M rows), same CPUs, MemAvailable 2498 MiB, swap 42842 MiB.
Four 128 MiB workers, twelve source splits, four reducers, four sort tasks.
Clean/fault ms 396.29/406.74, 394.11/400.52, 399.57/400.40. Paired overhead
+2.64%, +1.63%, +0.21%. Median fault time 400.52 ms, 105× the 67,451,445 /
17.7 GB/s scan estimate, 1.011× the clean CPython execution median 396.29 ms
(a practical recovery baseline omitting fault handling). Noisy short sample.
Only lost maps repeated, respectively 1/3/6, 1/2/4 and 1 twice plus 6.
All matched direct counts and clean CSV SHA-256
`87521150a09520cfd75e7ebdae3241571b4363fde6f72f829328f42d377bf0ef`.

```sh
taskset -c 2-5 python3 - <<'PY'
from bench.recovery import trial
from bench.reference import direct,machine_state
from hashlib import sha256
p="work/access-64MiB-seed7.csv"
print(machine_state())
for i in range(3):
 a,s,_,_=trial(p)
 b,t,log,k=trial(p,7)
 print(s,t,t/s,sha256("".join(f"{key},{v}\n" for key,v in b).encode()).hexdigest(),k)
 print([r[:4]+(r[-1],) for r in log if sum(other[:2]==r[:2] for other in log)>1])
 assert len(set(k))==2 and a==b
assert a==direct(p)
PY
```
