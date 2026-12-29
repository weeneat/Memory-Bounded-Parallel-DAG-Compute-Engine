# Building dagrun on one Linux host

## What changed as the engine grew

Numbers below refer to the [commit ledger](PROGRESS.md#commits). The [walkthrough index](explanations/README.md)
links changes to worked examples. Historical timings describe those revisions on the development laptop.

### 1. Getting the same words on four processes (1–37)

If a split lands in the middle of `orders`, two workers might count `ord` and `ers`. Moving each
boundary forward to a line start once gave every task a precise byte interval to read again. Counting
lines first would require a second pass. Reading blocks kept the interpreter out of the inner loop (3–7).
Forked workers inherited handlers, including lambdas that standard pickle cannot send (13).
A readable socket may hold just one byte of a length header. The selector loop saved partial frames
and served other workers. Limiting each worker to one request prevented a deadlock where both ends
filled their send buffers and neither could read (8–19).

The first performance comparisons also measured six CPUs' worth of background work. Repeating the
experiments on a quiet machine changed the measured cost of a C round trip from 10.0 to 3.88 µs.
The speedup from reusing the receive buffer held up ([record 007](perf/007-quiet-host.md)).

### 2. Giving data a lifetime outside a worker (38–88)

A reader capped at 128 MiB can use a 64 KiB window into a 256 MiB file. A whole-file mapping fails.
Hard and soft `RLIMIT_AS` limits cover these mappings too, where a data limit left a hole (47–57).
The writer used exclusive creation. The coordinator traced segments by PID because it might die
between creating a segment and adding it to a cleanup list. A later sweep handles SIGKILL, while
a reused PID can delay reclamation (58–63).

Early descriptor transfers lost to a queue. Marshalling lists in C and predicting the next block's
row count removed per-row Python work. Equal batch sizes made the comparison fair (64–88).
A [socket stream](perf/019-transfer-comparison.md) still won for two live peers. File-backed blocks
can serve multiple readers later. Decoding them still allocates Python objects.

### 3. Sorting and reducing beyond a worker’s memory limit (89–137)

Fixed charges for Python objects made spill points repeatable across attempts. Sampling live RSS
would move them with allocator history. Independent zlib blocks allowed streaming reads on Python
3.10. A zero length terminates a run because EOF alone also describes a file truncated between
blocks (89–97). For the byte sort, sampling with `pread` avoided a full scan before partitioning.
Workers merged ranges into separate files whose final sizes were unknown at dispatch. The coordinator
concatenated them with `sendfile` in range order (98–112).
The aggregate job combined repeated keys before spilling. With 300 paths in the 2 GiB log,
this cut 576 runs to 16 ([record 032](perf/032-milestone-3-aggregate.md)). An unbounded dictionary
would lose the memory guarantee on distinct keys. Merging by key alone preserved the order of partials
for repeatable floating-point sums with the same input splits and budgets (113–137).

### 4. Turning operators into a plan (138–204)

The local interpreter made a small, independent oracle. A topological sort reported cycles before
execution. Grouping, joining and sorting cut the graph into stages. Narrow operators shared a pass,
and appending nodes then reversing once removed the quadratic cost of inserting at the front (138–168).
CRC32 made key placement repeatable between interpreters. Merge joins read groups in key order
without indexing a whole input. Sampling every 256th sorted key avoided a random draw per row.
Equal bounds could give empty partitions, but kept a tie together. The first reader merged from
the start of each run for every range, doing [2.50 times the work](perf/050-range-reader.md) for
four balanced ranges (169–195). Packing homogeneous rows as columns and tuples removed a Python call
per row on each side of the socket while preserving field names on collection (196–204).

### 5. Separating worker lifetime from task lifetime (205–216)

The pool watched one selector across dispatches. EOF showed worker death, but a worker killed with
unread requests could also cause a connection reset. Handling both made a second descriptor per
worker unnecessary. Reaping and replacing the process restored capacity (205–210). Only the scheduler
knew which results still mattered. It derived readiness from committed parents and running tasks
instead of repairing queues after a loss. Numbering attempts separately from partitions gave retries
distinct output names and kept timing and ownership visible to the coordinator (211–216).

### What a retry has to prove (217–234)

A worker dies while reading partition 4. It also produced partition 2. Another worker might still
be reading 2. The coordinator must satisfy two different requirements at once (219–222).

1. Hide 2 from new readers. Rebuild it only when a waiting consumer needs it.
2. Leave 2's files reachable until readers of the old attempt finish. Unlinking immediately works
   for a descriptor that's already open, but a generator can defer the open until the next pull.

A snapshot of parent **attempts** solves the second problem. Walking from the unfinished sink
toward its inputs solves the first. A forward scan over missing slots alone can reprocess an entire
stage after its results have already been consumed. An independent byte parser (217–218) establishes
the expected result without using the DAG's grouping or sorting code.

The scheduler puts a deadline on epoll when an idle worker could race a slow peer. Waiting solely for
the next reply could leave the only straggler running forever. Fresh prefixes keep attempts apart.
Killing the loser interrupts a blocking call and preserves previous acknowledged outputs (223–224).
A failure of the coordinator itself still requires a fresh job.

Only combine before the shuffle if every consumer permits it. A raw join sharing that producer would
drop duplicate rows otherwise. A distinct SUM marker lets callers request strict operator.add ordering
separately (225–226). Fixed shared-memory slots simplify retries and avoid shared mutable counters.
They can strand space after a tiny early attempt. Page-aligned descriptors and a disk fallback bound
the cost of keeping outputs for later readers (227–230). CSV parts avoid materializing the complete
result and a final rename hides incomplete output (231–232). Seeded kills target active tasks and
an owner of a completed map, exercising two forms of loss in one run (233–234).

### What made the evidence trustworthy (235 onward)

- Measure inside the worker. The coordinator cannot infer resident peaks from a configured virtual
  memory limit. A killed worker cannot supply final counters. Show that gap explicitly in the SVG.
  One clock and separate attempt rows make overlap visible (235–238).
- Change affinity while holding splits fixed. Save each run separately, use equal IPC payload sizes
  and compare sorted bytes. Fresh interpreters isolate forked workers from earlier allocations.
  The first full run overlapped test traffic, so keep it as a functional check (239–244).
- Place the range index after the terminator. Older sequential readers still stop there. Last keys
  and left bisection keep equal keys that span multiple blocks. An initial edit also wrote a trailer
  in the plain line writer. Four tests caught that error before commit (245–246).
- A backup exception once aborted a healthy original. Keep that original alive, suppress more
  backups, and cancel every remaining peer on a terminal exception. Tests cover both branches,
  the retry limit and a partial file left by a loser. Checking the multiplicity of repeated tasks
  catches extra work that a set of partition names hides (247–252).

## What to watch next

1. Measure skew using a single dominant key and many tiny runs. Stream reductions where possible
   and bound merge fan-in with intermediate runs. A join can still require a very large cross product.
2. Track tmpfs occupancy and disk free space across coordinators. The current allowance is per job.
   Add cross-job admission control before promising a machine-wide reservation.
3. Inspect the timeline for slow peers and heavy retries. A lone task with no completed peer has no
   median. A watchdog needs explicit cancellation semantics for functions with side effects.
4. Separate process-crash recovery from durable restart. A manifest, input versioning and fsync
   boundaries would be needed before testing power loss. A coordinator SIGKILL can leave disk spills.
5. Keep the trust boundary local. Workers inherit Python code and the engine decodes pickle and
   marshal. It provides a memory limit for cooperative jobs, no isolation from hostile code.

The measured boundary for this release is [079](perf/079-acceptance.md).
Entries 253–256 connect the runnable example and invariants to those results.
The retrospective draws on each numbered decision and its alternatives in
[PROGRESS.md](PROGRESS.md#commits), including cases where tests or new
measurements changed the initial plan.
