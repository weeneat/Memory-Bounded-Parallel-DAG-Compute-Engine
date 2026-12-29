# W5-06 · Store a sorted partition in bounded mapped blocks

Fall back as a unit when the tail exceeds its allowance to preserve run ordering.

From the root, `taskset -c 2-5 python3 -m bench.reference` on the i7-10750H,
Linux, ext4, normal cache after the oracle pass. Seed 7, 350,000 rows,
four forked workers, four tasks per stage, 16 MiB buffer each, no cap.
Compare all 300 sorted counts (99,893 errors) with four CPython Counters
using bytes.rsplit and adding partials in the parent. That specialized practical
avoids Row construction and general shuffles. Both include pool lifetime.
These five pairs measure the common end-to-end path, not an isolated speedup.

## Before committing, based on 3aba74c

`commit 3aba74c with uncommitted dagrun/ changes; cpython 3.14.4; 4 CPUs; MemAvailable 2488 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 109.122/41.145, 76.619/40.569, 116.65/54.875, 91.487/40.074, 78.01/40.918.
DAG median 91.487 [76.619–116.65], practical median 40.918 [40.074–54.875].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 96.0× that floor and 2.24× the practical (+50.569 ms).

This common-path control precedes activation. The focused test below covers repeated marshal CALLs, pwrite and mmap. For bounded records the work is linear with one descriptor per block and at most 1,024 candidate pairs.

## Verified revision `7519c6d` · W5-06

`commit 7519c6d; cpython 3.14.4; 4 CPUs; MemAvailable 2497 MiB; swap used 42842 MiB` (engine tree). Milliseconds, DAG then direct Counter
in run order, 122.249/53.457, 121.164/54.403, 108.385/61.501, 105.315/63.387, 105.215/60.643.
DAG median 108.385 [105.215–122.249], practical median 60.643 [53.457–63.387].
Ideal estimate 16,863,029 B / 17.7 GB/s = 0.953 ms for one scan at
[000](000-host-ceilings.md)'s four-core rate, ignoring parsing, forks and output.
The DAG took 113.7× that floor and 1.79× the practical (+47.742 ms).

## Direct round trip on CPU 3

```sh
taskset -c 3 python3 -m timeit -r 5 -n 100 -v -s 'from dagrun.shuffle import shared_run,read_run; from dagrun.segments import owned; pairs=[(i,b"x"*100) for i in range(2000)]' 'with owned() as p: assert list(read_run(shared_run(p+"tail",pairs,524288)[0]))==pairs'
```

622–636 µs, median 633. A specialized CPython writer with exactly four
500-pair slices (marshal.dumps(slice,2), BlockWriter.put with exact length,
tuple(writer.close()), same read and assertion) took 437–449 µs, median 440.
633/440 = 1.44× practical from retrying larger slices. Payload-only ideal
estimate from 000 is 200,000/5.2 GB/s + 200,000/9.6 GB/s = 59.3 µs for
write and read, omitting serialization and deletion. Measured/ideal = 10.7×.
