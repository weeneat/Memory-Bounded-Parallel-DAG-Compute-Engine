# dagrun

Count server errors by path on one Linux host. Four forked workers filter a file, combine
integer counts, exchange sorted partitions and order the result by descending count.
A failed worker costs the partitions it owned that still have readers waiting for them.

## Try a complete job

Use Linux and Python 3.10+ with the standard library. Run from this checkout on a writable
filesystem with `/dev/shm` mounted. The demo writes a tiny CSV and a timeline under `work/`.

```sh
mkdir -p work
printf 'GET,/a,503\nGET,/b,500\nGET,/a,500\nGET,/b,200\n' > work/demo.csv
python3 - <<'PY'
from pathlib import Path
from dagrun.dag import Dataset, SUM
from dagrun.telemetry import timeline

job = (Dataset.read_csv("work/demo.csv", ("method", "path", "status"))
       .filter(lambda row: row.status.startswith("5"))
       .map(lambda row: (row.path, 1))
       .group_by_key().reduce(SUM)
       .sort_by(lambda pair: (-pair[1], pair[0])))
print(job.explain())
attempts = []
job.write("work/errors.csv", workers=2, budget=16 << 20, cap=128 << 20, log=attempts)
Path("work/demo.svg").write_text(timeline(attempts))
print(Path("work/errors.csv").read_text(), end="")
PY
```

Expect three stages followed by `/a,2` and `/b,1`. Open `work/demo.svg` to see each attempt.
Use `job.collect(workers=0)` for local execution on small inputs. Input is simple UTF-8,
one row per line, no header, embedded commas or quoting. Output uses CSV quoting.

## What the engine guarantees

- Plans are lazy. Fork after defining the plan so workers inherit lambdas. Use a single-threaded
  coordinator and trusted, deterministic functions. A retry can repeat external side effects.
- A length-prefixed Unix socket carries task metadata and results. Each worker sets its supplied
  `RLIMIT_AS` before serving. This caps virtual address space including inherited mappings.
  Object charges approximate memory. Nested objects, hot groups and merge fan-in can still
  exhaust the cap. An allocation failure raises a task error. Only the kernel enforces the limit.
- Shuffle buffers spill at an estimated 80% threshold in batches. Explicit SUM permits regrouping.
  Use operator.add for strict order. Up to 16 attempts can each place 4 MiB of tail blocks in
  tmpfs. Additional runs go to compressed disk files. This 64 MiB allowance is per pooled job.
  Concurrent jobs share the mount's capacity. Readers map at most 64 KiB per shared block.
- EOF or reset triggers replacement. The coordinator invalidates the dead worker's shuffle
  outputs and pins files still needed by active readers. It rebuilds missing inputs on demand.
  The ninth unexpected death aborts the job. A spare worker may race a task past twice the
  stage median. Only the first success wins. Controlled cancellation keeps earlier commits.
- `collect` materializes results. `write` streams winning parts in order and atomically replaces
  the destination inode. Existing permissions are not preserved. There is no fsync guarantee.
  Keep input files unchanged throughout execution. Coordinator death loses the in-memory plan.

## Acceptance

```sh
./bench.sh --small    # 16 MiB job and full 100/500 MiB IPC comparison
./bench.sh            # 2 GiB sort, both aggregates, IPC, scaling, two SIGKILLs
```

Allow four logical CPUs, GNU sort (`gnusort` or GNU `sort`), awk, uniq, Git, several GiB of
free disk and enough tmpfs for the transfer comparison. Run one suite at a time per checkout.
The driver prints a new `work/accept-…` directory. A successful run produces `summary.json`,
raw timings and one CSV, JSON attempt log and SVG for each scaling and recovery trial.

## Verified results

All six milestones passed. On the seeded 2 GiB log with four 128 MiB workers,
the byte sort matched GNU sort in 34.43 s versus 30.38 s for GNU. The three-stage
error count took 11.82 s on four CPUs versus 38.54 s on one. With two worker
SIGKILLs it took 14.89 s and produced the same SHA-256 after replaying three
maps. These are single runs on an i7-10750H. See the [performance summary](docs/PERFORMANCE.md)
and [captured results](perf/079-acceptance.md) for the inputs, baselines and limits.

## Documents

| Path | Contents |
| --- | --- |
| [DESIGN.md](DESIGN.md) | What the finished engine does, the milestones and their checks, design decisions, benchmark targets, schedule |
| [RETROSPECTIVE.md](RETROSPECTIVE.md) | Design tradeoffs, failure modes, next steps and commit history |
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

The engine needs Linux, since it relies on `/dev/shm`, fork and `os.sched_setaffinity`.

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
