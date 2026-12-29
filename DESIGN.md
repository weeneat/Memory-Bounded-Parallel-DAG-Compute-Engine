# Memory-Bounded Parallel DAG Compute Engine

## What you will build

Build `dagrun`, a single-host engine that runs multi-stage data pipelines across Linux worker processes.
A pipeline stays lazy until `.collect()` or `.write()`, then compiles into a DAG of stages. Workers run
partitions in parallel under kernel-enforced memory caps, exchange shuffle data through `/dev/shm` rather
than pickled pipes, spill to disk when their buffers fill and recompute lost partitions from lineage after
a crash. Everything uses Python 3.10+ and its standard library.
The first usable version counts words in a file with 2–4 workers. The finished version sorts and aggregates
a 2 GiB log with four workers capped at 128 MiB each, survives two SIGKILLs with byte-identical output and
draws every task attempt on an SVG timeline. Code lives in the `dagrun/` package, one module per concern
(`splits`, `ipc`, `workers`, `shuffle`, `dag`, `scheduler`, `telemetry`) that becomes a subpackage once it
outgrows a file. Tests live in `tests/`, benchmarks in `bench/` and per-commit perf records in `perf/`.

## Follow one log line through the system

The reference job counts server errors per path, most frequent first:

```python
(Dataset.read_csv("access.csv", columns=("ts", "method", "path", "status", "ms"))
    .filter(lambda r: r.status.startswith("5"))
    .map(lambda r: (r.path, 1))
    .group_by_key().reduce(SUM)
    .sort_by(lambda kv: (-kv[1], kv[0]))
    .write("errors_by_path.csv"))
```

1. `.write()` compiles the DAG. The planner rejects cycles, orders operators topologically and fuses
   `read_csv → filter → map` into one function applied to each record. It cuts stages at `group_by_key`
   (hash shuffle) and `sort_by` (range shuffle), giving three stages. `SUM` is associative and commutative,
   so it also runs as a map-side combiner.
2. The coordinator forks four workers, each joined to it by an AF_UNIX socket pair, and sends map task 3
   only `(path, start, end)`. Worker 1 reads that byte range from the first line beginning inside it and
   meets `2026-12-07T10:00:01Z,GET,/api/orders,503,182`.
3. The fused function keeps the row and emits `("/api/orders", 1)`, which the combiner adds to that key's
   count. `zlib.crc32(b"/api/orders") % 4` sends the key to reduce partition 2 in every process and every
   run. When the buffer reaches 80% of its budget, the worker sorts it by key and writes one compressed
   run per reduce partition to the spill directory.
4. At task end the remaining entries go into 64 KiB blocks of length-prefixed records inside a `/dev/shm`
   segment the worker owns, or into one more run file once the host-wide shared-memory budget is spent.
   Each block is one list in `marshal`'s format 2, and each reduce partition's entries get blocks of
   their own.
   The completion message carries descriptors only, such as `("dagrun-7-w1-s0p3a0", 131072, 65536)`.
   The coordinator commits the first successful attempt of each partition and records its lineage:
   input range, attempt and owning worker.
5. Reduce task 2 maps 64 KiB windows of its blocks, streams the spill runs and merges everything with
   `heapq.merge` in (key, map partition, run) order. The partial counts for `/api/orders` add up to one
   total. Memory grows with the number of runs, not the size of the data. Each reduce task also reports
   a seeded sample of its output sort keys.
6. The coordinator picks range boundaries from those samples and gives each sort task one key range.
   Each task merges its range and writes a part file. Concatenating the parts in order yields the output,
   which must match `LC_ALL=C gnusort` applied to the same rows.
7. If worker 1 is SIGKILLed during the reduce stage, its pidfd becomes readable. The coordinator deletes
   the segments and spill files it owned and marks lost both its running reduce attempt and the map outputs
   it held. Lineage shows map partition 3 needs only bytes `[start, end)` of `access.csv`, so that one task
   reruns on a freshly forked worker. The output must have the same SHA-256 as an undisturbed run.
