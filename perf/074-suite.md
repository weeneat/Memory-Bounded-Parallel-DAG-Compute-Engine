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
