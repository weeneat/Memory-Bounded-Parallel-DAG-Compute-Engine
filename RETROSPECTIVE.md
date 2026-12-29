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