8. Every attempt appends its stage, partition, worker, start and end times, outcome, record counts,
   shared-memory bytes and spill counts to a task log, which renders as an SVG Gantt timeline.

## Milestones and how to verify them

| Milestone | Working result | Evidence |
| --- | --- | --- |
| Vertical slice | Fork 2–4 workers joined by `socket.socketpair()`, frame messages with a 4-byte length and multiplex them with `selectors`. Split a file into newline-aligned byte ranges, count words in parallel and merge the counts. | Counts equal `collections.Counter` over the whole file for 1–4 workers, including a word that crosses a split boundary and a file without a final newline. |
| Zero-copy and caps | Write 64 KiB record blocks into worker-owned `/dev/shm` segments and pass `(segment, offset, length)` descriptors. Readers map 64 KiB windows. Each worker sets `RLIMIT_AS` before running tasks. The coordinator deletes segments on success, error, SIGINT and SIGTERM, and at startup removes those left by dead coordinators. | Compare 100 MiB and 500 MiB transfers with `multiprocessing.Queue`: wall time, throughput and CPU seconds of both processes. An over-cap allocation becomes a reported task failure. A capped reader that cannot map a segment leaves it intact. No `dagrun-*` entries remain after a normal run, a crash or Ctrl-C. |
| Spill and external sort | Buffer map output up to 80% of the worker's budget, then sort and write a compressed run. Merge runs with `heapq.merge` over buffered streaming readers. Combine SUM, COUNT, MIN and MAX on the map side. | Sort a 1–2 GiB file with four workers capped at 128 MiB. The output equals `LC_ALL=C gnusort` byte for byte. Record peak RSS per worker, run count and spilled bytes, with and without the combiner. |
| DAG and stages | Build the lazy `Dataset` API. Reject cycles, order operators topologically, fuse narrow operators into one pass per partition and cut stages at `group_by_key`, `join` and `sort_by`. Start each stage once its parents have committed. | The reference job's printed plan has three stages. A hand-built cyclic graph is rejected with the cycle named. Results match a single-process reference for map, filter, group, reduce, join and sort. |
| Lineage and speculation | Record each partition's committed attempt, parent partitions and owning worker. When a worker dies, delete what it owned and rerun only lost partitions that are still needed. Back up any task running over twice its stage's median, commit the first finisher and cancel the other. | With a fixed seed, SIGKILL two workers during the reference job. The SHA-256 matches a clean run, the log names only lost partitions as recomputed and the overhead is reported. A task delayed by an injected sleep loses to its backup, and only the backup's outputs remain. |
| Measure and present | Render SVG Gantt timelines. `./bench.sh` runs the 2 GiB sort, the IPC comparison, 1/2/4-CPU scaling and the SIGKILL test. The README explains the memory and failure invariants. | `bench.sh` runs from a clean checkout. PROGRESS.md records hardware, Python version, commit, commands, memory state and results. |

## Schedule

The brief (`memoryboundedparalleldagengine.pdf`) budgets six weeks at 10–15 hours a week, 60–90 hours
in all. At 9 hours a day, 63 a week, that is about 7–10 working days, plus the time that walkthroughs
and perf analyses take. With at most 50 lines of non-test code per commit, the six milestones need an
estimated 35–45 code commits, each followed by a perf record: roughly one milestone every one to two days.

## Design decisions to test

Measured on this host while writing the design (CPython 3.14.4, Linux 7.0, 128 MiB `RLIMIT_AS`):

- **Fork workers explicitly.** Python 3.14 starts `multiprocessing` children with forkserver by default.
  Forkserver pickles each child's target and arguments, and the standard pickle cannot serialize lambdas.
  Fork after the plan is built (`multiprocessing.get_context("fork")` or `os.fork`) so workers inherit
  user functions. Keep the coordinator single-threaded, because forking a threaded process can deadlock the child.
