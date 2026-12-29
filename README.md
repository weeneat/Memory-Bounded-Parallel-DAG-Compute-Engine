# dagrun: a memory-bounded parallel DAG compute engine

`dagrun` is a single-host data engine in the style of a small Spark, built in pure Python 3.10+ with
only the standard library, for Linux. When finished, a lazy pipeline such as
`Dataset.read_csv(...).filter(...).group_by_key().reduce(SUM).sort_by(...).write(...)` compiles into a
DAG of stages. Forked worker processes run its partitions in parallel under kernel-enforced memory
caps, exchange shuffle data through `/dev/shm` instead of pickled pipes, spill sorted runs to disk when
their buffers fill and recompute lost partitions from lineage after a crash.

It is a learning project, built in small commits that are each tested, benchmarked against this
machine's limits and explained.

## Status

Five milestones are verified. Run `python3 -m bench.reference` for the three-stage example. [PROGRESS.md](PROGRESS.md) logs every commit
with its verification, its perf record and the résumé wording it supports.

## Documents

| Path | Contents |
| --- | --- |
| [DESIGN.md](DESIGN.md) | What the finished engine does, the milestones and their checks, design decisions, benchmark targets, schedule |
| [PROGRESS.md](PROGRESS.md) | Résumé bullets, milestone status, commit log, benchmark results |
| [AGENTS.md](AGENTS.md) | Working agreement: commit size, verification, perf records, the `explain` and `perf` requests |
| `perf/` | One performance record per engine commit: measured, ideal and practical times |
| `explanations/` | Line-by-line walkthroughs and on-demand perf analyses, numbered in order |

## Layout

```
dagrun/   the engine package
tests/    unittest suites
bench/    benchmark scripts
work/     generated datasets, spill runs and benchmark output (ignored by git)
```

## Running the tests

```sh
python3 -m unittest discover -s tests -v
```

The engine needs Linux, since it relies on `/dev/shm`, `os.pidfd_open` and `os.sched_setaffinity`.

## Benchmarks

```sh
taskset -c 2 python3 -m bench.splits   # line reading on one core
python3 -m bench.ipc                   # messages between CPU 2 and CPU 4; it pins itself
taskset -c 2 python3 -m bench.workers  # a forked worker's life against bare forks
python3 -m bench.scheduler             # Pool.map with 1, 2 and 4 workers; it pins itself
gcc -O2 -o work/fork_limits bench/fork_limits.c && taskset -c 2 work/fork_limits 8   # fork in C, for the ideal
gcc -O2 -o work/unix_limits bench/unix_limits.c && work/unix_limits   # the same in C, for the ideal
taskset -c 1-5 python3 -m bench.wordcount   # the word count with 1, 2 and 4 workers
gcc -O2 -o work/wordcount bench/wordcount.c && taskset -c 3 work/wordcount work/text-256MiB-seed7.txt   # in C
taskset -c 3 python3 -m bench.shm   # BlockWriter and read_block on 100 MiB of log rows
taskset -c 2,3 python3 -m bench.transfer   # 100 and 500 MiB from a forked producer: descriptors and a Queue
gcc -O2 -o work/shm_write bench/shm_write.c && taskset -c 3 work/shm_write work/access-256MiB-seed7.csv 104857600
gcc -O2 -o work/shm_read bench/shm_read.c && taskset -c 3 work/shm_read work/access-256MiB-seed7.csv 104857600
```

A benchmark writes its dataset under `work/` and prints the machine state with its timings. Each file in
`perf/` explains one result against this host's measured limits, which are listed in
[perf/000-host-ceilings.md](perf/000-host-ceilings.md).
