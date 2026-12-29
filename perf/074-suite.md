# W6-05 · Run all acceptance workloads with one command

Start each benchmark in a fresh interpreter so the transfer feeder and previous allocations cannot inflate later worker address spaces.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 04b1b83

`commit 04b1b83; cpython 3.14.4; 4 CPUs; MemAvailable 2505 MiB; swap used 42893 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 84.293/45.929, 82.942/47.104, 85.387/62.64, 110.697/44.989, 84.296/45.228.
DAG median 84.296 [82.942–110.697], practical median 45.929 [44.989–62.64].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 88.5× that floor and 1.84× the practical (+38.367 ms).

The suite uses subprocess waits around the measured paths and holds only summary lines. Its smoke pass is below. Full acceptance uses a separate clean checkout.

## Verified revision `4ee01bb` · W6-05

`commit 4ee01bb; cpython 3.14.4; 4 CPUs; MemAvailable 2593 MiB; swap used 42900 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 83.133/54.836, 114.508/61.292, 109.328/63.619, 84.526/45.734, 87.141/47.374.
DAG median 87.141 [83.133–114.508], practical median 54.836 [45.734–63.619].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 91.4× that floor and 1.59× the practical (+32.305 ms).

Smoke verification immediately before committing, `taskset -c 2-5 ./bench.sh --small`
on 04b1b83 plus the driver, work/accept-16-d4um5wtj. Available 2543 MiB,
swap 42893 MiB. One iteration, no spread for jobs. Sort 180 ms vs GNU 100,
aggregate on/off 50/200 vs pipeline 130 ms. IPC descriptors/queue 224/217
and 771/1165 ms. Scaling 318/159/86 ms, recovery 111 ms (+29%).
Four CPUs took 90× the estimated scan floor and 1.87× the direct median
from the working tree. All comparisons passed. An unknown option exited 2.