- **Never fork while the coordinator maps data.** A fresh worker used 33 MiB of address space. One forked
  after the coordinator had mapped a 256 MiB segment started at 289 MiB, above its cap, and could allocate
  nothing. The coordinator creates and deletes segments by name only.
- **Never attach with `SharedMemory(name)` in a capped worker.** It maps the whole segment. Attaching
  a 256 MiB segment failed with ENOMEM, and CPython's error path (`multiprocessing/shared_memory.py`,
  lines 118–119) then deleted the segment for every process, even with `track=False`. Opening
  `/dev/shm/<name>` and mapping a 64 KiB window worked under the same cap.
- **Pack and parse whole blocks in C, and keep `/dev/shm` though a stream is faster.**
  - Per-record Python cost 183–185 ns a row to write blocks and 171–172 ns to read them. `marshal`'s
    format 2, with blocks cut by guess and step, costs 51–53 and 30 ns (records 016–018).
  - Moving 490 MiB, descriptors then beat `multiprocessing.Queue` 1.5× on wall time and on CPU.
  - Between two running processes, marshalled lists through a socket pair are faster still (record
    019). The shuffle keeps `/dev/shm` all the same: map output must outlive its task, serve several
    reducers, bypass the coordinator and stay outside the workers' caps.
- **Handle both kinds of memory failure.** Past the `RLIMIT_AS` cap, `bytearray(200 MiB)` raised
  `MemoryError` and the worker kept running. Under `systemd-run --user --scope -p MemoryMax=64M
  -p MemorySwapMax=0`, an allocation of the same size got the process SIGKILLed (exit 137). Without
  `MemorySwapMax=0`, the kernel swaps the excess instead of enforcing the cap. `RLIMIT_AS` limits address
  space rather than resident memory, so report resident peaks from `VmHWM`.
- **Spill to real disk.** `/tmp` and `/dev/shm` are both RAM-backed tmpfs here (3.9 GiB each). Keep spills
  under `work/` on the ext4 root filesystem. Give `/dev/shm` a host-wide budget, since no worker cap counts
  its pages.
- **Partition deterministically.** Python seeds `hash()` of str and bytes randomly per interpreter. Forked
  workers share the coordinator's seed, but another run would place keys differently. Use `zlib.crc32` on
  encoded keys. Merge equal keys in (map partition, run) order, so recomputed and backup attempts produce
  identical bytes, even for float sums. A sort after a shuffle therefore orders ties by map partition,
  where `run_local` keeps the order its join or grouping produced, so compare such ties per key.
- **Separate death from slowness.** A worker's death shows up at once as a readable `os.pidfd_open`
  descriptor or EOF on its socket. Silence does not prove a hang: one long C call such as `list.sort` over
  a full buffer holds the GIL, so even a heartbeat thread would go quiet. Heartbeat age feeds straggler
  detection only.
- **A dead worker takes its outputs with it.** Model each worker as a machine, like a Spark executor
  without an external shuffle service: delete its segments and spill files, then recompute from lineage.
  Linux keeps an unlinked file readable by anyone who already opened it, so decide whether those readers
  may finish. Measure the alternative of keeping acknowledged outputs.
- **Commit one attempt per partition.** Attempts write under their own names. The coordinator commits
  the first success and deletes the outputs of failed, losing and cancelled attempts.
- **Estimate buffer memory from a fixed budget.** Python objects are far larger than their payload. Charge
  each combiner entry its encoded size plus a measured per-entry overhead. Fix the buffer budget in
  configuration and check it at startup against the cap minus the worker's baseline. A fixed budget makes
  spill points, and therefore partial sums, repeat exactly across runs and attempts.

## Benchmark targets

- Sort and aggregate a seeded 2 GiB synthetic access log with four workers capped at 128 MiB. Match
  `LC_ALL=C gnusort` for the full sort, and an `awk | gnusort | uniq -c` pipeline for the aggregate.
  This host's `sort` is uutils, so name `gnusort` explicitly. Report wall time, peak RSS per worker,
  run count and spilled bytes.
- Move 100 MiB and 500 MiB payloads by descriptor and by `multiprocessing.Queue`. Report wall time,
  throughput and both processes' CPU seconds. Their ratio supports the résumé's IPC claim.
- SIGKILL two workers at seeded random times during the reference job. Report the matching SHA-256,
  the recomputed partitions and the overhead against an undisturbed run.
- Pin the reference job to 1, 2 and 4 CPUs with `os.sched_setaffinity`, so this 12-thread laptop
  behaves like the 2–4-core target.
- With every result, record the CPU, CPUs used, MemAvailable and swap use at the start, Python version,
  commit and command.

The first Python commit will split a file into newline-aligned byte ranges. A test will check that every line
is read exactly once for 1 to 8 splits, including a line that crosses a boundary, a line longer than a split
and a final line without a newline.

## Implementation decisions after testing

The opening trace describes the design target. The following rules specify what the current pooled
Dataset path enforces. The dedicated byte sort and aggregate remain separate jobs on Pool.map.
Use `python3 -m unittest discover -s tests -v` for the checks and `./bench.sh` for the full demo.

| ID | What must hold | Where and how to catch a violation |
| --- | --- | --- |
| D1 | No stage reads an unfinished parent. A running attempt has a fixed snapshot. | Run.ready walks backwards from unsatisfied demand, then forwards in plan order. Run.parents records input attempts. The overlap, missing-input and killed-reducer tests distinguish waiting from unnecessary replay. |
| D2 | Only a winning prefix is published. An interrupted writer cannot overwrite a winner. | Run.finish and cancel, exclusive opens and one atomic replace. The sleeping-map test creates a partial file, and the failed-write test preserves an earlier CSV. |
| D3 | A reader can finish when its producer dies. | Run.died invalidates the slot immediately. Run.reclaim waits for every pinned child to finish before unlinking. Delaying deletion matters because a generator may open its file after dispatch. |
| D4 | Shared tails have a fixed job budget, including retries. | Sixteen attempt IDs each allow 4 MiB across partitions. shared_run charges page-rounded offsets, tests an oversized tail and falls back to disk. Concurrent jobs contend for kernel tmpfs space. There is no cross-job allocator. |
| D5 | A worker cannot lift its own address-space cap. | start_worker sets hard and soft limits. The scaling audit checks every success and the worker tests allocate beyond the cap. Keep space for inherited mappings, interpreter, temporary allocations and merge blocks in addition to the buffer. |
| D6 | Equal keys remain together across ranges. | range_of and seek_range use inclusive lower bounds. The test corrupts a skipped prefix and checks every tie across several blocks. |

### Differences from the illustrative trace

- Socket EOF/reset is the death signal. One selector watches the control channels. There is no
  periodic heartbeat or separate pidfd. During intentional speculative cancellation the coordinator
  takes responsibility for earlier commits. Unplanned deaths invalidate intermediate outputs.
  A received terminal result or closed CSV part is already in coordinator custody.
- A successful reply carries measured counters. An interrupted attempt has timing and outcome only.
  The median is based on committed attempts. Ordinary work takes priority for idle workers.
  A single task without a completed peer cannot supply a speculation threshold.
- A range producer samples deterministically at stride 256 and appends an index to disk runs.
  Shared-memory tails use mapped windows. Full buffers still spill to disk. Very large keys, a single
  oversized group and many simultaneous runs can exhaust memory or descriptors.
- SUM is an explicit opt-in to regrouping, and all readers of the hash shuffle must agree.
  Use integer counts for exact sums. Fixed splits and charges make replay repeatable on deterministic
  data. Changing partition count can change floating-point rounding or tie order.
- The 2 GiB scaling job uses twelve source tasks and four partitions to leave active work on
  workers that own finished maps. The standalone byte sort and count use four input tasks.
  Scaling includes process creation, execution and cleanup. CSV formatting, hashing and rendering
  the collected 300 totals occur outside the timer.
