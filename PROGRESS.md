# Project ledger

## Résumé bullets

Each bullet rests on evidence recorded below. A number enters only after a perf record measures it.

- Designed a single-host parallel DAG engine in Python, specifying zero-copy shared-memory shuffles,
  kernel-enforced worker memory caps, external merge sort and lineage-based recovery.
- Built a per-commit performance ledger that measures each engine change against this laptop's
  measured ceilings (9.7 GB/s page-cache reads, 17.3 GB/s DRAM scans from one core, 3.9 µs socket
  round trips in C) and against the fastest equivalent CPython code, tracing each gap through
  bytecode, system calls and page faults; re-measured every record after finding that stuck
  background processes had halved single-core speed.
- Profiled and fixed four hot paths:
  - line input became 3.4–3.7× faster (106 → 29–32 ns a line, level with CPython's fastest line
    loop) by moving per-line Python work into per-block work;
  - coordinator–worker round trips became 1.7× faster (26.5 → 15.3 µs) after `strace` showed glibc
    mapping and unmapping a 256 KiB buffer on every `recv()`;
  - shared-memory record blocks became 3.5–3.6× faster to write and 5.7–5.8× faster to read
    (183–185 → 51–53 and 171–172 → 30 ns a row): specialized bytecode showed 30 instructions per
    row, so marshal's C code now packs and parses whole blocks. The blocks are cut by a guess-and-step
    search that looks up 3.5 rows in each block of 1,255.
  - collecting rows from workers became 1.56× faster (1,276–1,287 → 815–823 ms for 399,678 rows):
    pickling each namedtuple ran Python code per row in the workers and again in the coordinator, so
    workers now send a batch's column names once with plain tuples.
- Built a fork-based worker pool that multiplexes AF_UNIX socket pairs with epoll and length-prefixed
  pickle frames, and caps each worker's address space with `RLIMIT_AS`, so that an allocation past the
  cap becomes a reported task failure: four workers run CPU-bound tasks 3.6–3.8× faster than one
  process, within 0–4% of free-running processes, and the tests catch 52 of 53 deliberately seeded
  bugs.
- Built a zero-copy shuffle transport on `/dev/shm`.
  - Workers write marshalled 64 KiB record blocks into segments they own and pass `(segment, offset,
    length)` descriptors. Readers map one block at a time, within their memory caps.
  - Moving 490 MiB between processes, it is 1.5× faster than `multiprocessing.Queue` and uses 1.5× less
    CPU. At 98 MiB the wall times tie, with the same CPU saving.
  - A coordinator that returns, raises, or gets Ctrl-C or SIGTERM leaves no segment behind.
- Made shared-memory cleanup crash-safe. Every `/dev/shm` segment is named after its coordinator's
  pid, so a coordinator deletes its own segments when it finishes, fails, or gets Ctrl-C or SIGTERM:
  1,000 segments of 64 KiB in 7.4–7.5 ms, within 1.10× of the cheapest CPython. Each startup removes
  the segments of dead coordinators. Readers map one 64 KiB block at a time, so a memory-capped reader
  that cannot map one fails its task and leaves the segment intact. The tests catch all 15 bugs seeded
  into this code.
- Diagnosed a parallel word count's 1.85–1.96× four-core ceiling with clock sampling, contention
  experiments and a C baseline: the laptop's clock falls from 4.6 to 3.0 GHz under sustained load, and
  four 3.1 MB hash tables overflow the shared 12 MiB L3 (+38% cycles per word), while the engine's
  own overhead stayed within ±1% of free-running processes.
- Built an external merge sort on the pool from range bounds sampled with `pread`, compressed sorted runs
  spilled at a fixed memory budget, and `heapq` merges. Four workers capped at 128 MiB sort a 2 GiB,
  44.6-million-line log in 25.3 s, byte-identical to GNU sort, which took 22.7–26.5 s with a 256 MiB
  buffer. No worker passed 67 MiB at 256 MiB or 2 GiB. At 256 MiB, the job is 2.86× faster than the same
  tasks in one process and 1.82× faster than an in-memory CPython sort that peaks at 1.2 GB. A startup
  check refuses any memory budget that cannot fit under the cap; at the largest it allows, workers still
  peaked 19 MiB under the cap.
- Built a map-side combiner for SUM, COUNT, MIN and MAX. It folds partials into a dict that charges
  each entry against the memory budget, and spills hash-partitioned sorted runs that reduces merge by
  key. On four workers capped at 128 MiB it counts a 2 GiB, 44.6-million-row log by path in 4.4–5.4 s:
  4.1–4.4× faster than `awk | GNU sort | uniq -c`, and within 1.54× of the fastest CPython count found.
  Without the combiner the same job writes 576 runs instead of 16, 11.6 MB instead of 7.7 KB, and takes
  5.3–5.7× as long, with workers at 67 MiB instead of 16 MiB. The per-entry charge, calibrated from
  measured RSS, keeps peaks at 79–82% of any budget from 8 to 64 MiB.
- Built a lazy `Dataset` API whose plans fuse narrow operators into one pass per partition, are cut into
  hash- and range-shuffled stages at `group_by_key`, `join` and `sort_by`, and run stage by stage on the
  forked pool.
  - **Correctness:** results match a single-process reference. The tests catch all 40 bugs seeded into
    the executor and its API, after one survivor showed a gap that a new test closed.
  - **Speed:** on a 64 MiB, 1.4-million-row log, four workers run the reference job (filter, count by
    path, sort) 3.0× as fast as one process, within 1.6× of hand-written tasks on a `multiprocessing`
    pool, with each worker under 29 MiB RSS. Forking and the final sort stage take about 5 ms of the
    368.
  - **Scaling:** clock sampling and contention probes trace the rest of the shortfall from 4× to the
    host, not the engine: the four-core clock costs 8%, and shared cache and memory another 11%.
  - **Memory:** in one process the staged job allocates 42× less at its peak than the in-memory
    reference.

- Recovered a three-stage DAG from two worker SIGKILLs per run with identical CSV hashes in three 64 MiB trials, replaying only lost maps ([069](perf/069-two-kills.md)).

- Built selective lineage recovery, speculative execution and SVG attempt traces. On a seeded 2 GiB
  log, four workers capped at 128 MiB matched the clean SHA-256 after two SIGKILLs by replaying three
  maps. The reference DAG ran in 11.82 s on four CPUs versus 38.54 s on one ([079](perf/079-acceptance.md)).

## Milestones

| Milestone | Status | Evidence |
| --- | --- | --- |
| Project design | Done | DESIGN.md follows one log line from a lazy pipeline through a map task, a `/dev/shm` shuffle, an external merge and a worker crash, and defines a check for each milestone. |
| Vertical slice | Done | Newline-aligned input splits (commit 3); line reading level with the CPython floor on a quiet host (commit 6, record 007); framed messages over socket pairs (commit 8); forked workers that answer tasks until end of file (commit 13); a pool on epoll (commit 17); a parallel word count equal to one `Counter` for 1–4 workers, across a word cut by the even split and a missing final newline (commit 32). |
| Zero-copy and caps | Done | Records in 64 KiB `/dev/shm` blocks passed as descriptors, each block mapped alone (commits 38, 47); an over-cap allocation becomes a reported task failure (commit 53); a capped reader that cannot map a segment leaves it intact (commit 56); a coordinator under `owned()` leaves no segment when it returns, raises or gets Ctrl-C or `SIGTERM`, and the next startup sweeps what a `SIGKILL`ed one left (commits 58, 61); against `multiprocessing.Queue`, the same wall time at 97.9 MiB and 1.51–1.56× faster at 489.6 MiB, with 1.5× less CPU at both (commit 84, record 019). |
| Spill and external sort | Done | The 2 GiB sort matches `LC_ALL=C gnusort` byte for byte with four workers capped at 128 MiB, each peaking at 66.0–66.6 MiB RSS; 352 runs, 459,531,546 bytes spilled (commits 89–107, record 027). Counting the same log's rows by path, every count equals `uniq -c`'s: with the combiner in 4.68–5.41 s, 16 runs, 7,654 bytes spilled and workers at 15.4–16.4 MiB; without it in 26.56–28.80 s, 576 runs, 11,559,940 bytes and 64.4–67.4 MiB (commits 113–131, record 032). |
| DAG and stages | Done | A hand-built cyclic graph is rejected with the cycle named (commit 138). The reference job's printed plan has three stages (commit 156). `collect` and `write` run each stage on forked workers after its parents finish, and the results match the single-process reference for map, filter, group, reduce, join and sort (commits 193, 196 and 199). A sort's ties after a shuffle come by map partition, as DESIGN.md's merge rule makes them, so those are compared per key. |
| Lineage and speculation | Done | [069](perf/069-two-kills.md) verifies two SIGKILLs. The W5-04 sleep test verifies one winner and loser cleanup. |
| Measure and present | Done | [079](perf/079-acceptance.md) records the clean checkout, final 2 GiB run, exact IPC payloads, CPU scaling and seeded recovery. All four timelines parsed with one bar per attempt. |

## Commits

Each entry gives the change, the decision with the alternatives it rejected, the verification and the
perf record. From entry 217 the benchmark and test slices also get numbered records.

1. `9c2ce8d` **Define the design and learning workflow.** Probes on this host (CPython 3.14.4, 128 MiB
   `RLIMIT_AS`) found a 33 MiB worker baseline, a recoverable `MemoryError` at the cap, a SIGKILL under a
   cgroup cap and a failed `SharedMemory` attach that deleted its segment. Decision: fork workers and
   map 64 KiB windows of `/dev/shm` files instead of the default forkserver and whole-segment attaches,
   which cannot ship lambdas or stay under the cap. The zero-copy milestone turns the probes into tests.
2. **Add a README and align the workflow with the full brief.** AGENTS.md now caps commits at 50 lines
   of non-test Python, requires a perf record with ideal and practical times after each engine commit,
   adds the Codex co-author trailer and the final retrospective. DESIGN.md gains a schedule.
3. **Split input files into newline-aligned byte ranges.** `split_ranges` moves each of the n−1 even
   cut points to the next line start with 128 KiB `os.pread` scans; `read_lines` yields one range's lines.
   Decision: align on the coordinator, so a task needs only `(path, start, end)` and lineage names exact
   bytes. Rejected: readers that skip a partial first line and read past their end (each repeats the
   boundary logic), splitting by line count (a full pass first) and `readline` scans (a long line would
   sit in memory whole). Verified: 3 tests pass; 1–8 splits yield every line once, including a line
   longer than a split and than one scan, and a last line without `\n`. Two seeded bugs fail them.
   Perf: [001](perf/001-input-splits.md).
4. **Add a benchmark harness.** `bench/harness.py` states the commit (flagging uncommitted `dagrun/`
   changes), interpreter, usable CPUs, MemAvailable and swap use; writes a seeded access log of 48-byte
   rows over 300 paths; and prints the median, min and max of repeated runs. Decision: generate data from
   a seed, so every run and every `gnusort` check sees identical bytes, instead of storing datasets.
   Verified: a test shows that one seed yields identical bytes of five-field rows.
5. **Record host ceilings and the perf of input splits.** `bench/splits.py` times `read_lines` over
   four ranges against a `readinto` ceiling and a `for line in f` floor; perf/000 lists this host's
   limits. DRAM reads saturate near 18.8 GB/s with two processes, so memory-bound phases gain at most
   about 1.4× from extra workers. Splits read at 0.21 GB/s: 3.6–4.0× slower than the CPython floor and
   35–36× slower than the 36.2 ms ideal; the `readline(limit)` call alone costs 102 ns a line.
   Decision: derive ideals from measured limits, not spec sheets (two DDR4-2933 channels promise 46.9 GB/s).
6. **Read ranges in blocks and split lines in C.** `read_blocks` reads a range in 128 KiB `os.pread`
   blocks cut after their last `\n`, so the next block rereads the partial line, and reads a line
   longer than a block whole. `read_lines` wraps each block in `io.BytesIO`, which shares it without a
   copy, and chains them. Decision: do Python work once per block, not once per line. Rejected, with
   one-session medians against 368 ms for ours and 349 ms for the CPython floor: iterating the file
   with a per-line position check (829 ms); a `FileIO` subclass that ends at `end` (475 ms, because
   `BufferedReader` looks up `closed` in Python on every line unless its raw file is exactly a
   `FileIO`); `readlines(hint)` or `splitlines` batches (572–589 ms, thousands of lines alive at
   once). Verified: 5 tests pass, including reads that end inside a line and a file that shrank;
   five seeded bugs fail them or hang until a timeout. Perf: [002](perf/002-block-reads.md).
7. **Record the perf of block reads.** Line reading takes 369–386 ms (66–69 ns a line): 3.3–3.7×
   faster than commit 3, within 1–12% of the 344–366 ms CPython floor and 10.2–10.7× the unchanged
   36.2 ms ideal. A `FileIO` subclass that overrides nothing still slows `BufferedReader` by 20 ns a
   line. Decision: keep `for line in f` as the practical bound, since every batching variant was slower.
8. **Frame messages over stream sockets.** `ipc.send` pickles an object and sends it behind a 4-byte
   big-endian length in one `sendall`. `Receiver.receive` makes one `recv` of up to 256 KiB, appends
   it to a `bytearray` and returns every message it completed, possibly none. Decision: decode
   incrementally, one `recv` per readiness event, so the coordinator's `selectors` loop never waits on
   a half-sent frame. Rejected: `multiprocessing.Connection.recv` and exact-length read loops (both
   block until a whole message arrives), newline-delimited messages (a pickle may contain any byte)
   and `sendmsg` with separate buffers (it can return after sending part, and has no retrying form
   like `sendall`). Verified: 4 tests pass: the wire format, a 5 MB message larger than the socket
   buffer, byte-by-byte delivery and two frames in one `recv`, and EOF inside a frame. Six seeded
   bugs fail them; a 5 s socket timeout turns lost bytes into a failure instead of a hang.
   Perf: [003](perf/003-ipc-frames.md).
9. **Benchmark message round trips between two cores.** `bench/ipc.py` forks an echo child on CPU 4
   for `dagrun.ipc` and one that pickles over raw `send`/`recv`, trusting one `recv` per message, the
   cheapest code doing the same work, and times 10,000 task-sized round trips from CPU 2. Decision: a
   forked `multiprocessing` child, so no process outlives the run, with the CPU set inherited at fork.
10. **Record the perf of framed messages.** A round trip takes 52–53 µs: 2.2–2.3× the 23 µs raw floor
    and 5.2–5.3× the 10.0 µs that `bench/unix_limits.c` measures in C. Each `recv(256 KiB)` costs an
    `mmap`, a `mremap` and a `munmap`, about 22 µs per round trip; 64 KiB reads cut it to 31 µs. A
    64 MiB message takes 184–185 ms against 17.6 ms in C, and 65,663 page faults on four new 64 MiB
    buffers explain about 143 ms of it. perf/000 gains the socket limits and the 1.88 GB/s first-touch
    rate. Decision: measure the ideal in C, since no Python code can show the kernel's own cost.
11. **Receive into a reused buffer.** Each `Receiver` now allocates one 256 KiB `bytearray`, calls
    `recv_into` on a `memoryview` of it and appends only the bytes received to `pending`. Decision:
    allocate the receive buffer once per socket. Rejected: a smaller `recv` (64 KiB measured 31 µs a
    round trip, but still allocates on every call and caps large reads at 64 KiB) and receiving
    straight into `pending` (a `bytearray` cannot lend its spare capacity to `recv_into` without
    being resized twice per call). Verified: the 4 ipc tests pass unchanged; three seeded bugs in
    the new lines fail them. Perf: [004](perf/004-reused-receive-buffer.md).
12. **Record the perf of the reused receive buffer.** Round trips take 31.1–31.7 µs, 1.7× faster than
    commit 8, 1.38–1.41× the raw floor and 3.4–3.5× the 9.09 µs C round trip of the same session.
    The run makes as many system calls as the floor. The 64 MiB message is unchanged at 182–185 ms.
    `bench/unix_limits.c` gains a call-size argument: call size does not matter, but the C ideal
    drifts about 10% between sessions. Decision: compare against a C run from the same session.
13. **Fork workers that answer tasks over socket pairs.** `start_worker` forks a child that closes its
    copies of the coordinator's end and of earlier workers' sockets, answers each `(task_id, task)` with
    `(task_id, True, result)` or `(task_id, False, traceback)` until end of file, then leaves through
    `os._exit` so it never runs the parent's code. Decision: plain `os.fork`, so handlers may be lambdas;
    a failed task is reported, and a dead worker shows up as end of file. Rejected: `multiprocessing`
    (its forkserver default cannot ship lambdas) and a stop message (end of file also covers a crashed
    coordinator). Verified: 3 tests pass. Mutation checks now copy `bench/` too and require the
    unmodified copy to pass; earlier copies lacked it, so every mutant failed at import. Rerun so,
    every `splits` and `ipc` bug is still caught (one rewritten to compile) and 4 of 5 worker bugs
    are. The survivor drops the parent's close of the child's end: CPython closes that socket anyway
    once `start_worker` returns and drops its last reference.
14. **Benchmark a forked worker's life.** `bench/workers.py` times 7 calls of 200 lives each: a bare
    `os.fork` and reap; the cheapest raw-socket life (socket pair, fork, one exchange, exit, reap); and
    `start_worker` running one task until its socket closes. It also counts the children's page faults.
    Decision: time whole lives, because a job pays for fork, exit and reap once per worker. Rejected:
    timing `os.fork()` alone, which hides the child's exit and the copy-on-write faults that follow.
15. **Record the perf of forked workers.** A worker's life (fork, one task, exit, reap) takes
    1.73–1.76 ms: 1.29–1.45× the raw-socket life and 4.2–4.3× the 411 µs estimated from C. A bare
    `os.fork()` costs 986–990 µs, 2.5× a C fork with the same 8 MiB resident, because the Python
    child copies 160–166 more pages. Zero-filling the two 256 KiB receive buffers explains about half
    of the remaining gap. Round trips through `serve` take 30.8–31.3 µs, no slower than the framed
    echo. `bench/fork_limits.c` puts a fork at 146 µs plus 31–32 µs per resident MiB. Decision: keep
    the buffers, since a job forks each worker once (about 7 ms for four), and fork workers before the
    coordinator grows. Rejected: 4 KiB buffers now, which save 0.2–0.3 ms per life but cap each
    `recv_into` at 4 KiB. The résumé bullets stay as they are until the parallel word count runs.
16. **Keep working after each commit.** At the user's request, AGENTS.md no longer stops after each
    commit: work goes straight on to the next change and stops only for a decision that is the user's,
    or when the project is done. Each commit is still verified, measured and logged.
17. **Run tasks on a pool of forked workers.** In `dagrun/scheduler.py`, `Pool(handler, n)` forks n
    workers, telling each to close the sockets of the workers before it. `map(tasks)` registers every
    socket with a `selectors.DefaultSelector` (epoll on Linux), keeps one task in flight per worker
    and returns results in task order. A failed task raises `TaskFailed` with the worker's traceback,
    and a dead worker raises `EOFError` instead of hanging. `close()` closes the sockets and reaps
    every worker. Decision: one task in flight per worker, so no task waits behind a slow one and the
    coordinator never blocks sending to a busy worker. Rejected: queueing every task up front (a
    worker blocked sending a big reply and a coordinator blocked sending it more tasks would deadlock)
    and `multiprocessing.Pool` (forkserver by default in 3.14, plus three helper threads in the
    coordinator). Verified: 5 tests pass, including a 3 MB reply and a `/proc/<pid>/fd` check that no
    worker holds the coordinator's end of any pair. All 8 seeded bugs fail them; a timer that
    interrupts every 10 s turns the two that hang into failures.
18. **Benchmark the pool.** `bench/scheduler.py` pins the coordinator to CPU 2 and the workers to
    CPUs 4, 3, 5 and 1, which are separate physical cores. For 1, 2 and 4 workers it times 10,000 tiny
    tasks, with the coordinator's CPU time per task; 64 CPU-bound tasks of about 5.4 ms each; and the
    same work as one coarse task per worker. `bench/unix_limits.c` now also reports the parent's CPU
    time per round trip, the coordinator's floor in C. Decision: pin each worker from the parent with
    `os.sched_setaffinity(pid, ...)`, so `Pool` needs no hooks for benchmarks.
19. **Record the perf of the pool.** Measured on a quiet host, after the stuck `ssh-add` processes
    were stopped. Four workers run CPU-bound tasks 3.6–3.8× faster than one process: 1.00–1.04× the
    time of free-running forks and 1.06–1.08× the 88.1 ms estimated from per-core speeds. Tiny tasks
    cost 15.7–15.8 µs each with one worker and 5.8–5.9 µs with four, 1.30–1.35× a raw-socket
    dispatcher. With four workers, the coordinator's CPU time per task equals the wall time, so the
    coordinator is the bottleneck. Decision: keep `selectors` and one task in flight per worker, since
    both costs matter only for tasks under a millisecond. The résumé bullets change in the next
    commit, which re-measures the older records on the quiet host.
20. **Re-measure the host and the earlier records on a quiet host.** Seven stuck `ssh-add` processes,
    started by the desktop's SSH agent, had kept about six CPUs busy during records 000–005. With them
    stopped, work bound by one core or by system calls runs about twice as fast. perf/000 now lists
    quiet-host ceilings, such as a 3.88 µs C round trip instead of 10.0 µs. Record 007 re-measures
    the main results: line reading 106 → 29–32 ns a line, level with the CPython floor; round trips
    26.5 → 15.3 µs; a worker's life 826–831 µs. The before-and-after comparisons held (block reads
    3.4–3.7× faster than commit 3, the reused buffer 1.7×). Gaps to the ideal changed with the
    ceilings: block reads are 5.4–5.8× from a 30.1 ms ideal, not 10.2–10.7× from 36.2 ms. Records
    001–005 gain a note that points to record 007. Decision: correct the ceilings and the résumé, and
    leave the old records as measured. Seeded bugs so far: 26 planted, 25 caught (splits 5 of 5, ipc
    8 of 8, workers 4 of 5, scheduler 8 of 8).
21. **Explain every commit.** At the user's request, every commit that changes code gets a detailed
    walkthrough under `explanations/`, committed before the next code change, and
    `explanations/README.md` maps every commit to its explanation. Commits that change only documents
    are explained by their entry here.
22. **Explain the input splits.** `explanations/README.md` maps each commit to its explanation, and
    `explanations/001-input-splits.md` walks through commit 3 from `split_ranges` on an 8-byte file.
    Each worked example, including the question's answer, was run against the code.
23. **Explain the benchmark harness.** `explanations/002-benchmark-harness.md` walks through commits 4
    and 5: `make_log` from seed 7 to a 481,954-byte first batch, `machine_state`, `bench` and the
    ceiling, floor and ours of `bench/splits.py`.
24. **Explain block reads.** `explanations/003-block-reads.md` walks through commit 6 with `CHUNK`
    patched to 8 bytes: a 14-byte file becomes two blocks and four lines, and a long line is read
    whole but never past its range's end. It names the five seeded bugs the tests catch.
25. **Explain framed messages.** `explanations/004-ipc-frames.md` walks through commit 8 byte by byte:
    the 24-byte frame of `"hello"`, a `Receiver` completing it on its last byte, CPython's
    constant-time prefix delete (46–50 ns at 1 and 64 MiB, measured) and the six seeded bugs.
26. **Explain the round-trip benchmarks.** `explanations/005-round-trip-benchmarks.md` walks through
    commits 9 and 10: one round trip of `bench/ipc.py` across CPUs 2 and 4, the raw floor, the 64 MiB
    transfers and `bench/unix_limits.c`. Its question derives the 37 ms of a new 64 MiB buffer from
    16,384 first-touch faults.
27. **Explain the reused receive buffer.** `explanations/006-reused-receive-buffer.md` walks through
    commits 11 and 12 from a fresh `strace`. Over 100 receives the old `Receiver` made 101 `mmap` and
    100 `mremap` calls on five runs of five, and the new one made no `mremap`. A new 256 KiB
    `bytearray` took 66 page faults. The walkthrough also explains why glibc's dynamic mmap threshold
    never rose.
28. **Explain forked workers.** `explanations/007-forked-workers.md` walks through commit 13 from
    `start_worker(lambda n: 10 // n)` and three tasks to exit code 0: fork and copy-on-write, why each
    socket end must be closed, `os._exit`, zombies and `pidfd_open`, and the five seeded bugs. 006 now
    runs its `strace` example from `work/`.
29. **Explain the worker benchmarks.** `explanations/008-worker-benchmarks.md` walks through commits 14
    and 15: one `life_ours()` on one core, fault counting with `RUSAGE_CHILDREN`, `bench/fork_limits.c`
    and its 0.062 µs per resident page. It also covers where 826 µs goes against 511 µs for a bare
    fork and 198.5 µs ideal. Its `strace` example was run and shows `getrandom` and `/proc/self/stat`.
30. **Explain the pool.** `explanations/009-worker-pool.md` walks through commit 17 from a traced
    `Pool(..., 2).map([3, 4, 5])`: `epoll_ctl` per worker, 22-byte task frames, one `epoll_wait`
    returning both replies, results by task id and `close()`'s parallel shutdown. It also covers
    the watchdog timer and the eight seeded bugs, recovered from the session's transcript.
31. **Explain the pool benchmarks.** `explanations/010-pool-benchmarks.md` walks through commit 18: the
    two-worker round step by step, CPU pinning to separate physical cores, the coordinator's CPU per
    task and the C parent's 2.65 µs ideal, and the spin ideal from per-core clock speeds. Every code
    commit so far now has a walkthrough.
32. **Count words in parallel.** In `dagrun/wordcount.py`, `count_range` counts one range's words a block
    at a time with `Counter.update(block.split())`. `word_count(path, workers)` maps the ranges of
    `split_ranges` over a `Pool`, merges the counts and closes the pool even on failure. Decision:
    a word is a run of bytes between ASCII whitespace, kept as bytes, and each task carries only
    `(path, start, end)`. Rejected: decoding to `str`, which adds a copy and makes Unicode whitespace
    split words; splitting per line, which runs Python once per line; and sending every word back
    for the coordinator to count, which ships the whole file through sockets. Verified: 18 tests
    pass. The milestone test checks 1–4 workers against one `Counter` over a 736,000-byte file
    whose two-worker cut falls inside a 16,000-byte word and that has no final newline. All five
    seeded bugs are caught: even byte cuts, splitting only on spaces, keeping the last count,
    reading one byte past a range, and counting a word once per block.
33. **Explain the word count.** `explanations/011-word-count.md` walks through commit 32 from
    `b"to be or\nnot to be"` on two workers to the merged `Counter`. It explains why no word is
    counted in pieces and covers the five seeded bugs. Its question uses a measurement: merging four
    50,000-word `Counter`s takes 18.9 ms, 0.31 ms of it the first merge, which `dict.update` does in C.
34. **Benchmark the word count.** `bench.harness.make_text` writes seeded text: lines of 12 words drawn
    with Zipf weights (1 / rank) from 50,000 random lowercase words of 2–9 letters, about 6.5 bytes a
    word. `bench/wordcount.py` runs on CPUs 1–5, five physical cores. It times one process counting
    the whole file, then `free_running` forks that only count their range, and `word_count`, for 1, 2
    and 4 workers. Decision: the practical for n workers is forks that count and exit, so ours minus
    practical is the cost of the pool, the results and the merge. Rejected: pinning each worker,
    because `word_count` forks its own pool; printing ns per word, so the commit stays within 50
    lines (the record derives it). Verified: 19 tests pass, and a 1 MiB run matched one `Counter`.
35. **Explain the word-count benchmark.** `explanations/012-word-count-benchmark.md` walks through
    commit 34. It traces `make_text` to 1 MiB, whose three most common words occur in the ratio
    1 : ½ : ⅓, the top one at 8.7% against 1 ÷ H(50,000) = 8.8%. It explains `free_running` as the
    practical, and the late binding that the `fn=fn, n=n` defaults prevent, checked on CPython 3.14.
36. **Record the perf of the word count.** 41,436,000 words, 256 MiB of Zipf text. One worker takes
    4.86–4.96 s (117–120 ns a word), two take 2.98–3.06 s, and four take 2.43–2.45 s: 1.85–1.96×
    one process, within ±1% of forks that only count. `bench/wordcount.c`, the new ideal, counts
    the same words in 717.6 ms on one core and in 297.0 ms per quarter on four, so ours is
    6.8–8.2× C. Diagnosis of the poor scaling:
    - The clock: under sustained load it falls from 4.6 GHz on one busy core to 3.0 GHz on four,
      a power limit, since the package cools and no throttle event is counted.
    - The L3: four 3.1 MB `Counter`s overflow the shared 12 MiB L3, costing 38% more cycles per
      word. A 1,000-word vocabulary and C show no such loss.

    Decision: keep the design, because neither limit is in the engine. Every scaling result now
    names its duration and clock. perf/000 gains rows for the sustained clock and the C word count.
    Rejected: tuning the word count further, since about 97% of its time is CPython's per-word
    cost inside C, in `split()` and the count.
    Perf: [008](perf/008-word-count.md).
37. **Explain the C word count.** `explanations/013-c-word-count.md` walks through `bench/wordcount.c`
    from commit 36 on `b"to be or\nnot to be"`: FNV-1a hashes, slots 49,316, 117,056, 23,716 and
    40,778, linear probing, keys that point into the mapped file, and `MAP_POPULATE`. It also says why
    C needs 17.3 ns a word where Python needs 115.
38. **Write records into `/dev/shm` blocks.** `dagrun/shm.py` adds `BlockWriter(name)`. It creates
    `/dev/shm/<name>` with `O_EXCL` and packs records, each behind a 4-byte length, into blocks of
    at most 64 KiB, unless one record is longer. Each block takes one `pwrite` at a multiple of
    4,096 bytes, where `mmap` can map from, and `close()` returns the `(name, offset, length)`
    descriptors. Decision: leave the gap after each block unwritten rather than writing zeros,
    which saves a copy, and refuse an existing name, so one attempt never overwrites another's
    output. Rejected: `multiprocessing.shared_memory`, which maps the whole segment and, when that
    fails in a capped worker, deletes it for every process (DESIGN.md); and a segment per block,
    which costs an open, a close and a name per 64 KiB. Verified: 21 tests pass and leave nothing in
    `/dev/shm`; all nine seeded bugs are caught. One, a buffer never emptied, was caught only by
    the 180 s timeout: each write rewrote the growing buffer, and the killed run left a 1.37 GB
    segment behind, which is why the milestone needs a startup sweep.
39. **Explain the block writer.** `explanations/014-block-writer.md` traces commit 38 under `strace`:
    three records make two `pwrite`s, of 19 bytes at offset 0 and 65,528 at offset 4,096, and a
    69,624-byte file in 17 pages whose unwritten gap reads as zeros. It covers `O_EXCL`, `O_CLOEXEC`,
    `pwrite`, Python's `%` with a negative left side, page-aligned `mmap` offsets, `bytearray`
    growth, and the nine seeded bugs.
40. **Benchmark the block writer.** `bench/shm.py` packs the first 100 MiB of the seeded access log,
    2,176,388 rows, into a `/dev/shm` segment 7 times with `BlockWriter` and 7 times with `one_loop`.
    `one_loop` does the same steps in one loop over local names, and was the fastest of six CPython
    variants tried. Each timed call creates, fills and deletes its segment.
    `tests/test_bench_shm.py` checks that both write byte-identical segments, so the baseline stays
    honest if the writer changes. Rejected baselines:
    - packing all rows with `map` and `join`, with no Python step per row: 1.8× slower, since it
      makes several passes over 2.2 million scattered objects;
    - one fixed buffer filled with `pack_into` and slice assignment: also 1.8× slower.

    Verified: 22 tests pass.
41. **Explain the writer benchmark.** `explanations/015-writer-benchmark.md` traces commit 40 from
    the log's first three rows, of 48, 45 and 47 bytes, through `one_loop`. It covers the 43-byte
    partial row that `rpartition` drops, what each timed call does and why it deletes its segment,
    the six variants behind the baseline, and the test that keeps the baseline byte-identical.
42. **Record the perf of the block writer.** `BlockWriter` packs 2,176,388 log rows (100 MiB) in
    520.2–520.9 ms, 239 ns a row. That is 1.54× `one_loop`, the fastest CPython, and 10.2×
    `bench/shm_write.c`, the new ideal at 51.2 ms. In the ideal, the kernel's share is 21.4 ms of
    `pwrite`s into new tmpfs pages (5.2 GB/s) and 7.0 ms to delete the segment. Diagnosis:
    - 78.5 ns a row come from two lookups that stay generic `LOAD_ATTR`s, `HEADER.pack` and
      `HEADER.size`, and from storing `self.pending` back twice a row. Since CPython 3.12 the
      compiler drops the method-call form of `x.m()` when `x` is an imported name.
    - A method call adds 14 ns.
    - Between fresh processes the writer varies 7.6%, at a constant 4.70 GHz and with no page
      faults.

    Decision: next, keep `pending` in a local and `pack` and the limit in globals, measured 26–30%
    faster. Rejected for now: a method that writes many records per call. perf/000 gains rows for
    writes into tmpfs, packing in C and a loop over many objects. Perf:
    [009](perf/009-block-writer.md).
43. **Explain the C block writer.** `explanations/016-c-block-writer.md` traces `bench/shm_write.c`
    from commit 42 on the log's first three rows, one 152-byte `pwrite`, under `strace`. It covers
    `MAP_POPULATE`, `htonl`, rounding up with a mask (and why the mask must be 64 bits wide, checked
    in C), the kernel-only pass, and what the program does not handle.
44. **Bind the block header's `pack` once.** `BlockWriter.write` now keeps `pending` in a local and
    reloads it only after `flush()`; since `+=` extends the same `bytearray`, nothing is stored back.
    It calls `PACK` and compares with `FIT`, module globals bound once from `HEADER`. Decision: act
    on perf record 009. It traced 78.5 ns a row to generic lookups of `HEADER.pack` and
    `HEADER.size`, since the compiler gives imported names no method-call form, and to storing
    `self.pending` back twice a row. Rejected:
    - a second `struct.Struct("!I")` in `shm.py`, which would call fast but duplicate the frame
      format;
    - a method that writes many records per call, deferred until the shuffle shows the writer
      matters.

    Verified: 22 tests pass. Five seeded bugs are caught, among them not reloading the local after
    `flush()` and copying the buffer instead of aliasing it.
45. **Record the perf of the faster write.** The writer packs the 2,176,388 rows in 381.0–382.8 ms,
    175 ns a row: 1.36–1.37× faster than record 009's runs. In eight fresh processes that ran both
    versions side by side, it is 1.37–1.46× faster, median 1.40×. It is now 1.12–1.13× `one_loop`
    and 7.5–7.6× the C ideal, which reran at 50.5 ms. A fitting row runs 27 instructions, against
    37 before, with no generic lookup left. The spread between processes fell from 5.3% to 1.9%.
    Decision: move on to the reader; the last 19–20 ns a row are the method call itself. Perf:
    [010](perf/010-faster-block-write.md).
46. **Explain binding `pack` once.** `explanations/017-bound-pack.md` traces commit 44's `write()`
    on the log's first row through all 27 instructions, with the stack after each group. It shows
    why the local and `self.pending` stay one object, and why `HEADER.pack` was slow. Compiling the
    same call on this machine's CPython 3.10.12, 3.12.3 and 3.14.4 shows that 3.12 and 3.14 drop
    the method-call form for an imported name, and 3.10 does not.
47. **Read one block by mapping only its pages.** `read_block((name, offset, length))` opens the
    segment read-only, maps `length` bytes from `offset` and closes the descriptor at once. It returns
    the block's records as `bytes`, copied out so that the mapping closes before it returns. `UNPACK`
    and `HEAD` join `PACK` as globals bound once from `HEADER`. Decision: map one block, never the
    whole segment, so a capped worker can read a segment larger than its cap (DESIGN.md), and delete
    nothing on failure. Rejected:
    - memoryviews of the mapping: closing it then raises `BufferError` while any record lives;
    - a generator, which would hold the mapping open between records;
    - `multiprocessing.shared_memory`, which maps whole segments.

    Verified: 23 tests pass, and the new test checks that no descriptor or mapping outlives the
    call. All five seeded bugs are caught; one was caught only after the test's records were made to
    end with an empty record.
48. **Explain the block reader.** `explanations/018-block-reader.md` traces commit 47 reading
    walkthrough 014's two blocks under `strace`, down to the window's line in `/proc/self/maps`: 16
    pages, `r--s`, file offset 0x1000. One `read_block` makes seven system calls. Two of them are
    CPython's `mmap` checking the file's size with `fstat` and keeping a duplicate descriptor
    until the mapping closes; `trackfd=False` would skip the duplicate. It also checks the exact
    errors behind the design: read-only writes, offsets, windows past the end, `BufferError`.
49. **Benchmark the block reader.** `bench/shm.py` now also writes the 2,176,388 rows into one
    segment and reads all 1,701 blocks back, 7 times with `read_block` and 7 times with
    `pread_block`, dropping each block's rows as a reducer that consumes them would. `pread_block`
    reads a block with one `os.pread` into `bytes` and runs `read_block`'s loop on that. It was the
    fastest of the variants tried (`work/shm_read_variants_0f3739a.py`), and a test checks that it
    returns exactly what `read_block` returns. `block_writer` now returns the descriptors. Rejected
    baselines:
    - one mapping of the whole segment, which DESIGN.md rules out for capped workers, and which was
      slower anyway;
    - reading every row into one list, which mostly measures 46,000 page faults for 174 MB of new
      objects.

    Verified: 24 tests pass.
50. **Explain the reader benchmark.** `explanations/019-reader-benchmark.md` traces commit 49's
    `pread_block` on one block under `strace`: three system calls against `read_block`'s seven, for
    one extra copy. It explains why each block's rows are dropped: keeping all 2.2 million rows makes
    about 46,000 page faults a call, because pymalloc returns its emptied 1 MiB arenas to the
    kernel. It also shows why `pread_block` is the baseline.
51. **Record the perf of the block reader.** `read_block` reads the 2,176,388 rows back from 1,701
    blocks in 360.9–361.5 ms, 166 ns a row. That is 1.09–1.10× `pread_block`, the fastest CPython, and
    19.1× `bench/shm_read.c`, the new ideal: 18.9 ms to `pread` every block and copy each record out.
    Diagnosis:
    - Parsing is 189 of a hot block's 199 µs. C parses a cached record in 3.4–3.5 ns; Python takes
      139–148 ns.
    - Mapping costs 6.0 µs a block more than `pread`, and parsing from the mapping 11.7 µs more:
      together the 17.7–18.5 µs by which `read_block` trails.
    - Of the 9.1 ns a record that a mapping adds to parsing, 6.7 ns are `unpack_from`. A `bytearray`,
      which counts its views too, adds 1.3–1.7 ns, and a `memoryview` of the mapping adds nothing.
      So the cost is in the mmap object's own buffer functions, in the separately loaded `mmap.so`.
    - A record runs 24 specialized instructions; `BINARY_SLICE` has no specialized form.

    Decision: keep mapping windows, as DESIGN.md specifies, until the milestone's transfer benchmark
    judges mapping against `pread` end to end. If mapping stays, pass `trackfd=False` (2%). Rejected
    for now: a block format with every length first, until the reduce side shows the parse matters.
    - Walkthrough 019 corrected: a page count, a fault cost, slicing blamed for `unpack_from`'s cost,
      and numbers since re-measured.
    - The first C and buffer runs overlapped an `ssh-add` spinning on CPU 3; they were re-run after
      it was stopped.
    - perf/000 gains rows for reading blocks and parsing them in C.

    Verified: 24 tests pass; every parsing pass of the C reader returns all 2,176,388 records. Perf:
    [011](perf/011-block-reader.md).
52. **Explain the C block reader.** `explanations/020-c-block-reader.md` traces `bench/shm_read.c`
    on three log rows under `strace`: one 152-byte block, then four system calls per mapped read
    (Python makes seven) and three per `pread`.
    - The machine code shows the record copies are kept, because `sink` is `volatile`, and the
      length read becomes one load and a `bswap`.
    - It tests the program's limit: a line longer than a block makes glibc's checked `memcpy` abort
      the program (status 134), leaving the segment to delete by hand.
53. **Cap each worker's address space.** `start_worker(handler, inherited, cap)` sets `RLIMIT_AS` in
    the forked child before it serves: soft and hard limit alike, so that no task can raise it again.
    `Pool(handler, n, cap)` gives every worker the cap.
    - A task that allocates past the cap gets a `MemoryError`. `serve()` already reports that as a
      failed task, and the worker goes on serving.
    - The cap counts the worker's whole address space, including what it inherits from the
      coordinator at the fork.

    Decision: `RLIMIT_AS`, as DESIGN.md specifies. Rejected:
    - `RLIMIT_DATA`. A child limited to 16 MiB above its use was refused a 64 MiB `bytearray` but
      allowed a 64 MiB read-only shared map of a `/dev/shm` file (`work/rlimit_kinds_53.py`). So it
      could not cap what a reader maps; `RLIMIT_AS` refused both.
    - A cgroup's `memory.max`. Past it the kernel's OOM killer kills a process, so a task would end
      as a dead worker, not as a reported failure. It also needs a delegated cgroup.
    - Checking memory from Python, for example with `tracemalloc`. The kernel would not enforce it,
      and allocations in C bypass it.
    - Setting only the soft limit, which a task could raise back to the hard limit.

    Verified: 26 tests pass. The new worker test caps a worker 64 MiB above this process's size and
    sends three tasks. A 128 MiB task fails with `MemoryError`; 1,000-byte tasks before and after it
    succeed; the coordinator's own limit is unchanged. All seven seeded bugs are caught:
    - the cap never set;
    - only the soft limit set;
    - `RLIMIT_DATA` used instead;
    - the coordinator capped;
    - the cap doubled;
    - `Pool` dropping the cap;
    - only the first worker capped.
54. **Record the perf of the worker cap.** On the default, uncapped path a worker's life takes 813–814
    µs: 1.39–1.41× `life_raw` and 4.26× the ideal of a C fork plus a C round trip, 190.9 µs (an
    estimate). Record 007 measured 826–831 µs. Diagnosis:
    - **A capped life takes 9.9 µs more (1.2%),** slower in 12 of 15 interleaved rounds. The
      `prlimit64` call costs only 0.19 µs; the time goes on five more copy-on-write faults per
      child.
    - **A task past the cap costs 181.23 µs a round trip,** the same as one raising
      `ZeroDivisionError`. Of that, 146 µs is `traceback.format_exc()`, which parses each frame's
      source line with `ast` to draw its markers.
    - **The refused allocation is three refused system calls,** `mmap`, `brk` and `mmap`, and touches
      no page.

    Decision: keep the cap and the failure reports as they are, and fork workers before the
    coordinator grows. Perf: [012](perf/012-worker-cap.md).
55. **Explain the worker cap.** `explanations/021-worker-cap.md` traces commit 53's test as a run under
    `strace -ff`:
    - the child sets the cap with one `prlimit64`;
    - it maps its `Receiver`'s 256 KiB buffer under the cap;
    - it is refused 128 MiB by two `mmap`s and a `brk`, and CPython raises `MemoryError`, which
      `serve()` reports.

    It covers soft and hard limits: raising the cap back fails with `ValueError`. It also explains why
    the cap is set after the fork, why `RLIMIT_AS` and not `RLIMIT_DATA` or a cgroup, and the seven
    seeded bugs.
56. **Test that a capped reader leaves a segment it cannot map whole.** A new worker test writes a
    32 MiB record and then a 5-byte one, which lands 32 MiB into the segment. It runs `read_block` in a
    worker capped 16 MiB above this process's size.
    - The small block is read, because `read_block` maps only that block's page.
    - The 32 MiB block fails with `OSError: [Errno 12] Cannot allocate memory`, reported as a failed
      task.
    - The segment is left whole: the coordinator then reads the 32 MiB record back. The test's
      cleanup unlinks the file, which would fail if the reader had deleted it.

    No code changed: `read_block` already maps one block and lets the `OSError` through. Decision:
    test with a real cap and a real segment. Rejected: making a mocked `mmap.mmap` raise `ENOMEM`. It
    would not show that the cap is what refuses the map, nor that a small block's map fits under it.

    Verified: 27 tests pass, and no `dagrun-*` segment is left. The new test catches three seeded bugs
    in `read_block`:
    - deleting the segment when the map fails;
    - returning no records instead of failing;
    - mapping from the segment's start, which makes even the small block fail.
57. **Explain the capped reader test.** `explanations/022-capped-reader.md` traces commit 56's test
    under `strace -ff`:
    - the small block, 9 bytes at 32 MiB + 4 KiB, maps as one page under the cap;
    - the 32 MiB block's `mmap` is refused with `ENOMEM` before anything is mapped;
    - CPython closes its duplicate descriptor, and `read_block` closes its own, so nothing leaks;
    - nothing unlinks the segment, which the coordinator then reads back whole.

    It also shows why the big record comes first: with the small one first, a reader that mapped
    from the segment's start survived the test.
58. **Find and delete each coordinator's segments by name.** `dagrun/segments.py` names every segment
    of a run `dagrun-<pid>-...`, after its coordinator's pid.
    - `delete(pid)` unlinks the segments of one coordinator and returns how many there were.
    - `sweep()` deletes those of every coordinator that is no longer running, and returns their pids.
      A coordinator is running if `os.kill(pid, 0)` succeeds, or fails with `PermissionError`
      because the process belongs to another user.
    - Only names with a pid of 1–7 digits count: Linux pids stay at most 4,194,304, and a longer
      number would make `os.kill` raise `OverflowError`.

    Decision: put the coordinator's pid in each name, so that no list of segments has to survive a
    crash. Rejected:
    - A list of segments in a file under `work/`: a crash between creating a segment and recording
      it would leak the segment, and the file needs its own cleanup.
    - Deleting every `dagrun-*` segment at startup: it would delete the segments of coordinators
      still running.
    - Checking each coordinator's start time as well as its pid. A reused pid only keeps a dead
      coordinator's segments until that process exits, so the gain does not pay for the code yet.

    Verified: 29 tests pass. The new tests catch all six seeded bugs:
    - a prefix without its last hyphen, which deleted `dagrun-<pid>0-...`;
    - the sweep ignoring liveness;
    - a `PermissionError` counted as dead, which deleted `dagrun-1-...`;
    - any number of digits, which crashed on an 11-digit name;
    - `delete` counting nothing;
    - the sweep deleting nothing.
59. **Record the perf of the segment sweep.** `delete(pid)` removes 1,000 segments of 64 KiB in 7.0
    ms. That is 1.09–1.11× the cheapest CPython code (one listing, then `unlink`), and 1.13–1.18× a C
    program that lists `/dev/shm` and calls `unlinkat`. A startup sweep with nothing to delete takes
    0.36 ms per 1,000 entries: about 4.5× the ideal of 0.08 ms (an estimate), and the cheapest CPython
    measured. Diagnosis:
    - **The kernel dominates.** An empty file's unlink costs 1.5–1.9 µs, and freeing each page 0.27–0.28
      µs.
    - **Two parts of `delete` cost more than they need to.** It runs 0.36–0.60 µs a segment above the
      practical. `os.path.join` costs 0.20 µs of that, and rebuilding the prefix for every name 0.094
      µs.
    - **A sweep that deletes lists `/dev/shm` twice:** once itself, and again in `delete`.

    Decision: keep both functions as they are. At the next change to `delete()`, build the prefix
    once and drop `os.path.join`. perf/000 gains a row for deleting `/dev/shm` files. Perf:
    [013](perf/013-segment-sweep.md).
60. **Explain the segment sweep.** `explanations/023-segment-sweep.md` traces a sweep under `strace`: one
    listing, a `kill(pid, 0)` per owner that answers `ESRCH` for the dead one, a second listing in
    `delete`, then one `unlink` per segment. It explains:
    - why the pattern takes `[0-9]{1,7}` and its final hyphen;
    - the sticky bit behind `PermissionError`;
    - why zombies and reused pids count as running, which keeps data rather than deleting it;
    - the six seeded bugs.
61. **Delete a coordinator's segments however it ends.** `owned()`, in `dagrun/segments.py`, is a
    context manager for a coordinator's work. It sweeps first and yields the prefix `dagrun-<pid>-`
    for this coordinator's segment names. When the work ends, by returning, raising, Ctrl-C or
    `SIGTERM`, it deletes every segment with that prefix.
    - Python raises `KeyboardInterrupt` on `SIGINT`, which unwinds through the `finally`.
    - `SIGTERM` would end the process without running any Python code. So `owned()` installs a
      handler that raises `SystemExit(143)`, and restores the previous handler at the end.
    - `SIGKILL` runs nothing, and the next coordinator's sweep deletes what it left.

    Decision: `try`/`finally` in a context manager. Rejected:
    - `atexit`, which runs neither on a signal Python does not handle nor after `os._exit`.
    - A `SIGTERM` handler that deletes the segments itself. It would run at any point in the
      coordinator, perhaps between creating a segment and recording it. Raising unwinds to one place.

    Verified: 31 tests pass. A forked coordinator makes three segments, then returns, raises, or
    sleeps until it gets `SIGINT` or `SIGTERM`. Each time it exits with the expected code and leaves
    no segment. One killed with `SIGKILL` leaves its three, and the next coordinator's startup deletes
    them. All six seeded bugs are caught:
    - no `SIGTERM` handler;
    - deleting only on success;
    - no startup sweep;
    - the handler left in place;
    - exiting with `os._exit` on `SIGTERM`;
    - deleting the parent's segments.
62. **Record the perf of the coordinator's cleanup.** A coordinator inside `owned()` holds 1,000
    segments of 64 KiB and gets `SIGTERM`. 7.4–7.5 ms after the `kill`, it has been reaped and its
    segments are gone. That is 1.08–1.10× the cheapest Python, a handler that deletes and exits, and
    about 1.2× the ideal of 6.2 ms (an estimate).
    - Ctrl-C costs the same.
    - After `SIGKILL`, the next startup's sweep takes 7.6–7.7 ms.
    - Entering and leaving `owned()` costs 9 µs.

    Finding: a signal that lands just before a blocking call is handled only when the call ends.
    - It hit 2 of 28 `SIGTERM` timings in a first run.
    - It hit 101–116 of 200 trials when the child blocks in `time.sleep` on another CPU, but only 1
      of 200 when it blocks in `epoll_wait`.

    Decision: keep `owned()`, and give milestone 3's event loop a `signal.set_wakeup_fd` socket. The
    résumé gains a bullet on segment cleanup. Perf: [014](perf/014-owned-cleanup.md).
63. **Explain the coordinator's cleanup.** `explanations/024-owned-cleanup.md` traces a coordinator
    that gets `SIGTERM` under `strace -ff`:
    - one `rt_sigaction` installs CPython's C handler;
    - `clock_nanosleep` is interrupted, and `terminate` raises `SystemExit(143)`;
    - the generator's `finally` restores `SIG_DFL` and unlinks the three segments.

    It also covers:
    - how `contextlib.contextmanager` throws the exception in at the `yield`;
    - why `SystemExit` and not an `Exception`;
    - why a worker forked inside `owned()` never runs its `finally` (checked: a worker's `SIGTERM`
      left the coordinator's segment in place);
    - the six seeded bugs.
64. **Time a transfer between two processes.** `bench/transfer.py` starts milestone 2's transfer
    benchmark with `transfer(method, load, passes)`:
    - it forks a producer, which loads its rows untimed and waits for the go;
    - the producer then sends the rows `passes` times by `method`, while this process receives them;
    - it returns the rows received, the bytes sent, the wall time, and both processes' CPU seconds
      after the go.

    A method is a pair: `produce(rows, passes)` runs in the producer, `consume()` here. `getrusage`
    counts user and kernel time over all of a process's threads, so it includes a
    `multiprocessing.Queue`'s feeder thread. If the producer dies while loading, `transfer` reaps it
    and raises.

    Decision: each process measures its own CPU time from the go, and the producer reports its share
    over a control socket pair. Rejected:
    - the child's whole `rusage` from `os.wait4`, which would include loading 100 MiB of rows;
    - timing both sides in one process, which would hide how the work splits between them.

    Verified: 35 tests pass. A test method pickles each pass whole through a socket pair. The tests
    check:
    - the counts;
    - that 0.2 s of CPU spent loading is not counted;
    - that 0.2 s spent in the kernel reading `/dev/zero` is;
    - that a producer dying while loading is reported and reaped.

    All five seeded bugs are caught. One, the coordinator keeping its copy of the producer's control
    socket, is caught only by the suite's timeout: the coordinator never sees end of file.
65. **Explain the transfer harness.** `explanations/025-transfer-harness.md` traces `transfer` under
    `strace -f`: the method's socket pair and the control pair, the fork, "1498500" bytes reported,
    the go, three 504,815-byte frames and `None`, then the producer's CPU time and the reaping. It
    covers why the producer loads its own rows, `getrusage` against `time.process_time`, why the
    coordinator closes its copy of the producer's end, and the five seeded bugs.
66. **Send rows through a `multiprocessing.Queue`.** `bench/transfer.py` gains the queue method.
    - `batches(rows)` cuts the rows into lists, each ending once its rows fill a 64 KiB block as
      `BlockWriter` would pack them: 4 bytes plus the row. Both methods then move the same units.
    - `by_queue()` puts each list on a fork-context `multiprocessing.Queue`, then `None`. It waits
      for the queue's feeder thread to flush before the producer reports its CPU time.
    - `transfer` now closes its control socket when the producer dies. Commit 64 left that socket to
      the garbage collector, which warned with a `ResourceWarning`.

    Decision: a list of about one block per `put`, the queue's best case. Rejected:
    - one `put` per row, which would measure a lock, a feeder wakeup and a pickle per row rather
      than the transfer;
    - packed blocks as `bytes`, which no user of a queue would send.

    Verified: 37 tests pass with no `ResourceWarning`. All eight seeded bugs are caught. One, not
    waiting for the feeder thread, is caught only by the suite's timeout: the producer exits before
    `None` is written, and the consumer waits for it.
67. **Explain the queue method.** `explanations/026-queue-method.md` traces 40 rows of 5,000 bytes. They
    form batches of 14, 14 and 12 rows. Under `strace -f`:
    - the queue makes a pipe and three semaphores in `/dev/shm`, whose names it unlinks at once;
    - the first `put` starts a feeder thread;
    - each 70,100-byte pickle passes through the 64 KiB pipe in two reads.

    It covers why the fork context matters (checked: the default context leaves `sem.mp-*` names and
    starts a resource tracker), why `join_thread()` is needed before `os._exit`, the `ResourceWarning`
    fix, and the eight seeded bugs.
68. **Send rows by descriptor, and run the transfer benchmark.** `by_descriptor(prefix)` completes the
    comparison:
    - the producer writes each pass into its own segment with `BlockWriter`;
    - it sends the segment's name and block descriptors through a socket pair;
    - the coordinator reads every block with `read_block` and deletes each segment once read.

    `python3 -m bench.transfer` runs both methods on 100 MiB (7 runs) and 500 MiB (3 runs),
    interleaved, inside `owned()`. It prints medians and spreads of wall time and of CPU time.

    Decision: one segment per 100 MiB pass, deleted by the consumer, as a reducer's coordinator would
    delete a map output it has read. Rejected: writing all passes before reading any, which would
    hold 500 MiB in `/dev/shm` and serialize the two processes completely.

    Verified: 38 tests pass with no `ResourceWarning`, and no segment is left. The new test sends three
    passes and checks the counts. All six seeded bugs are caught:
    - a segment not deleted;
    - one segment name for every pass;
    - the last block skipped;
    - either socket left open;
    - no end marker.
69. **Explain the descriptor method.** `explanations/027-descriptor-method.md` traces 40 rows of 5,000
    bytes sent twice by descriptor. Each pass makes blocks of 13, 13, 13 and 1 rows at offsets rounded
    up to 4,096. Under `strace -f`:
    - the producer writes the second pass while the coordinator maps and reads the first;
    - one `recvfrom` returns two frames;
    - each segment is unlinked once read.

    It covers the main block's transposes and interleaving, the benchmark's result (the queue wins
    3.4–3.5× on wall time at 100 MiB) and the six seeded bugs.
70. **Record the transfer benchmark.** `perf/015-transfer.md` measures milestone 2's comparison. Four
    runs; the two after a spinning `ssh-add` had heated the package ran 12–19% slower.
    - At 97.9 MiB the queue beats descriptors 3.4–3.6× on wall time (0.230–0.233 against
      0.785–0.821 s) and 2.4–2.5× on CPU; at 489.6 MiB, 2.0–2.1× and 2.4–2.5×.
    - Ideal from perf/000's C rows: 76.2 and 281.0 ms by descriptor, an estimated 45.6 and 228 ms
      as a stream. Practical, from prototypes in the same harness: 0.174 and 0.679 s through
      `/dev/shm`, 0.100 and 0.504 s through a socket.
    - Cause: about 190 ns a row of Python on each side, in `BlockWriter.write` and `read_block`. The
      kernel's share is about 18 ns a row.

    Decision: write each block as one list in marshal's format 2 (37.3 + 17.0 ns a row in C, and an
    exact size), take a whole list of records per `write` call, cut by summing lengths in C (20.0 ns
    a row), keep mapping, and cut the queue's lists the same way. Rejected:
    - pickle (59.8 ns to encode, sizes only bounded) and marshal's default format, which both track
      references;
    - a lengths-first layout (93.2 + 84.2 ns);
    - running totals for the cuts (42.4–57.9 ns, and about 87 MB in a list);
    - `pread`, which saves 15–19% of the consumer's CPU but not the brief's zero-copy mapping: the
      user's call.
71. **Retire the old block format's baselines.** `bench/shm.py` drops `one_loop` and `pread_block`, the
    fastest CPython found for records 009–011. They write and parse the format that the next commit
    replaces. The benchmark now times `BlockWriter` and `read_block` alone, and practical baselines for
    the new format come from probes, as in record 015. Two new tests check that:
    - the timed writer's blocks read back as every record;
    - `read_all` reads every block once, in order;
    - `life` deletes its segment even when the write fails.

    Decision: delete them before the format changes. Rejected:
    - rewriting them for the new format in the same commit, which would push it past 50 lines;
    - keeping them, which would make the suite fail once the format changes.

    Verified: 38 tests pass, and all four seeded bugs are caught.
72. **Explain the retired baselines.** `explanations/028-retired-baselines.md` traces `python3 -m bench.shm`
    at `ebd4160`. The writer took 394.1 and 398.5 ms (181 ns a row) and the reader 365.5 and 371.6 ms
    (168 ns a row): the old format's numbers just before it changes. It covers what the removed
    functions measured, why the helpers stay generic, the `fn=fn` idiom, the tests' recording reader
    and the four seeded bugs.
73. **Pack each block as one marshalled list.** `dagrun/shm.py` now writes each block as one
    `marshal.dumps(records, 2)` and reads it with one `marshal.loads` of the mapped window.
    - Format 2 puts a type byte and a 4-byte count before the list, and a type byte and a 4-byte
      length before each record: exactly 5 bytes more per record than its bytes.
    - `write(record)` keeps its interface: it gathers records in a list and adds up their size, and
      `flush` checks that the encoded block has exactly that size. A record whose encoding is not 5
      bytes plus its `len()`, such as a non-ASCII `str`, raises `TypeError`.

    Decision: switch the format but keep the per-record `write`, so that this commit measures the
    reader's gain alone (perf record 015's decision 1). Rejected:
    - switching the format and `write` together, which would push the commit past 50 lines;
    - pickle and marshal's default format, which track references (record 015).

    Verified: 39 tests pass, including one for the refused `str`. The packing test's sizes are
    recomputed for 5-byte prefixes, and its parser checks every type byte. All eight seeded bugs are
    caught, among them format 5 and a block cut one byte early. One seeded bug left a segment that the
    tool removed: when the consumer fails, `transfer()` returns without stopping its producer, which
    can create a segment after `owned()` has cleaned up. A later commit reaps the producer.
74. **Record the marshalled blocks.** `perf/016-marshal-blocks.md` compares `594c24b` with `ebd4160` in
    one process, on CPU 3:
    - reading is 5.53–5.54× faster: 369.9–373.8 ms became 66.9–67.5 ms, 31 ns a row, at 1.21–1.24×
      the `pread` practical and 3.5–3.6× the C ideal;
    - writing is 1.34× faster, 299.1–300.4 ms, but 2.6× the 116 ms of writing whole lists, since
      `write` still runs 30 bytecode instructions per row.

    The transfer benchmark's descriptor method fell to 0.365–0.379 s at 97.9 MiB, 2.1–2.2× faster.
    The queue still wins: 1.57–1.61× on wall time and 1.10–1.14× on CPU.
75. **Explain the marshalled blocks.** `explanations/029-marshal-blocks.md` traces three log rows into
    one block of exactly the 113 bytes the writer predicted, read byte by byte. It also traces:
    - three 30,000-byte rows split at 60,015 bytes, the next block at offset 61,440;
    - a `str` refused because marshal writes `é` as 2 bytes.

    It covers format 2 against the default format's reference flags, the buffer protocol that lets
    `marshal.loads` read the mapping in place, the tests' independent format check and the eight
    seeded bugs.
76. **Cut a list of records into blocks.** `dagrun/shm.py` gains `cuts(records)`. It yields
    `(start, end, length)` for consecutive slices, each the most records that one block holds, with
    the exact size marshal will give them.
    - Each slice starts from a guess: as many records as the last slice held. One
      `sum(map(len, ...))` sizes the guess in C.
    - Python then steps one record at a time: forward while the next record fits, back while the
      slice is too long. On rows of similar size, that is about one step per block, not one per row.

    Decision: guess and step, the fastest of the five ways to cut that record 015 measured, at 20.0 ns
    a row. It lands ahead of the writer that will use it, so that each commit stays near 80 lines.
    Rejected:
    - a Python loop over every row, at 62.5 ns a row;
    - cumulative sums searched with `bisect`, at 42.4 ns a row and about 87 MB of ints for 2 million
      rows (an estimate);
    - `itertools.accumulate` and an `array('q')` of sums, at 53.1 and 57.9 ns a row.

    Verified: 41 tests pass. One runs 34,063 records whose sizes change abruptly. Its slices must:
    - cover every record once, in order;
    - each have marshal's exact size;
    - each be full;
    - stay within a block unless they hold a single longer record.

    Another test counts lookups: 2,533 for 20,000 records. All nine seeded bugs are caught. One makes
    the cut never end. Its first run filled /dev/shm with 3.1 GB of empty blocks, so the test now
    stops after one slice per record, plus one, using `islice`.
77. **Record the cuts.** `perf/017-cuts.md` times `cuts` on the 2,176,388 log rows, on CPU 3:
    - 43.6–45.0 ms, 20.0–20.7 ns a row, 3.0–3.1× faster than a loop over every row;
    - 1.61–1.73× the practical, one `sum(map(len, rows))` at 25.9–27.1 ms;
    - 3.8–3.9× the ideal of reading every row from DRAM once, 11.5 ms (an estimate).

    Stepping looks up 3.5 records a block and costs 0.8–2.3 ms. The slice made for each block costs
    15.6–17.3 ms: it adds to and subtracts from each row's reference count.
78. **Explain the cuts.** `explanations/030-cuts.md` traces `cuts` through 13 records, with every
    single lookup printed. The trace takes it down every path:
    - a first block grown from one record;
    - a guess that stands;
    - a guess shrunk;
    - a record longer than a block;
    - the end of the list.

    It covers:
    - generators;
    - `and` short-circuiting the index;
    - why `start, count = end, end - start` uses the old `start`, shown in the bytecode;
    - why full slices make the fewest blocks.

    It also measures where guessing loses (`work/cuts_worst_b3f5872.py`). With blocks alternating
    between 2 and about 13,000 records, `cuts` looks up 2.5 records per record and takes 135 ns a
    record. That is 2.2× slower than a loop over every row, where log rows run 3.0–3.1× faster.
79. **Write whole lists of records.** `BlockWriter.write(records)` now takes a list.
    - It cuts the list with `cuts` and writes each slice with one `marshal.dumps` and one `pwrite`.
      The writing goes through the new `put(block, length)`, which keeps the size check.
    - Each call ends its last block. With nothing pending, `flush` is gone, and `close` only closes
      the descriptor.
    - The callers pass whole lists:
      - `bench/transfer.py`'s producer, each pass's rows;
      - `bench/shm.py`, its 100 MiB of rows;
      - the capped reader's test, its 32 MiB record and its small one in two calls, which keeps them
        in two blocks.

    Decision: a whole-list `write` that keeps nothing between calls (record 015, decision 2). A map
    task writes each reduce partition's records at its end (DESIGN.md, step 4). Each reducer maps only
    its own blocks, so a call that ends its blocks keeps partitions apart. Rejected:
    - keeping `write(record)` as well, which leaves two ways to fill a block and a `close` that writes;
    - carrying a part-filled block into the next call, which would mix two partitions in one block.

    Verified: 42 tests pass. A new test checks that:
    - each call starts a new block;
    - an empty list writes none;
    - `close` frees the descriptor.

    The refused `str` now raises from `write` and leaves no block. Seven of eight seeded bugs are
    caught. The survivor removes the check for a short `pwrite`, which no test provokes. On tmpfs a
    write comes up short only when `/dev/shm` fills during it. A later commit can patch `os.pwrite` to
    test it.
80. **Record the whole-list writer.** `perf/018-whole-lists.md` measures `9ac3414`.
    - Writing takes 110.8–111.9 ms, 2.62–2.64× faster than `b3f5872`'s writer in the same process.
      That is the practical, since slicing each block once gains nothing, and 2.16–2.19× the C ideal.
    - The 51 ns a row splits into `cuts` 20, the second slice 2, `marshal.dumps` 15 and the kernel 14.
    - Against `ebd4160` in one process, writing is 3.5–3.6× faster and reading 5.7–5.8×. These
      replace the résumé's 239 → 175 ns a row.
    - The descriptor transfer now takes 0.180 s at 97.9 MiB and 0.616–0.621 s at 489.6 MiB, at 1.06×
      and 1.01× the `pread` prototype. It beats the committed queue: 1.28–1.29× and 1.96–2.01× on wall
      time, and 1.80–1.85× on CPU.
    - Against a queue cut the same way, the 97.9 MiB wall times tie, so `bench/transfer.py`'s queue
      gets those cuts before milestone 2's result is recorded.

    The README's benchmark list now describes `bench.shm` as it has been since commit 71, and adds
    `bench.transfer`.
81. **Explain the whole-list writer.** `explanations/031-whole-lists.md` traces one call of 10,004 rows
    and a second call of one row under `strace`.
    - The first call makes four `pwrite64`s, one per block, at page-aligned offsets. Their first bytes
      decode as marshal's list counts.
    - The second call starts its own block, though the last one had room. That is the rule DESIGN.md's
      reduce partitions need.
    - `close` makes one `close(3)` and writes nothing.

    It covers why a `TypeError` leaves earlier blocks written, `O_CLOEXEC` from PEP 446, and the one
    seeded bug that survives, a short `pwrite`. It also adds the README row for commit 78, which
    commit 79 left out.
82. **Reap the producer when the consumer fails.** `bench/transfer.py`'s `transfer()` now runs
    everything after the fork in one `try`.
    - Any exception, `SystemExit` and `KeyboardInterrupt` included, first kills the producer with
      SIGKILL.
    - `finally` always reaps it and closes the control socket.

    Decision: kill, then reap. Rejected:
    - only reaping, which waits as long as the producer runs: forever for a queue producer blocked
      on a full pipe;
    - SIGTERM, which needs the producer's cooperation. Its Python handler runs only when the
      producer's main thread returns to the interpreter.

    Verified: 43 tests pass. A new test has a consumer fail with `SystemExit(143)`, as `owned()`'s
    SIGTERM handler would make it. Its producer ignores SIGTERM and sleeps 5 s before it would write
    a segment. `transfer()` must raise within 2 s with the producer already reaped. All six seeded
    bugs are caught: no kill, no reap, no close, a swallowed exception, `except Exception` and
    SIGTERM.
83. **Explain the producer's reaping.** `explanations/032-reap-the-producer.md` runs one scenario
    through `9cd33fd`'s `transfer()` and the new one: a consumer that fails while its producer still
    has a segment to write.
    - The old version raised in 1 ms with the producer running, and 1.5 s later its segment was
      left in `/dev/shm`.
    - The new one kills and reaps first, as `strace -f` shows, and leaves nothing.

    It covers `BaseException`, SIGKILL against SIGTERM, zombies and why the kill cannot reach a
    reused PID, and the test's `reap` helper. It notes that the worker pool's `close` waits for a
    stuck task, a trap for milestone 3.
84. **Cut the queue's lists like the blocks.** `bench/transfer.py`'s queue producer now puts
    `rows[start:end]` for each slice of `cuts`, in place of `batches()`, a Python loop over every
    row. The two methods now carry the same lists. `batches()` and its test go, and a third blank
    line before `by_descriptor` with them.

    Decision: the same cuts on both sides, so that milestone 2's comparison measures the transport
    and not the batching (records 015 and 018). Rejected: keeping `batches()`, which costs the queue
    51 ns a row (record 015) that the descriptor method no longer pays.

    Verified: 42 tests pass. Three of four seeded bugs are caught by the queue test, which counts
    every row of every pass: a row too many, a row a list, the last list dropped. Putting each pass
    as one list survives. It delivers every row, and only the benchmark shows the change of batch
    size. The cut's own boundaries are `cuts`' tests.
85. **Record milestone 2's transfer comparison.** `perf/019-transfer-comparison.md` runs
    `bench.transfer` three times at `2d8b6a7`, with both methods carrying the same lists.

    | Size | Wall time | CPU |
    | --- | --- | --- |
    | 97.9 MiB | the same: 0.177–0.182 s by descriptor, 0.177–0.179 s by queue | 1.53–1.55× less |
    | 489.6 MiB | 1.51–1.56× faster: 0.605–0.626 s against 0.941–0.944 s | 1.51–1.53× less |

    - The descriptor method is 1.03–1.09× its `pread` prototype and 2.2–2.4× its C ideal.
    - The socket stream is still faster between two running processes, at 0.098 and 0.489 s. The
      record and DESIGN.md say why the shuffle keeps `/dev/shm`: map output must outlive its task,
      serve several reducers, bypass the coordinator and stay outside the workers' caps.

    Milestone 2 is done. DESIGN.md's step 4 now names the marshal format and gives each reduce
    partition blocks of its own. The résumé gains a bullet on the transport.
86. **Explain the queue's cuts.** `explanations/033-queue-cuts.md` sends 10,004 distinct rows through
    the queue method under `strace -f`. The trace shows:
    - three 32-byte writes as glibc's `sem_open` creates the queue's semaphores in `/dev/shm`;
    - the feeder thread writing each list as a 4-byte length and a pickle;
    - the end marker as one 8-byte write.

    It decodes the pickle opcode by opcode: 13 bytes for each 10-byte row, against marshal's 15. It
    covers `put` handing lists to the feeder thread, `join_thread`, and the CPU that `RUSAGE_SELF`
    counts across threads.
87. **Test the writer's short-write check.** A test replaces `os.pwrite` with `unittest.mock.patch` by a
    stub that reports 3 bytes written for a 13-byte block. `write` must raise `OSError` and record no
    block.

    Decision: a stub, since on tmpfs a write comes up short only when `/dev/shm` fills during it.
    Rejected: filling `/dev/shm` for real, which would take RAM from the whole host, or lowering
    `RLIMIT_FSIZE` in the test process, which would also limit every other file it writes.

    Verified: 43 tests pass. Both seeded bugs are caught: the check removed (the survivor of commit
    79), and the descriptor recorded before the write.
88. **Explain the short-write test.** `explanations/034-short-write-test.md` traces `write([b"abc"])`
    with the stub in place.
    - The 13-byte block passes the size check.
    - The stub, called with `(3, the block, 0)`, reports 3 bytes.
    - `put` raises before recording a descriptor, and the segment stays 0 bytes long.

    It covers patching where a name is looked up, and why a stub beats filling `/dev/shm` or lowering
    `RLIMIT_FSIZE`.
89. **Write and read sorted runs.** Milestone 3 begins with `dagrun/shuffle.py`, the brief's home for
    spilling and merging.
    - **`write_run(path, records)`** writes already-sorted records to a new file. Each block is the
      list format of `dagrun/shm.py` (cut by `cuts`, marshalled), compressed with zlib at level 1 and
      written after its 4-byte length.
    - **`read_run(path)`** yields the records back, decompressing one block at a time, so that
      `heapq.merge` can merge many runs under a worker's cap.

    Decision: per-block zlib, as the brief asks for compressed runs. Rejected:
    - `compression.zstd`, faster but only in Python 3.14+;
    - one zlib stream for the whole run, which gives up blocks that can be checked on their own.

    Verified: 47 tests pass. Four new tests check that:
    - a run reads back in order and compresses 4× or better;
    - reading 200,000 records peaks under 1 MiB;
    - a run is never overwritten, and an empty list makes an empty run;
    - a truncated run raises.

    All seven seeded bugs are caught.
90. **Record the runs' speed.** `perf/020-runs.md` times `write_run` and `read_run` on the 2,176,388 log
    rows, sorted, on CPU 3:
    - writing takes 665.4–669.9 ms (153–154 MB of rows a second), 1.31–1.33× the ideal of 502.2–506.1 ms
      (an estimate);
    - reading takes 261.9–263.7 ms, 1.29–1.30× the ideal of 203.0–203.3 ms (an estimate);
    - both are the practical. One `marshal` and one `zlib` call over the whole list is 1.15–1.16× slower
      to write and 1.35–1.36× slower to read.

    zlib is 71–74% of each. Sorting more than doubles the cost of framing the rows: 177.2–178.6 ms,
    against 79.7–80.4 ms in file order. Sorting leaves each row's object where it was made, and the
    same rows copied into new objects in sorted order frame in 80.6–81.2 ms again.

    Decision: keep zlib level 1. Rejected:
    - level 6: 2.7–2.8× slower to write, for runs 1.24× smaller;
    - no compression: 3.2× faster to write, but runs 5.7× larger, and the brief asks for compression;
    - zstd level 1: 1.7× faster to write and 1.9× to read, but Python 3.14+ only.

    Résumé: unchanged; the external sort's end-to-end result will carry a bullet.
91. **Explain the runs.** `explanations/035-runs.md` traces three log rows through `write_run` and
    `read_run`. It covers:
    - the run's bytes: the 4-byte length, zlib's `78 01` header and its Adler-32 trailer;
    - the system calls: `O_EXCL` from mode `"x"`, one `write` at close and one 128 KiB `read`, and why
      spill files skip `fsync`;
    - the generator's `with`, the `:=` operator and the bytecode of `yield from`;
    - what a reader holds: the parts add up to 356,600 of the 357,724 bytes measured.

    It also shows a gap. A run cut exactly at a block boundary reads as a shorter, valid run. The next
    code commit closes it.
92. **End each run with a zero length.**
    - `write_run` writes `END`, a zero length, after the last block. No block compresses to nothing, so
      a zero length cannot be a block.
    - `read_run` stops at `END`, and raises `EOFError` if the file ends before it.
    - Before, a run cut exactly at a block boundary read as a shorter run, without an error.

    Decision: a marker, so that a run checks itself wherever it is read. Rejected:
    - passing each run's size to the reader, which every caller would have to carry and check;
    - a count of blocks in a header, which `write_run` would have to seek back and fill in.

    Verified: 47 tests pass. The truncation test now cuts four ways:
    - inside the marker;
    - at the marker;
    - inside the last block;
    - at an inner block boundary.

    All five seeded bugs are caught, among them a reader that checks only for a clean end.
93. **Record the end marker's cost.** `perf/021-end-marker.md` runs `85c2fda` and `7fc65ac` interleaved
    on the 2,176,388 sorted log rows. No change is measurable:
    - writes are 0.993–1.006× the old, and reads 1.000–1.002×;
    - each new median lies inside the old range.

    The check alone costs 32.5–33.6 ns a block, 0.056–0.058 ms a run, which is 0.02% of a read. A first
    try drained at module level, which made both versions' reads about 12 ns a row slower. The record
    keeps that, and the script now drains inside a function.

    Résumé: unchanged.
94. **Explain the end marker.** `explanations/036-end-marker.md` traces the three-row run, now 101
    bytes with `00 00 00 00` at the end, and the test's four cuts:
    - inside and at the marker, which raise `EOFError`;
    - inside the last block, which raises `zlib.error`;
    - at an inner block boundary, which raises `EOFError`.

    It covers why no block can have length 0 (zlib's smallest output is 8 bytes), why `:=` needs its
    parentheses, and why the cuts must shrink the file in order. A run cut and then extended with zeros
    still reads as shorter, and the engine never grows a run.
95. **Hold records and spill them sorted.** `SpillBuffer(prefix, budget, bounds)` takes lists of records
    and charges each its length plus `OVERHEAD`, 56 bytes. Before a list would take the charge past 80%
    of the budget, it sorts what it holds. It cuts the sorted list at the range bounds with `bisect`,
    and writes one run per partition that has records. `finish` spills the rest and returns
    `(partition, path, size)` for every run.

    Decision: charge a fixed overhead, as DESIGN.md asks, so that spill points repeat exactly. It was
    measured for the log rows at 47.3 bytes of RSS beyond each row's payload, plus 8 for a partition's
    slice while spilling (`work/row_overhead_probe.py`). Rejected: reading RSS while running, which
    would move the spill points from run to run.

    Verified: 49 tests pass. All ten seeded bugs are caught.
96. **Record the spill buffer's speed.** `perf/022-spill-buffer.md` feeds `SpillBuffer` the 2,176,388
    log rows as 801 block-sized lists, with a 64 MiB budget and four range partitions. It makes five
    spills, 20 runs and 22,492,121 bytes.
    - It takes 1,585.1–1,586.8 ms. That is 1.006–1.008× the same spills written by hand, and 1.39× the
      ideal of 1,140.4–1,141.5 ms (an estimate built on C `qsort` and zlib's own time).
    - Sorting is 48%, zlib 34%.
    - CPython's `list.sort` is only 1.31–1.32× glibc's `qsort` on the same groups.

    Résumé: unchanged.
97. **Explain the spill buffer.** `explanations/037-spill-buffer.md` traces six one-byte records, held
    at 342 bytes against a limit of 838,860.
    - They are sorted, cut by `bisect_left` at `b"b"` and `b"d"`, and written as three runs.
    - A seventh record makes a fourth run: partition 1 gets a second one, and the empty partitions get
      none.

    It covers:
    - where the 56-byte overhead comes from;
    - why a fixed charge makes spill points repeat;
    - `+=` on a list, Timsort, `bisect_left` against `bisect_right`;
    - the budget arithmetic of the first test.
98. **Merge runs and write lines.**
    - `merge_runs(paths)` is `heapq.merge` over one `read_run` stream per path, as the brief asks. It
      holds one block of each run.
    - `write_lines(path, records)` writes a reduce task's output to a new file. It joins batches of 4,096
      records in C and writes each batch with one call.

    Decision: batches through `itertools.islice`, with `iter()` first so that a list is read once. Rejected:
    - a `write` per record, a Python call each time;
    - `itertools.batched`, which needs Python 3.12.

    Verified: 51 tests pass. Merging three runs of 101,000 records peaks at 1.31 MB traced, under the
    test's 2 MiB bound. All six seeded bugs are caught, among them a merge that sorts everything at once.
99. **Record the merge's speed.** `perf/023-merge.md` runs four reduce tasks over the 20 runs of record
    022. Each merges five runs and writes its part, and together they write the 104,857,557 sorted
    bytes.
    - `merge_runs` and `write_lines` take 732.1–741.9 ms.
    - That is 1.71× a block-wise merge in CPython, at 427.5–432.7 ms. In each round it cuts every held
      block at the smallest last record with `bisect_right` and merges the pieces with one `list.sort`.
    - It is 1.77–1.79× the ideal of 414.4–414.6 ms (an estimate built on zlib's measured time and a
      C merge).
    - `heapq.merge` itself is 52–53% of the time, 178–179 ns a row.

    Decision: keep `heapq.merge`, which the brief names. Replacing it with the block-wise merge is left
    to the user.

    Résumé: unchanged.
100. **Explain the merge.** `explanations/038-merge.md` follows `heapq.merge`'s own source through three
     runs, one of them empty.
     - The empty run gets no heap entry.
     - Equal records leave in path order, which the entry's `order` decides.
     - The last stream is handed out by `yield from next.__self__`.

     Its `strace` shows that no run opens until the first record is asked for, and that each run
     closes as it ends. A second trace shows `write_lines` writing batches over 128 KiB directly, with
     a 1-byte `write` for the newline between them.
101. **Sort's tasks.** `dagrun/sort.py` adds:
     - `sample_bounds`, which reads 4 KiB at 10,000 seeded random offsets and keeps the first whole line
       of each, then takes the quantiles as range bounds;
     - `map_task`, which splits each block of its byte range into lines and spills them with
       `SpillBuffer`;
     - `reduce_task`, which merges one partition's runs into a part file;
     - `run`, which calls a `(function, args)` task and adds the worker's pid and peak RSS.

     Decision: sample with `pread` at random offsets before the map stage. Rejected:
     - reading the whole input once more to sample it;
     - sampling inside the map tasks, which would have to buffer before knowing the bounds.

     Verified: 53 tests pass. Three map tasks and four reduce tasks, run in one process, sort 200,003
     lines into the same bytes as `sorted`, including two empty lines and a last line without a newline.
     Nine of ten seeded bugs are caught. The tenth removed a check that could never matter, so the
     check was deleted.
102. **Record the sort tasks' speed.** `perf/024-sort-tasks.md` runs the tasks in one process on CPU 3.
     - **`map_task`** reads and spills the first 100 MiB of the log under a 64 MiB budget in 1,743.0–
       1,743.3 ms. That is 1.008–1.018× the same work written by hand, and 1.50–1.51× the ideal (an
       estimate). Reading and splitting are 7% of it.
     - **The four `reduce_task`s** take 734.1–736.6 ms, as in record 023.
     - **`sample_bounds`** takes 13.7–15.6 ms, 1.16–1.18× sampling through `mmap`. That is 2 ms per job,
       not worth the change.
     - **The sampled bounds balance the four parts** to within 3.5% of their mean.

     Résumé: unchanged.
103. **Explain the sort's tasks.** `explanations/039-sort-tasks.md` traces eight lines:
     - sampling at offsets 20, 9, 25 and 3, and the median bound `cherry`;
     - two map tasks that keep an empty line and a last line without a newline;
     - two reduce tasks whose parts join into the bytes `LC_ALL=C gnusort` prints.

     It covers why `pread` samples and how they are biased, why lines are sorted without their newlines,
     and how functions travel to workers as pickled names. It also shows that a forked worker's
     `ru_maxrss` starts from its own pages, not its parent's 214,808 KiB peak.
104. **Run the external sort as a job.** `external_sort` in `dagrun/sort.py`:
     - creates `out` with `O_EXCL` and samples the bounds;
     - forks a pool with the cap, runs one map task per worker, then one reduce task per range;
     - appends the parts to `out` with `os.sendfile`;
     - returns the run count, the spilled bytes and each worker's peak RSS.

     **Cleanup.** The runs go in a temporary directory, by default beside `out`. The workers are reaped
     before it is removed. Any failure, Ctrl-C included, also removes `out`.

     **Decisions:**
     - Spill beside the output by default. Rejected: `/tmp`, which is tmpfs here, so the runs would sit
       in RAM.
     - Concatenate with `sendfile`. Rejected: `copy_file_range`, which fails with `EXDEV` from tmpfs to
       ext4 here; and reduce tasks writing into `out` at offsets, which needs each range's size
       beforehand.

     **Verified:** 55 tests pass. 16 of 18 seeded bugs are caught. The two survivors cannot show here:
     - the order of the runs, since equal whole lines are equal bytes;
     - `min` for `max` over a worker's peaks, since those only grow.

     The check of the budget against the cap comes next.
105. **Record the job's speed.** `perf/025-sort-job.md` sorts the 256 MiB log with four workers capped at
     128 MiB:
     - **Time:** 2,414.0 ms, matching GNU sort's bytes.
     - **Practical:** 0.99× the same tasks on `multiprocessing`'s pool.
     - **Ideal:** 2.16× the ideal (est.).
     - **Memory:** each worker peaks at 66 MiB RSS and 76 MiB of address space.
     - **The map stage is 68% of the time.** Four map tasks at once are each 1.41× slower than one
       alone, and the clock explains only 1.045× of that; the rest is the shared L3 and DRAM.

     Résumé: a bullet for the external sort.
106. **Explain the job.** `explanations/040-sort-job.md` traces eight lines through two workers. It covers:
     - the tasks sent and the results received;
     - the `sendfile` calls;
     - a failing job that leaves nothing behind;
     - the coordinator's system calls under `strace`: `O_EXCL`, the `0700` spill directory, `clone`,
       `prlimit64`, `wait4` before `sendfile`, and `unlinkat` through a descriptor.

     It explains the order of the cleanup, why `copy_file_range` was rejected, and each seeded bug.
107. **Check the budget against the cap.** `external_sort` refuses a budget larger than the cap less the
     coordinator's address space, before it creates anything. Each forked worker starts with that
     address space. `vm_size` moves from `tests/test_workers.py` to `dagrun/workers.py` for this.

     Rejected:
     - checking in each worker against `getrlimit`, which fails only after forking;
     - a fixed allowance for the baseline, which would drift as the coordinator imports more.

     Verified: 56 tests pass, and all 7 seeded bugs are caught.
108. **Record the budget check's cost.** `perf/026-budget-check.md`:
     - **Cost:** `vm_size()` takes 15.82 µs, 5.6× a raw read of `/proc/self/statm`. That is 0.0007% of a
       job, so it stays.
     - **Every budget the check allows runs under the 128 MiB cap.** At the largest, 99.2 MiB, workers
       peaked at 108.3–109.3 MiB of address space.
     - **The charge per row tracks a worker's peak within 5%,** and larger budgets were 1–4% slower than
       64 MiB.

     Résumé: the sort bullet gains the check.
109. **Explain the budget check.** `explanations/041-budget-check.md` covers:
     - the address-space figures the kernel reports, and that a forked child starts with its parent's
       28,131,328 bytes;
     - a refusal one byte past the limit, with nothing made;
     - a run exactly at the limit, with every worker capped.

     It also covers why the check is necessary but not sufficient, and the mutation-tool bug found
     while seeding it. It corrects record 026: `VmSize` is the status file's 19th line, not its 18th.
110. **Benchmark milestone 3's sort.** `bench/sort.py`:
     - makes the seeded log, 2 GiB unless given a size in MiB;
     - three times, sorts it with GNU sort, with a 256 MiB buffer, four threads and temporary files
       under `work/`, then with `external_sort` on four workers capped at 128 MiB;
     - compares their outputs' SHA-256s and prints wall time, peak RSS per worker, runs and spilled
       bytes.

     Decision: hash each output and delete it. Rejected: keeping a reference file and comparing with
     `cmp`. The input, the output and the reference would be three 2 GiB files against 5.4 GiB of
     free memory, so the input would fall out of the page cache between runs.

     Verified: on a 64 MiB log, all three outputs matched GNU sort's.
111. **Record milestone 3's sort check.** `perf/027-milestone-3-sort.md` sorts the 2 GiB log, 44,580,000
     lines, with four workers capped at 128 MiB.
     - **Time:** 25.26–25.42 s in `bench.sort`, against 22.72–26.46 s for GNU sort with a 256 MiB buffer.
     - **Output:** byte-identical every time.
     - **Memory and spills:** each worker peaks at 66.0–66.6 MiB, as at 256 MiB; 352 runs,
       459,531,546 bytes.
     - **Against the baselines:** 0.96–1.00× the same tasks on `multiprocessing`, and 2.5–2.9× the
       ideal (est.).
     - **What scales badly:** the reduce stage costs 1.6× more per row than at 256 MiB, merging 88 runs
       instead of 12. The concatenation slows to 1.0 GB/s under writeback.

     Two improvements that depart from DESIGN.md are left to the user. Milestone 3 stays open for the
     combiner. Résumé: the sort bullet moves to 2 GiB.
112. **Explain the sort benchmark.** `explanations/042-sort-benchmark.md` traces a 64 MiB run. It covers:
     - why GNU sort gets `-S 256M -T work --parallel=4` and `LC_ALL=C`;
     - why outputs are hashed and deleted;
     - how `wait4` gives one child's usage where `RUSAGE_CHILDREN` gave the largest child's,
       309.9 MiB;
     - why a child's `ru_maxrss` keeps its parent's high-water mark across `exec`.
113. **Let runs hold pairs.** `cuts` and `write_run` take `size`, a record's marshalled length less
     `PREFIX`, defaulting to `len`. The combiner's runs will hold `(key, partial)` pairs, for which
     `len` is 2. Bytes records and `BlockWriter` are unchanged.

     Rejected: encoding pairs as bytes such as `key + b"\0" + digits`, which would make every reduce
     task parse numbers out of text.

     Verified: 57 tests pass, and all 4 seeded bugs are caught. A first test with pairs of one size
     never reached the shrinking loop, so its second half has longer keys.
114. **Record the cost of runs of pairs.** `perf/028-pair-runs.md`:
     - **Bytes are unchanged:** 667.1–675.7 ms, against 667.7–676.1 at `1cf9f59`.
     - **A million pairs take 185 ms,** 1.76× the ideal (est.). zlib is half of that.
     - **Precomputing sizes saved 1 ms of the write** and costs 8 bytes a pair. Bisecting prefix sums
       was 7–9% slower. The lambda stays.

     Résumé: unchanged.
115. **Explain runs of pairs.** `explanations/043-pair-runs.md` covers:
     - a two-pair run traced byte by byte through `cuts`, `marshal` and zlib;
     - why `size` may overestimate for runs but not for `BlockWriter`;
     - why the combiner's sums need their own `size`;
     - why the test needs pairs of two sizes to reach the shrinking loop.
116. **Fold partials by key.** `dagrun/combine.py`'s `CombineBuffer` folds `(key, value)` pairs into a
     dict with `operator.add`, `min` or `max`. `spill` writes the partials sorted by key, one run per
     `zlib.crc32(key) % partitions`. `bound` sizes a pair for `cuts`.

     Rejected: `hash()`, which differs between interpreters; and building every pair at once, which
     cost 75–78 bytes an entry at the spill, against 28–36 for one partition at a time.

     Verified: 59 tests pass and all 11 seeded bugs are caught. The memory charge comes next.
117. **Explain the combiner's fold.** `explanations/044-combine-buffer.md` traces three pairs into two
     runs. It covers:
     - why folds must be associative and commutative;
     - why `crc32` and not `hash()`, which gave 1, 2 and 1 in three interpreters;
     - why only one partition's tuples exist at a time;
     - why `bound` overestimates.

     Record 029 waits for a quiet host: calibre's conversions held 3.5 GB.
118. **Charge each combiner entry.** `CombineBuffer` takes a budget.
     - **A new key costs its length plus `ENTRY`,** 170 bytes. A fold costs nothing, since it only
       replaces a partial.
     - **A new key that would pass 80% of the budget spills the buffer first.**
     - **`ENTRY` was measured in fresh processes:** 100,000–2,000,000 keys peaked at 148.1–168.4 bytes
       beyond the key.

     Verified: 61 tests pass and all 9 seeded bugs are caught. Under `tracemalloc`, an 8 MiB buffer
     of 100,000 keys peaks at 5.68 MB.
119. **Explain the combiner's charge.** `explanations/045-combine-charge.md` traces a budget of two keys
     through a spill. It covers:
     - how `ENTRY` was measured, resetting `VmHWM` through `/proc/self/clear_refs`;
     - what an entry holds;
     - why the charge is fixed rather than read from `/proc`;
     - why folds charge nothing.
120. **Fold the runs on the reduce side.** `fold_runs(paths, fold)` merges sorted runs of pairs by key
     with `heapq.merge(key=...)`, which takes equal keys from earlier runs first, then folds each key's
     partials with `functools.reduce`. Folding in the order of `paths` keeps float sums the same
     between attempts.

     Rejected: merging whole pairs, which orders equal keys by value, not by run.

     Verified: 62 tests pass. 4 of 5 seeded bugs are caught; the fifth, `fold(b, a)`, is equivalent
     for commutative folds.
121. **Explain the reduce's fold.** `explanations/046-fold-runs.md` traces three runs through
     `heapq.merge`, `groupby` and `reduce`. It quotes how `heapq.merge` breaks ties between equal keys
     by run, and shows the order of the runs changing a float sum's last bit.
122. **Share the job's scaffolding.** `run_job(path, out, workers, map_task, reduce_task, partitions)`
     holds what `external_sort` did around its tasks: the budget check, the spill directory, the
     exclusive output, the pool, `sendfile` and the cleanup. `external_sort` samples its bounds and
     passes `functools.partial(map_task, bounds=bounds)`. Sampling now runs before the output is
     created; it only reads.

     Rejected: moving `run_job` to its own module, which would move 35 lines and change where the
     tests patch `run`.

     Verified: 62 tests pass unchanged, and all 5 seeded bugs in the new paths are caught.
123. **Explain the job runner.** `explanations/047-run-job.md` traces a two-worker sort through
     `run_job`. It covers:
     - how a `functools.partial` pickles, as references to `functools.partial` and
       `dagrun.sort.map_task`, where a lambda cannot;
     - what the earlier sampling changes;
     - why `run_job` stays in `sort.py`.
124. **Aggregate a field by key.** `dagrun/aggregate.py`'s
     `aggregate(path, out, workers, key, op, value)` runs SUM, COUNT, MIN or MAX of an integer field,
     grouped by another, on `run_job`.
     - **Map tasks** feed pairs lazily into a `CombineBuffer`, with 1 as the value for COUNT.
     - **Reduce tasks** write `fold_runs`' output as `key,value` lines, one hash partition per worker,
       each in key order.

     Rejected: sorting the output across partitions, which would need range bounds sampled over keys.

     Verified: 63 tests pass and all 7 seeded bugs are caught. Its test cycles 300 keys through a
     buffer that holds 200, so each job spills 51 runs.
125. **Explain the aggregate job.** `explanations/048-aggregate-job.md` traces six rows through two map
     tasks, their runs and two reduces. It covers:
     - why COUNT is a SUM of ones;
     - why the partitions are hashed rather than ranged;
     - the run fan-in to watch for.

     On the 64 MiB log, all 300 counts equal `gnusort | uniq -c`'s, from 16 runs of 7,064 bytes.
     Workers peaked at 13.6–14.3 MiB.
126. **Hold pairs without a combiner.** `PairBuffer` keeps every `(key, value)` pair as it arrives.
     - **It charges each pair its key's length plus `PAIR`,** 160 bytes, and spills before 80% of the
       budget.
     - **Each spill writes one run per crc32 partition,** stable-sorted by key, so equal keys keep the
       order they came in.
     - **`PAIR` was measured as `ENTRY` was:** 125.5–157.4 bytes at the spill's peak for 0.1–1 million
       pairs, with `VmSwap` at 0.

     Verified: 64 tests pass and all 7 seeded bugs are caught. Catching the last needed a 20,000-pair
     spill in the test.
127. **Explain the pair buffer.** `explanations/049-pair-buffer.md` traces five pairs through a spill. It
     covers:
     - what a held pair is made of, with CPython's shared small ints explaining COUNT's 28 bytes less;
     - why `clear()` comes before the sorts;
     - why a stable sort by key keeps each key's arrival order.
128. **Switch the combiner off.** `aggregate(..., combine=False)` gives map tasks a `PairBuffer` instead
     of a `CombineBuffer`. The reduce folds the same way either way. The job test runs all four ops both
     ways.
     - **A budget that holds all 300 keys but not 1,000 rows** must spill 9 runs with the combiner,
       one per map task and partition.
     - **Without it, the same budget spilled 27.**

     Verified: 65 tests pass, and both seeded bugs in the switch are caught.
129. **Explain the combiner switch.** `explanations/050-combine-switch.md` counts the 64 MiB log both
     ways:
     - **with the combiner:** 16 runs of 7,064 bytes, workers at 13.6–14.4 MiB;
     - **without it:** 32 runs of 377,737 bytes, workers at 51.4–52.9 MiB.

     The outputs are byte for byte the same. It also explains why the first test could not tell the
     buffers apart.
130. **Measure folding and spilling (record 029).** `e812b46`'s code was measured on a quiet CPU 3.
     - **Folding 2,176,388 log pairs of 300 keys:** 239.4 ms. That is 6.36× the C word count's rate
       (est.), and 1.26× a `try`/`except KeyError` fold.
     - **The `try` fold makes one hash probe fewer per fold,** but raising costs about 100 ns per new
       key. With 1,000,000 distinct keys it takes 1.70× as long as ours. It wins only while fewer than
       18% of pairs bring a new key.
     - **Spilling 1,000,000 keys:** 1,204 ms. That is 3.27× an ideal of zlib, crc32, a C sort and
       framing (est.), and 1.03× sorting all the keys once.

     Decision: keep the `in` test, which is never the slowest and stays within 1.26× of the fastest.
     Rejected: `try`/`except` (1.70× on new keys), and `dict.get` with a sentinel (7% faster on folds,
     12% slower on new keys).
131. **Benchmark the aggregate job.** `bench/aggregate.py` counts a log's rows per path three times. It
     runs `awk | gnusort | uniq -c`, then `aggregate` with and without the combiner, on four workers
     capped at 128 MiB.
     - **It records** each run's time, runs, spilled bytes and peak RSS per worker, and checks every
       count against `uniq -c`'s.
     - **`pipeline` reaps its children even when it fails:** each `Popen` is a context manager.

     Verified: 66 tests pass and all 5 seeded bugs are caught. The smallest-peak bug needed a stand-in
     sort that fills 64 MiB. On 64 MiB, all three rounds gave equal counts.
132. **Explain the aggregate benchmark.** `explanations/051-aggregate-benchmark.md` traces six rows
     through awk, gnusort and `uniq -c`, then the 64 MiB rounds.
     - **With the combiner, the job ran 3.6× as fast as the pipeline;** without it, 1.35× slower.
     - **A child started by `subprocess` reports at least its parent's peak RSS.** `vfork` lends it the
       parent's address space, and `exec` records that space's high-water mark. So `pipeline`'s peak
       has the bench process's peak, about 20 MiB, as a floor.
     - **Forked workers carry no such floor:** `fork` resets the copy's mark.
133. **Measure the combiner's charge (record 030).** `24a2ede` was measured against `e812b46`, in
     alternating processes on CPU 3.
     - **Folds:** the charge costs nothing measurable, 0.9–1.8 ns a pair, inside the spread.
     - **New keys:** each costs 88.8–95.2 ns more. That is 23 instructions, two `len` calls and three
       new ints.
     - **Memory:** with 2,000,000 distinct keys into budgets of 8–64 MiB, the peak stayed at
       79.1–81.7% of the budget.

     Decision: keep `self.held`. Rejected: locals for `held`, `limit` and `ENTRY`, which save about
     20 ns a new key, 1.5–2% of a key's cost with its spills.
134. **Measure folding sorted runs (record 031).** `fold_runs` at `f293509` was measured on 8 runs of
     2,000,000 pairs.
     - **Keys in two runs each:** 1,028–1,033 ms. **300 keys with about 6,667 pairs each:** 779 ms.
     - **`heapq.merge` is 41–60% of the time.**
     - **Folding with a Python loop is 1.22× faster on groups of two,** since it skips a `map` object
       and a `reduce` call per group, and equal on large groups.
     - **One dict is 1.57–1.86× faster,** but its memory grows with the keys.

     Decision: keep `reduce`. The aggregate job's reduces see few keys or large groups, where the two
     cost the same. The loop is the change for a job that reduces many distinct keys.
135. **Record milestone 3's combiner check (record 032).** `bench.aggregate` counted the 2 GiB log's
     rows per path in three rounds, and every count equalled `uniq -c`'s.
     - **With the combiner:** 4.68–5.41 s, 16 runs, 7,654 bytes spilled, workers at 15.4–16.4 MiB.
     - **Without it:** 26.56–28.80 s, 576 runs, 11,559,940 bytes, workers at 64.4–67.4 MiB.
     - **`awk | gnusort | uniq -c`:** 20.69–22.38 s.
     - **Four forked `Counter`s, the cheapest CPython count found:** 2.88–2.90 s against the job's
       4.36–4.44 s, 1.51–1.54× a round. Single-core, a map task costs 370 ns a row against 241.
     - **`502819f` and `f1c7d20`:** 4.46–4.57 and 4.50–4.59 s, equal.

     The log was mostly read from disk, since other programs kept MemAvailable near 2.0 GB.

     Milestone 3 is done, and the résumé gains a combiner bullet.
136. **Measure the sort as a general job (record 033).** `external_sort` on the 256 MiB log ran in
     alternating fresh processes. Five rounds each followed a `sync` and a 5 s rest.
     - **Medians:** 2,450.9 ms before `run_job` (`cc010d5`) and 2,468.1 ms after (`c0b7bf9`). The
       rounds differ by −80 to +49 ms, so no change can be told from noise.
     - **Identical results:** every run wrote 48 runs of 57,764,424 bytes, and every output had GNU
       sort's SHA-256.
137. **Measure the pair buffer (record 034).** `PairBuffer` at `4b9ff81` was measured on 2,176,388 log
     pairs.
     - **Holding:** 99.7 ns a pair, 1.21× a loop with locals and 9.0× the C floor (est.).
     - **Spilling all of them:** 705.8 ns a pair. That is 1.09× dealing through a dict of each key's
       partition, and 2.59× an ideal of zlib, crc32, a C sort and framing (est.).

     Decision: keep both. The pair buffer is the baseline the combiner is measured against, and either
     variant would complicate it without changing record 032.

     All perf records owed for milestone 3's commits are now written.
138. **Order a plan's operators.** Milestone 4 begins with `dagrun/dag.py`.
     - **A `Node` is one operator,** with its arguments and the nodes it reads.
     - **`order(sink)` walks the parents to find every node,** then has the standard library's
       `graphlib.TopologicalSorter` put each node after its parents.
     - **A cycle raises `ValueError`, naming the cycle,** such as
       `cycle: map#3 -> map#1 -> filter#2 -> map#3`. Each node is followed by one that reads it.

     Rejected: a hand-written depth-first search. `graphlib` does the same in the standard library,
     iteratively, with no recursion limit. Verified: 70 tests pass, and all 5 seeded bugs are caught.
139. **Measure ordering a plan (record 035).** `order` takes 12.40 µs for the reference job's seven
     operators and 8.75 ms for a 5,001-node chain, about 1.75 µs a node.
     - **Against hand-written orderings:** a depth-first search takes 1.76 µs for the seven, but it is
       quadratic on the chain. Kahn's algorithm takes 3.15 µs and 2.12 ms.
     - **Why `graphlib` costs more:** it makes an object per node and always searches for a cycle
       before ordering.

     Decision: keep `graphlib`. Ordering is 3 parts in a million of record 032's job, and `graphlib`
     names the cycle.
140. **Explain ordering a plan.** `explanations/052-plan-order.md` traces the diamond plan through the
     walk, `graphlib`'s counts and successor lists, and Kahn's rounds, then names a three-node cycle.
     It covers identity hashing, explicit stacks against the recursion limit, and `raise ... from None`.
141. **Build pipelines lazily.** `Dataset` adds a `Node` per method:
     - `read_csv(path, columns)` gives namedtuple rows of `str` fields;
     - `map`, `filter` and `sort_by` each add a node reading the last;
     - `collect()` runs the plan.

     **For now `collect` calls `run_local`.** It applies each operator to all of its input at once, in
     `order(sink)`. These are the reference results that the parallel runs must match. Decision:
     operators stay a dict of local functions, so each new operator adds one entry. Verified: 71 tests
     pass, and all 6 seeded bugs are caught, including one that ran each node eagerly.
142. **Measure the reference run (record 036).** `run_local` takes 404.5 ms for the reference pipeline over
     16 MiB, 348,218 rows: 2.82× the cheapest CPython found (143.2 ms) and 32.6× an estimated ideal.
     - **The cyclic collector takes 65.2 ms of it in 174 collections,** one per 2,000 namedtuple rows held.
       CPython 3.14.1 stopped tracking tuples of `str` and `int`, so the map's pairs and the sort's keys
       start none.
     - **`Row._make` saves 29 ns a row.**
     - **Sorting twice by `itemgetter` instead of once by a key function saves 52.2 ms** on that work.

     A first draft credited `Row._make` with 128 ns a row and the collector with 15% of reading. Both mixed
     two differences: the variants also inlined the user's functions, and runs started from different
     collector states. The record was redone with `gc.collect()` before each run and `gc.callbacks`.
143. **Explain building pipelines lazily.** `explanations/053-dataset.md` traces six rows through
     `read_csv`, `filter`, `map` and `sort_by`. It shows that nothing runs before `collect`, then each
     operator's output in `order`. It covers:
     - `classmethod`, the generated `namedtuple` class and `**args`;
     - dispatch through `LOCAL`, and `*` unpacking of the parents' outputs;
     - the six system calls behind `f.read()`;
     - why `run_local` is only an oracle: 160 MiB of memory for a 16 MiB file.
144. **Group and reduce by key.** `Dataset.group_by_key()` gives one `(key, [values])` record per key,
     with the values in the order they came. `reduce(fn)` folds each record's values from the left.
     - **`SUM` is `operator.add`.** A planner can recognize it as associative and commutative and fold it
       map-side, as DESIGN's reference job asks.
     - **The test rows now mix statuses and give each path a different error count,** so the filter and
       both parts of the sort key are exercised.

     Rejected: a separate grouped class that alone offers `reduce`. The planner can match
     `group_by_key` followed by `reduce` without it. Verified: 73 tests pass, and all 6 seeded bugs are
     caught.
145. **Measure grouping and reducing (record 037).** `run_local` runs DESIGN's reference job over the
     16 MiB slice in 322.2 ms: 3.03× the cheapest CPython found (`Counter` of `rsplit` paths, 106.2 ms)
     and 49.4× an estimated ideal.
     - **`group_by_key` and `reduce(SUM)` take 5.74 ms of it,** 1.8%. Reading still dominates.
     - **Folding pairs as they come in a Python loop is slower,** at 7.90 ms. So a combiner's gain is in
       memory and shuffle volume, as record 032 found, not in CPU time.
146. **Explain grouping and reducing.** `explanations/054-group-reduce.md` traces DESIGN's reference job
     on six rows, and a subtraction fold that prints each call. It covers:
     - `operator.add`, and why `SUM`'s associativity and commutativity allow a map-side combiner;
     - `defaultdict`'s missing keys, and dict insertion order;
     - `functools.reduce` as a left fold, and how the tests check it without repeating the code.
147. **Join two Datasets by key.** `a.join(b)` is an inner join of `(key, value)` records. It gives
     `(key, (a's value, b's value))` for every pair with equal keys, and drops keys found on one side only.
     - **Its node has two parents,** the first plan node with more than one.
     - **Locally, it is a hash join:** index `b`'s values by key, then walk `a`.
     - **A self-join works too.** `order` and `run_local` pass the same parent's output twice.

     Rejected: a sort-merge join. It would order both sides first, and DESIGN asks only that a join cut a
     stage. Verified: 75 tests pass, and all 5 seeded bugs are caught. The tests check against a
     nested-loop join and a self-join's n² pairs.
148. **Measure the join (record 038).** It is the first diamond plan: each error's `(path, ms)` joined with
     its path's request count, both branches reading one `read_csv` node.
     - **`run_local` takes 424.05 ms over 16 MiB,** 1.96× the cheapest CPython found and 37.5× an
       estimated ideal.
     - **The join alone takes 35.41 ms, 1.02× a plain dict lookup.**
     - **Nearly half of it is in collections.** A nested `(key, (v, w))` output tuple is tracked when it is
       created; a flat one of `str` and `int` is not.
149. **Explain the join.** `explanations/055-join.md` traces a join of six rows' errors with their slow
     requests, through the index and each probe, and a self-join whose node reads one parent twice. It
     covers:
     - hash, nested-loop and sort-merge joins;
     - two-clause comprehensions;
     - why `dict.get` keeps the index free of empty lists;
     - how `graphlib` counts a repeated parent.
150. **Write a Dataset to a CSV file.** `write(path)` runs the plan and writes each record as one line,
     through the standard `csv` module.
     - **Lines end in `\n`,** as `read_csv` splits them.
     - **A field holding a comma, quote or line break is quoted,** so `csv.reader` reads it back.
     - **The file is replaced, not appended to.**

     Every operator in DESIGN's reference job now has a local reference. Rejected:
     - joining fields with commas by hand, which corrupts a field that holds one;
     - writing to a temporary file and renaming it, which waits for the parallel writer and its crash
       recovery.

     Verified: 77 tests pass, and all 6 seeded bugs are caught. A first run let an appending writer
     survive, so the test now starts from a longer, stale file. (This entry first said 7, counting the
     appending writer once per run; corrected in entry 152.)
151. **Measure writing (record 039).** `write`'s own lines put 99,375 sorted records, 1.86 MB, into a file
     in 45.02 ms: 1.76× the cheapest CPython found (one `write` of joined f-strings, 25.52 ms) and 33.3×
     an estimated ideal.
     - **The kernel takes under 0.4 ms.** Formatting takes about 22 ms.
     - **Half of the formatting is memory access.** Sorted records visit their `str`s scattered across
       the heap: 221.5 ns a record, against 126.2 in file order.
     - **`csv.writer` adds about 196 ns a record,** mostly by calling `write` once per line. That is the
       price of quoting, which the practical lacks.
152. **Explain writing.** `explanations/056-write.md` traces DESIGN's reference job on six rows to the
     bytes it writes and the system calls behind them. It covers:
     - the `csv` module's quoting rules;
     - `open`'s flags, umask and buffering: 16 `write` calls for 99,375 lines;
     - why a failed plan leaves the file truncated.

     It also corrects entry 150's seeded-bug count to 6.
153. **Cut a plan into stages.** `stages(sink)` starts a stage at each source and each `group_by_key`,
     `join` and `sort_by`, and fuses the narrow nodes after it into the same stage. Each stage records the
     stages it reads, and how its output is shuffled for its reader: by key hash, by a `sort_by`'s
     ranges, or not at all.
     - **DESIGN's reference job gives three stages.**
     - **A node read through two shuffles is computed once for each,** as Spark does.

     Rejected: keeping a shared node's output between stages, which would need storage the engine does
     not have. Verified: 80 tests pass, and all 8 seeded bugs are caught; a first version of one bug was
     the same as the code.
154. **Measure cutting into stages (record 040).** `stages` cuts DESIGN's reference job in 16.36 µs. 11.02 µs
     of that is `order`'s `graphlib`, and the total is 3.05× a hand-written cutter.
     - **The narrow walk's `insert(0, ...)` is quadratic.** On chains of 5,001 and 20,001 nodes, the walks
       take 2.1 and 33.9 ms; 4× the nodes cost 16.1× the time.
     - Decision: fix it by appending and reversing once, in its own commit.
155. **Explain cutting into stages.** `explanations/057-stages.md` replays `stages` with a print at each
     step, on DESIGN's reference job, a node read through two shuffles, and a self-join. It covers:
     - narrow against wide operators, and why a shuffle comes before a wide one;
     - memoizing by `(tail, shuffle)`, and post-order as a topological order of stages;
     - why a shared node is computed twice;
     - the recursion limit a chain of about a thousand wide nodes would reach.
156. **Print a plan.** `describe(stages)` gives one line per stage: its operators, the stages it reads,
     and its shuffle. `Dataset.explain()` returns that for its own plan. DESIGN's reference job prints:

     ```
     stage 1: read_csv -> filter -> map, hash shuffle
     stage 2: group_by_key -> reduce, reads stage 1, range shuffle
     stage 3: sort_by, reads stage 2
     ```

     That is milestone 4's first check: three stages. Verified: 80 tests pass, and all 5 seeded bugs are
     caught.
157. **Mark milestone 4 in progress.** The milestone table lists the two checks that pass: a cycle is
     rejected and named (commit 138), and the reference job prints three stages (commit 156). It also
     lists what remains.
158. **Measure printing a plan (record 041).** `describe` prints the reference job's three stages in
     3.22 µs, 1.88× a hand-written formatter. Its per-stage dict literal, `__repr__` call and generator
     expressions explain the difference. `explain` takes 22.38 µs, most of it planning. No change: a plan is
     printed once.
159. **Explain printing a plan.** `explanations/058-describe.md` traces `describe`'s per-stage values on
     DESIGN's reference job and a five-stage plan. It covers:
     - identity-hashed stages as dict keys, and `" and ".join`;
     - a dict literal as a lookup table with `get`'s default;
     - `!r` and conditional expressions inside f-strings.
160. **Walk a narrow chain in linear time.** `stages` now appends each parent as it walks back from a
     tail, and reverses the list once. Before, it inserted each at the front, so a chain of n nodes moved
     n²/2 pointers (record 040). A new test checks that a 5,000-node chain is one stage in running order.
     Its speed is checked by the next perf record, since a timing test would be flaky. Verified: 81 tests
     pass, and both seeded bugs are caught: no reverse, and reversing twice.
161. **Measure the linear walk (record 042).** Record 040's probe ran on the old and new code in turn,
     twice each.
     - **`stages` on a 20,001-node chain fell from 70.5–71.0 ms to 37.9 ms,** 1.87×. That is about
       `order` alone; the walk is left at about 66 ns a node.
     - **The reference job is unchanged,** at 16.1–16.4 µs.
162. **Explain the linear walk.** `explanations/059-linear-walk.md` traces both walks on a four-node chain,
     counting the pointers `insert(0, …)` moves. It covers:
     - a CPython list's pointer array, `memmove` on insert, and amortized `append` from its spare room;
     - in-place `reverse`;
     - why the speed is checked by a perf record rather than a test.
163. **Fuse a stage's narrow operators.** `fuse(stage)` returns one function from a stage's input to its
     output. For a `read_csv` stage the input is the file's lines; for any other stage it is its wide
     node's output. The function chains the builtin `map` and `filter` and a generator for `reduce`, so
     each record passes through every narrow node before the next is read.
     - **Decision: lazy iterators.** Per-operator lists, as `run_local` builds, would hold a whole
       partition between operators. A generated function compiled from the plan was rejected: it saves
       little over C iterators and is harder to read.
     - **Verified:** 82 tests pass. A new test checks both stages of a fold-by-subtraction job against
       `run_local`, and that the first record comes out after reading 3 lines. All 7 seeded bugs are
       caught.
164. **Measure a fused stage (record 043).** On the 16 MiB slice, the reference job's fused first stage
     takes 198.20 ms. That is against 321.92 ms for `run_local` and 292.06 ms for the same steps as lists.
     It runs no collections, against 174 (66.67 ms) for the lists, since each `Row` is freed before the next
     is made. Its peak is the read's own 48.2 MiB, against 149.1 MiB.
     - **Gaps:** 41.4× an ideal of 4.79 ms (estimated), and 1.88× a comprehension that builds no `Row`s.
     - **A hand-written generator** would gain only 5.1 ms.
     - **Looking up `head.args["row"]._make` once instead of per row** would save 15.3 ms. That is
       recorded as the next commit.
165. **Explain fusing.** `explanations/060-fuse.md` traces the reference job's first stage on the 6-row
     sample, printing each line read and each call of the user's functions. It covers:
     - lazy `map` and `filter`, and the iterator chain;
     - why `records = (… for line in records …)` is not self-referential;
     - closures, and building with `node.args["fn"]` in the loop to avoid late binding;
     - the parse's bytecode, plain and specialized, where `LOAD_ATTR _make` stays generic and builds a
       bound method per row;
     - why the fused stage runs no collections.

     Résumé bullets are unchanged: fusion enters one when the parallel executor runs it end to end.
166. **Look `_make` up once per partition.** A fused `read_csv` stage now binds `Row._make` before its
     parse generator, instead of looking up `head.args["row"]._make` for every line.
     - **Why:** each lookup ran four instructions, and the classmethod's `__get__` built a new bound method
       that the specializing interpreter could not avoid (explanation 060). Record 043 measured the
       saving at 43.8 ns a row.
     - **Rejected:** wrapping `_make` in C iterators only, `map(make, map(str.split, filter(None, lines),
       repeat(",")))`, gains 0.8 ms more and is harder to read.
     - **Verified:** 82 tests pass, and both seeded bugs are caught: calling `Row` with a list, and making
       plain tuples. Speed is checked by the next perf record.
167. **Measure looking `_make` up once (record 044).** Record 043's probes ran on the old and new code in
     turn, twice each.
     - **The parse lost 15.16 and 14.78 ms,** 42–44 ns a row, as record 043 predicted.
     - **The fused first stage fell from 199.89–201.49 ms to 183.34–185.84 ms.** That is 38.3–38.8× the
       estimated ideal and 1.73–1.75× the practical.
     - **What is left is making `Row`s and calling the user's functions.**
168. **Explain looking `_make` up once.** `explanations/061-make-once.md` traces the 6-row sample through a
     `read_csv` stage. The generator's one free variable, `make`, is the same bound method after every row.
     It compares the parse loop's bytecode with explanation 060's, and covers:
     - classmethods as descriptors whose `__get__` builds a bound method;
     - cells and `LOAD_DEREF`;
     - why the specializing interpreter left the old lookup generic.

     Résumé bullets are unchanged.
169. **Place keys in hash partitions the same way in every process.** `place(key, partitions)` is
     `crc32(str(key).encode()) % partitions`. It is the first piece of running a plan's stages on workers:
     every map task must send a key to the same reduce partition.
     - **Rejected: `hash()`.** It gives the same result in forked workers, but changes with the
       interpreter's seed. A rerun after a crash, or milestone 5's comparison with a clean run, could then
       put keys in other partitions, and so in another output order.
     - **Rejected: `repr()`.** It is just as canonical, but copies a `str` key with quotes: 181.0 ns
       against 127.7 for a 14-character key.
     - **Verified:** 83 tests pass. Two fresh interpreters with different seeds place 25 keys the same,
       over all four partitions, while their `hash()`es differ. All 3 seeded bugs are caught: `hash()`,
       one partition, and `id()`.
170. **Measure placing keys (record 045).** On the reference job's 99,375 error paths, `place` takes
     146.3 ns a key.
     - **Against the practical:** 1.35× an inline `crc32(k.encode()) % 4`; the difference is the call
       and `str()`.
     - **Against the ideal:** 18.4× an estimated 7.9 ns a key in C, from `crc32`'s measured 4.50 GB/s.
     - `int` keys cost 183.4 ns, since `str()` builds a string.
     - **Decision: keep the function.** It costs 14.5 ms against the fused stage's 183 ms.
171. **Explain placing keys.** `explanations/062-place.md` traces eight keys through `str()`, UTF-8, `crc32`
     and `% 4`, with `hash()` under two seeds beside them. `/api/orders` lands in partition 2, as in
     DESIGN. It covers:
     - hash randomization (SipHash-1-3 keyed per interpreter, numbers exempt), and why forked workers agree
       but separate runs do not;
     - `str()` against `repr()`;
     - the one-type limit (`1`, `1.0` and `True`);
     - `subprocess.run` with an environment, and `ast.literal_eval`.
172. **Spill a stage's pairs by hash partition.** `ShuffleBuffer(prefix, budget, partitions)` holds a
     task's `(key, value)` pairs. Past 80% of its budget it writes one run per partition, sorted stably by
     key, so equal keys keep the order they came in.
     - **The charge:** each pair costs `getsizeof(key) + getsizeof(value) + 96`. The 96 covers the pair
       and its list slots.
     - **Blocks:** each run's blocks are cut by its first pair's marshalled size.
     - **Rejected: generalizing `PairBuffer`.** It hashes `bytes` keys inline and charges `len(key)`, and
       the aggregate job's measured no-combiner path depends on both.
     - **Verified:** 85 tests pass. 100,000 pairs under an 8 MiB budget peak at 6.18 MiB, and every full
       block is within one pair of 64 KiB. All 8 seeded bugs are caught.
173. **Measure the shuffle buffer (record 046).** The reference job's 99,375 map output pairs, spilled into
     4 partitions, take 73.07 ms.
     - **Against the practical:** 1.76× an inline partition, sort and `write_run` that writes the same runs.
     - **Against the ideal:** 7.1× an estimated 10.3 ms.
     - **The gap is mostly the per-pair charge:** `extend` alone takes 24.81 ms, 250 ns a pair.
     - **The sorted runs compress 95×.**
     - **Decision:** charge pairs in batches of 1,024 with C-level sums, as `SpillBuffer` does.
174. **Explain the shuffle buffer.** `explanations/063-shuffle-buffer.md` traces six pairs through a budget
     that holds four, showing each charge, the spill the fifth causes, and the five runs. It covers:
     - `HELD`'s 96 bytes, including 3.14's 64-byte pair: tuples now cache their hash, gh-131525;
     - shallow `getsizeof`, and `tracemalloc` counting requested bytes;
     - `defaultdict`, the stable sort by `itemgetter(0)`, and the block-size guess;
     - why records that cross a shuffle must be marshallable.
175. **Charge a shuffle buffer's pairs in batches.** `ShuffleBuffer.extend` now takes up to 1,024 pairs at a
     time from its iterator. It charges each batch with C-level sums of `getsizeof` over `map(KEY, …)`
     and `map(VALUE, …)`, tests the limit once per batch, and adds the batch with one `+=`.
     - **The trade:** a batch can carry the buffer past its limit by one batch's charge, about 180 KB for
       the reference job's pairs, inside the 20% the limit leaves free.
     - **Rejected: hoisting attributes into locals in the per-pair loop.** It would keep the bytecode for
       each pair that record 046 found to be the cost.
     - **Verified:** 86 tests pass. A new test checks that one call with 2,500 pairs spills at batch
       boundaries: 1,024, 1,024, then 452. All 6 seeded bugs are caught; a missing `iter()` makes `islice`
       restart on a list and hang, caught by the tool's timeout.
176. **Measure the batched charge (record 047).** Record 046's probe ran on the old and new code in turn,
     twice each.
     - **The buffer fell from 74.01–74.81 ms to 65.75–66.99 ms,** 1.45–1.51× the practical.
     - **`extend` fell from 247–255 ns a pair to 167–168.**
     - **The rest is `getsizeof` itself,** 152.8 ns for a pair's two calls, since each looks up
       `__sizeof__`. A charge sampled at every 128th pair would cost 2.7 ns.
     - **Decision:** keep charging every pair, since the charge is what keeps a worker under its cap.
177. **Explain the batched charge.** `explanations/064-batch-charge.md` traces one call with 2,500 pairs
     through a limit of 1,000. The first batch overshoots with nothing held; the next two spill first. It
     covers:
     - `iter()` and why `islice` restarts on a list;
     - the walrus loop, and `map` and `sum` doing the per-pair work in C;
     - `list +=` as `extend`;
     - the 38 bytecode instructions per pair that `dis` counts in the old loop.
178. **Sample a range shuffle's keys as runs spill.** `ShuffleBuffer` takes an optional `stride`. Each run
     then adds every stride-th key of its sorted pairs, from the first, to `sample`.
     - **How the range shuffle will work:** a `sort_by`'s parent stage spills `(sort key, record)` pairs
       to one partition. It returns the sample, and the driver picks range bounds from it. DESIGN's
       step 5 has each task report a seeded sample.
     - **Why stride-th keys of sorted runs:** each sampled key then stands for `stride` pairs, so the
       bounds split the pairs, not just the keys, evenly.
     - **Rejected: reservoir sampling with a seeded random generator.** It costs a random draw per pair,
       where slicing a sorted run costs nothing per pair.
     - **Verified:** 87 tests pass, and all 5 seeded bugs are caught.
179. **Measure the range sample (record 048).** The workload is 348,218 `(ms, path)` pairs in one partition.
     - **Cost:** a stride of 256 adds 0.37–0.66 ms to 193–230 ms, less than each case's spread between
       runs.
     - **Balance:** bounds at the sample's quarters split the pairs within 0.5% of even with 2 runs, and
       within 3.5% with 38. Each run's first sampled key is its smallest, which pulls the bounds low.
180. **Explain the range sample.** `explanations/065-range-sample.md` traces the test's two runs with a
     stride of 3, marking the sampled positions, and previews the bounds a driver would pick. It covers:
     - why a stage samples its own output, unlike the external sort, which sampled its input;
     - slices with a step, and why the sample comes after the sort;
     - equal keys never splitting;
     - reservoir sampling's 129 ns draw;
     - the lean toward each run's smallest key.
181. **Group and join a hash shuffle's runs.** Three functions read the runs of one partition.
     - **`merge_pairs(paths)`** is `heapq.merge` of the runs by key. It breaks ties by the order of
       `paths`, then of each run, so listing paths in task order, then spill order, keeps each key's
       values in the order they came.
     - **`group_runs(paths)`** groups the merge with `itertools.groupby`.
     - **`join_groups(left, right)`** is a merge-join of two such streams. It skips right keys below each
       left key, then pairs each left value with each right value, as `join_local` does.
     - **Rejected: a hash join per partition,** indexing one side in a dict as `join_local` does. It holds
       a whole side of a partition in memory. The merge holds a block per run and one key's values.
     - **Rejected: `iter(right)` in `join_groups`.** Callers pass generators, and `next()` on a list fails
       at once rather than silently.
     - **Verified:** 89 tests pass, and all 9 seeded bugs are caught, among them a skip loop that skips
       once (`if` for `while`) and a merge without its key.
182. **Measure grouping and joining (record 049).** The workload is the reference job's 99,375 error pairs
     from 4 map tasks into 4 partitions.
     - **Times:** `group_runs` takes 36.39–36.84 ms with 4 runs a partition and 55.71–57.57 ms with 24.
       `join_groups` takes 45.04–45.12 ms.
     - **Gaps:** 1.92–2.31× and 1.74–1.76× a stable block-wise merge by key, which is faster than sorting
       the partition in memory. The ideal is about 3.2–4.5 ms (estimates).
     - **`heapq.merge` is 203–438 ns of each pair,** in Python.
     - **The probe's first run held 348,218 row lists,** and each collection then cost 0.49 ms instead
       of 0.11.
     - **Decision:** none yet. The merge swap is the question already put to the user.
183. **Explain grouping and joining.** `explanations/066-group-join.md` traces two map tasks' runs through
     the merge, the groups and a join whose right side has a key the left lacks. Wrappers print each
     group as the join pulls it. It covers:
     - `heapq.merge`'s `[key, order, value, next]` entries and the tie rule they give;
     - `groupby`'s shared iterator;
     - the merge-join's skip loop;
     - why both sides need the same partition count;
     - why not a hash join.
184. **Read a key range of a range shuffle's runs.** `range_of(paths, low, high)` merges the runs and gives
     the values whose keys lie in `[low, high)`; `None` leaves an end open. A sort task will get one range
     between two bounds picked from the samples.
     - **How:** `dropwhile` skips the keys below `low`, and `takewhile` stops at the first key not below
       `high`.
     - **Why:** the ranges in order then concatenate into a stable sort, ties included, since equal keys
       never split.
     - **Accepted cost:** every range reads each run from its start. Four ranges read about 2.5 times the
       runs. Rejected for now: an index of each block's first key, which would let a reader seek to `low`.
       Record 050 measures what it would save.
     - **Also:** removed a third blank line before `merge_runs`.
     - **Verified:** 90 tests pass, and all 7 seeded bugs are caught. Among them is a truth test for an
       open end, which the split at key 0 catches.
185. **Measure the range reader (record 050), and correct record 049.**
     - **Times:** `range_of`'s 4 ranges take 323.08–325.67 ms over 348,218 pairs in 4 runs, and
       515.98–518.79 ms in 40. That is 2.44–2.55× a stable block-wise practical, and 15–19× the ideal
       (estimates).
     - **Each range merges the runs from their starts.** The 4 ranges merge 2.50 times the pairs, and
       the last range alone reads everything, so a sort stage cannot take less than a whole merge,
       however many workers share it.
     - **An index of each block's offset and last key would halve the practical with 4 runs.** It saves
       only 20–21% with 40 short runs, whose blocks at the bounds are read twice.
     - **Decision:** give each run that index, after its end marker, before milestone 6. Finish the
       executor first.
     - **A probe's own lists slowed what it timed.** Every collection walks a list held while timing,
       and the 348,218 input pairs doubled a read of the runs.
     - **Record 049's probe held its 99,375 pairs the same way.** Rerun without them, `group_runs` takes
       33.18–34.29 and 50.10–50.91 ms, 2.17–2.54× the practical, and the join 41.86–43.02 ms.
186. **Explain the range reader.** `explanations/067-range-reader.md` traces two map tasks' runs through two
     ranges split at a bound from their sample, and one range with both ends. A wrapped `read_run` prints
     each pair the merge pulls. It covers:
     - `dropwhile` and `takewhile`, and the pair `takewhile` loses;
     - closures, and `is not None` against truth;
     - half-open ranges, ties and empty ranges;
     - how an abandoned reader closes its files;
     - the read amplification that record 050 measured.
187. **Run one task of a stage.** This adds the module `dagrun/execute.py`.
     - **`stage_input(stage, task)`** gives the records a task reads.
       - A `read_csv` stage reads the lines of its byte range. It decodes each block from `read_blocks`
         and splits it, which is safe since every block ends a line.
       - A `group_by_key` stage reads `group_runs` of its partition's runs.
     - **`run_task`** runs the fused stage over that input. A stage that ends the plan returns its
       records; one that is hash-shuffled spills them through a `ShuffleBuffer` and returns its runs.
     - **Rejected: `read_lines`.** It gives bytes lines with their newlines, while `fuse` takes str lines
       without them, as `run_local` reads them.
     - **Verified:** 92 tests pass, and all 7 seeded bugs are caught.
       - Tasks over three ranges give `run_local`'s records in its order.
       - A task writes 27 runs over 3 partitions, and each partition's task folds `a − b − c` as
         `run_local` does.
188. **Measure the stage task (record 051).** The workload is the reference job's first two stages over
     the 16 MiB slice, run in this process.
     - **Map tasks:** 4 take 228.58–231.88 ms, 1.75–1.78× a hand-written task that writes the same
       runs. They are the fused stage, 162.62–163.87 ms, plus record 047's buffer.
     - **Reduce tasks:** 4 take 33.99–34.49 ms, 2.07–2.14× the block-wise practical.
     - **`run_task` adds nothing measurable.** Its gaps are making `Row`s, the charge and
       `heapq.merge`, each measured before.
     - **Also found:** `read_blocks`' 128 KiB blocks make the fused stage faster than reading the whole
       file: 163 ms against record 044's 184.
189. **Explain the stage task.** `explanations/068-stage-task.md` traces two map tasks over a six-row file
     into two partitions, and a reduce task per partition that folds `/a` to 7 − 5 − 2 = 0 as
     `run_local` does. It covers:
     - `*task` unpacking;
     - why decoding block by block is safe in UTF-8;
     - the trailing empty line;
     - `run_task`'s two outputs;
     - how prefixes keep tasks' runs apart;
     - a task's memory bound.
190. **Run a plan's stages in order, in this process.**
     - **`task_inputs`** gives each task its input.
       - A `read_csv` stage gets `split_ranges`' byte ranges.
       - A `group_by_key` stage gets, for each partition, the runs of every task of its parent stage, in
         task order and then spill order, so each key's values keep the order they came in.
     - **`run_stages`** runs each stage's tasks one at a time after its parents, and returns the last
       stage's records in task order.
     - **Decision:** run the tasks in this process first, so the driver's logic is tested before workers
       are added. The workers will call the same `run_task`.
     - **Verified:** 94 tests pass with 3 tasks and 4 partitions, the counts differing so that swapping
       them shows. All 8 seeded bugs are caught.
       - A one-stage plan matches `run_local` in order.
       - Groups, folds by `operator.sub` and the reference job's counts match it sorted.
191. **Measure running the stages (record 052).** The workload is the reference job's counts over the
     16 MiB slice.
     - **Time:** `run_stages`, in this process, takes 261.21–263.93 ms against `run_local`'s
       321.41–322.36. That is 1.84–1.87× the hand-written tasks and 12.7–12.8× the ideal (an estimate).
     - **Memory:** it allocates 3.52 MiB at its peak against `run_local`'s 149.23 MiB, as each task holds
       only a block, a batch and its buffer.
     - **The driver adds nothing measurable** to record 051's tasks.
     - **The résumé bullets wait** until the workers run the job end to end.
192. **Explain running the stages.** `explanations/069-run-stages.md` traces the six-row job through
     `run_stages`, with `task_inputs` and `run_task` wrapped to print each stage's inputs and each task's
     result. It covers:
     - why runs are gathered in task order, then spill order;
     - a dict keyed by `Stage` objects;
     - run prefixes;
     - the loop variable that outlives the loop and names the last stage;
     - what the driver holds in memory and on disk.
193. **Run join and sort stages.**
     - **A join task** reads partition q's runs from each of its two parents and merge-joins their
       groups.
     - **A sort task** reads one key range of its parent's runs with `range_of`. A stage that feeds a sort
       spills `(key, record)` pairs into one partition and samples every 256th key. Every shuffled task
       now returns `(runs, sample)`.
     - **`task_inputs` cuts a sort's ranges at equal steps through the parent's sorted sample.** An empty
       sample gives one open range.
     - **Rejected: removing repeated bounds.** Keys need not be hashable, and the empty ranges that
       repeated bounds give are correct.
     - **Verified:** 96 tests pass, and all 10 seeded bugs are caught.
       - The reference job, `sort_by` included, matches `run_local` in order.
       - So does a sort of 9,000 rows on 4 keys, whose ties keep the file's order.
       - So does a sort of nothing.
       - A join of 1,385 pairs matches it sorted.
194. **Measure join and sort stages (record 053).** Three jobs over the 16 MiB slice, in this process,
     each matching `run_local`.
     - **Sort:** 348,218 rows by `ms` take 1,051.77–1,080.51 ms, 1.34–1.37× a bounded hand-written sort,
       at a 54.21 MiB peak against `run_local`'s 157.15.
     - **Join:** the errors with each path's count take 837.39–843.41 ms, twice `run_local`. The counts'
       stage shuffles all 348,218 `(path, 1)` pairs, and the file is read once per source stage.
     - **Reference job:** 266.39–269.16 ms at 3.52 MiB, against `run_local`'s 314.57–319.23 ms at
       149.23 MiB.
     - **Decision:** move the tasks onto workers, then fold `reduce(SUM)` on the map side with
       `CombineBuffer`.
195. **Explain join and sort stages, and correct record 053.**
     - **The walkthrough,** `explanations/070-join-sort-stages.md`, traces a join of the six-row file's
       errors with each path's count, sorted by `ms`, through all five stages. It covers:
       - the sample and its bounds, with repeated bounds and an empty sample;
       - `part`, a closure;
       - a generator expression that evaluates its iterable at once;
       - comparing a `Node` with `"hash"`.
     - **A tie-order finding:** ties of a sort after a shuffle come by map partition, as DESIGN.md's
       merge rule makes them. `run_local` keeps its join's order instead. DESIGN.md now says so, and
       the tests compare exact order only where ties come straight from the file.
     - **Record 053 corrected.** Measured stage by stage (`work/peaks_probe_e8a59c0.py`):
       - the sort's 54.21 MiB peak is mostly its returned result, 51.45 MiB, not its map buffers, which
         peak at 19.21 MiB;
       - 172 of its 681 collections come from the map stage's tracked `(key, record)` pairs;
       - the timings are unchanged.
196. **Run each stage's tasks on forked workers.**
     - **`run_stages(..., workers, cap)`** forks a `Pool` once, before the first stage, and closes it however
       the job ends.
     - **Handler:** `work(plan, task)` is the handler. A task is `(stage number, input, prefix, budget,
       partitions)`, and the worker finds the stage in the plan it forked with.
     - **Rejected:**
       - pickling stages, since their lambdas cannot be pickled with the standard library;
       - a pool per stage, which would fork again at every stage for nothing.
     - **Limitation:** a job's last records must pickle. A namedtuple `Row` does not, since its class
       cannot be found by name.
     - **Verified:** 98 tests pass, and all 7 seeded bugs are caught.
       - Every job of `run_both` gives the same records on 2 workers as in this process.
       - A job whose records are pids sees both workers and never the test process.
       - A raised error and a task past its cap both stop the job as `TaskFailed`, after which no child is
         left to wait for.
197. **Measure the stages on workers (record 054).** The workload is the reference job, `sort_by`
     included, over the 64 MiB file's 1,400,000 rows, on CPUs 2–5.
     - **Speed:** four workers take 368.32–375.85 ms against 1,121.63–1,142.88 ms in this process, 3.0×.
       That is 1.60–1.62× hand-written tasks on a `multiprocessing` pool of 4, and 15.3–15.7× the
       4-core ideal (an estimate).
     - **Engine costs:** forking the pool and the 300-record sort stage take about 5 ms. Each task runs
       1.2–1.34× slower when four run at once: the clock costs 8% (a loop that touches no memory) and
       shared caches and memory the rest (streaming 16 MiB, 1.20×).
     - **Memory:** the coordinator stays within about 1 MiB of its 16.3 MiB start, and each worker
       peaks at 28.0–28.3 MiB.
     - **A pitfall found:** `ru_maxrss` survives `execve`, so the coordinator's peak is read from VmHWM.
     - **Résumé:** the bullets gain the DAG engine. Its 32 seeded bugs are 7 for `run_task`, 8 for the
       driver, 10 for join and sort and 7 for the workers. One of the workers' survived until the test of
       the workers' pids was added.
198. **Explain the stages on workers.** `explanations/071-stages-on-workers.md` traces the six-row job on
     2 workers, printing each task message and its pickled size, the pid that runs each task and each
     stage's results, then a failing job's `TaskFailed` with no child left. It covers:
     - why a task names its stage by number;
     - `functools.partial`;
     - one pool for the whole job;
     - how `close` ends idle and busy workers, with SIGPIPE ignored;
     - the cap;
     - what must pickle;
     - a pitfall the trace met: a forked child inherits unflushed stdout buffers.
199. **Run `collect` and `write` on forked workers; milestone 4 is done.**
     - **The engine:** both run the plan with `run_stages` on 4 workers by default, each stage as 4 tasks
       and 4 partitions, or in this process with `workers=0`.
     - **Spills** go to a temporary directory: `collect`'s beside the first file the plan reads, and
       `write`'s beside its output, so they land on a disk.
     - **`Row`s pickle.** `read_csv` makes one `Row` class per tuple of columns, kept in `ROWS`, and gives
       it a `__reduce__` that rebuilds a row through `_row(columns, fields)`. So a `Row` sent by a worker
       comes back as the coordinator's own class.
     - **Rejected:**
       - spilling in `tempfile`'s default `/tmp`, which is RAM here;
       - sending `Row`s back as plain tuples, which would lose their fields;
       - pickling the class by name, which no module holds.
     - **Still in the coordinator:** `write` gathers the records there. DESIGN.md's sort tasks write part
       files that are joined in order, which comes next.
     - **Verified:** 99 tests pass, and all 8 seeded bugs are caught.
       - The API tests now run on 4 workers.
       - A filter's calls are counted in this process with `workers=0`.
       - A `Row` from a worker is this process's class.
       - A job's spill directory appears beside its input during the run and is gone afterwards.
       - `write` runs its 4 map tasks on 4 workers.
     - **Résumé:** the DAG bullet counts 40 seeded bugs.
200. **Measure `collect` and `write` (record 055).** The workload is the 64 MiB file on 4 workers.
     - **`write`:** the reference job takes 361.98–370.54 ms, the same as `run_stages` with `csv.writer`
       (0.99×).
     - **Collecting the 399,678 error rows as `Row`s:** 1,270.33–1,289.82 ms. That is twice the same rows
       as tuples, 1.6 times this process's 782.08–802.85 ms, and 1.93–1.99× the practical, which sends
       tuples and makes `Row`s in the coordinator.
     - **Cause:** `__reduce__` and `_row` are a Python call per row on each side. That adds 146 ms in
       each worker and 435 ms in the coordinator, whose unpickling is serial.
     - **Decision:** workers send a last stage's `Row`s as columns and tuples, rebuilt with
       `functools.partial(tuple.__new__, Row)`, which takes 95.61 ms per 400,000 against `_make`'s
       132.77.
     - **Résumé:** unchanged.
201. **Explain `collect` and `write` on workers.** `explanations/072-collect-and-write.md` traces the
     six-row file through `collect` on 2 workers and `write` of the reference job, with one `Row`'s pickle
     disassembled. It covers:
     - why a runtime namedtuple cannot be pickled by name;
     - `__reduce__` and `REDUCE`;
     - the import inside `collect` that breaks a cycle;
     - spills beside the data, since `/tmp` is RAM here;
     - `TemporaryDirectory`;
     - what record 055 found the `Row`s cost.
202. **Send a last stage's `Row`s from workers as columns and plain tuples.**
     - **The worker side:** `work(plan, task, pack=True)` is now the pool's handler. When a last stage's
       records are all `Row`s of one class, it returns `(columns, tuples)`.
     - **The coordinator side:** `run_stages` rebuilds them with `functools.partial(tuple.__new__, Row)`.
       Pickle then makes no Python call per row on either side.
     - **In-process runs never pack.**
     - **Rejected:**
       - making the `Row` classes module globals so that pickle finds them by name, which still calls
         namedtuple's `__new__` and `__getnewargs__` once per row;
       - packing in this process too, which would add about 0.25 µs a row for nothing.
     - **Verified:** 100 tests pass, and 5 of 6 seeded bugs are caught.
       - With `Row.__reduce__` made to raise before the pool forks, a pooled job's `Row`s still come back
         as `Row`s of `run_local`'s class.
       - A last stage that mixes `Row`s and tuples is sent as it is.
       - The survivor drops the last-stage check. It is equivalent, since a shuffled stage's
         `(runs, sample)` starts with a list. The check stays to say which results are packed.
203. **Measure sending `Row`s as tuples (record 056).** This is an A/B against `45b62f0` on the 64 MiB
     file's 399,678 error rows, 4 workers.
     - **Result:** collecting `Row`s takes 815.41–823.44 ms against 1,276.43–1,286.62, 1.56× faster. That
       is level with one process and 1.24× the practical.
     - **What is left:** 166–170 ms more than tuples, of which the measured steps explain about 118 ms.
     - **Résumé:** the hot-path bullet gains this fix.
204. **Explain sending `Row`s as tuples.** `explanations/073-row-packing.md` traces one task over the
     six-row file with and without `pack`. The plain pickle has 5 `REDUCE`s and the packed one none, and
     the packed one is disassembled. It covers:
     - each condition of `kind`;
     - the `all` check and the seeded bug that showed the test needed a `Row` first;
     - `tuple.__new__` through `functools.partial`;
     - the equivalent survivor;
     - why the coordinator's unpickling stays serial.
205. **Keep one selector in the pool and let a caller wait for answers (milestone 5 begins).**
     - **`Pool.__init__`** registers every worker's socket with one selector. It makes the selector after
       the forks, so no worker holds a copy of its epoll file.
     - **`answers()`** waits on that selector and returns every answer one read completes, each with the
       socket it came on. `map` now uses it.
     - **Why:** milestone 5's scheduler keeps tasks of several stages in flight and replaces dead workers.
       It must wait across calls, and the pool that forks a replacement must own the selector the
       replacement joins.
     - **Rejected:**
       - a selector per run in the scheduler, which would split the workers' bookkeeping between two
         classes;
       - adding pidfds to the selector now, since end of file already shows a death.
     - **Verified:** 101 tests pass, and all 5 seeded bugs are caught, one by the suite's hang.
       - Two tasks sent to one worker come back from one `answers()` call after a 0.5 s sleep.
       - No worker holds an `anon_inode:[eventpoll]`.
206. **Measure one selector per pool (record 057).** This is an A/B against `be3516e`, alternating
     processes, with the coordinator on CPU 2.
     - **Results:**
       - **A map of one tiny task per worker** is 1.44–1.45× as fast with 1 worker (25.08 / 24.45 →
         17.41 / 16.90 µs) and 1.42–1.48× with 4 (41.75 / 40.41 → 28.28 / 28.36 µs).
       - **A long map's time per task and the reference job** are unchanged within the spread. The job
         drifted 2 ms per process as the package heated, before and after alike.
     - **Where the saving comes from:**
       - Record 006's raw dispatcher costs the same 7.4–7.8 and 10.8–11.3 µs more with a fresh selector
         per map.
       - It costs as much when the selector is made and never waited on. So between maps, making and
         closing one costs about 4.3–4.6 µs more than in a tight loop.
       - That constant is unexplained. CPU 2 enters only C1, and kernel tracing is unavailable.
     - **Gaps:**
       - A map of one task is 4.36–4.49× the ideal of one round trip and 1.35–1.46× the practical; it
         was 1.95–2.10× before.
       - The reference job is 1.60–1.61× record 054's practical, re-run interleaved with it.
     - **Résumé:** the pool's seeded-bug tally becomes 42 of 43 with commit 205's five.
207. **Explain one selector per pool.** `explanations/074-pool-selector.md` traces `Pool(double, 2)` through
     two maps and one `answers()` under `strace`, before and after.
     - **The system calls:** one `epoll_create1` per `map` before, and one in `Pool()` after.
     - **The forks:** the `/proc/self/stat` read after each fork is CPython's count of threads.
     - **`answers`:** a worker answering twice gives both answers from one `epoll_wait`.
     - **Inheritance:** a worker forked while a selector exists holds `anon_inode:[eventpoll]`.
     - **The code:** it covers the inlined comprehension's bytecode and the starred tuple, the five seeded
       bugs, and how the next commit will report a dead worker through `answers()`.
208. **Reap and replace a dead worker, and report its death through `answers()`.**
     - **The change:**
       - on end of file or `ECONNRESET`, the pool unregisters and closes the socket and reaps the pid;
       - it forks a replacement into the same selector;
       - it reports `(socket, None, False, "worker N was killed by signal 9")`;
       - `map` raises that as `TaskFailed`;
       - every fork now hands the selector to `start_worker`, to be closed in the child.
     - **Found by a seeded bug's test run:** Linux gives `ECONNRESET`, not end of file, when a worker dies
       with bytes unread in its socket. A worker killed before reading its task would have crashed the
       run, so the test now kills one worker of each kind.
     - **Rejected:**
       - a pidfd per worker, since the socket already shows the death;
       - rerunning `map`'s task, since `map` has no lineage and its callers' outputs would be lost.
     - **Verified:** 102 tests pass, and all 10 seeded bugs are caught.
209. **Measure what a worker's death costs (record 058).**
     - **Results:**
       - From SIGKILL until `answers()` reports the death, reaped and replaced, takes 698.5–717.0 µs,
         against 429.4–437.4 µs for plain CPython's kill, `waitpid` and fork: 1.63–1.64×. The ideal is
         about 330 µs, from record 000's C cycle at 16.8 MiB.
       - About 256 µs is the victim's exit, and `Pool.start` is 372–377 µs.
       - `ru_minflt` shows where the gap is: a new `Receiver` zeroes its 256 KiB buffer on pages just made
         copy-on-write by the fork (78 faults, 111–115 µs against 5 µs without a fork), and registering
         copies 30 more.
       - The normal path is unchanged within the thermal drift.
     - **Decision:** keep it. Two deaths add about 1.4 ms to the reference job. Reusing the dead worker's
       `Receiver` (about 100 µs per death, an estimate) and one buffer for all workers are recorded.
     - **Résumé:** the pool's seeded-bug tally becomes 52 of 53 with commit 208's ten.
210. **Explain reaping and replacing a dead worker.** `explanations/075-worker-death.md` traces two SIGKILLed
     workers under `strace`.
     - **The two deaths:** A had read its task, so its end of file shows as `EPOLLHUP` and a `recvfrom` of 0.
       B had a task unread, so it shows `EPOLLERR` and `ECONNRESET`, from `unix_release_sock`.
     - **The fd numbers:** each replacement reuses the dead socket's number, which is why `unregister` must
       come first.
     - **Reaping:** `wait4` reports the signal.
     - **Also covered:** `os.waitstatus_to_exitcode`, the cost-free `try` of Python 3.11, why a `map` that
       failed leaves its pool unfit for another `map`, record 058's copy-on-write faults and the ten seeded
       bugs.
211. **Schedule a plan's tasks across stages as their parents commit.** `dagrun/lineage.py`'s `Run`, not yet
     used by `run_stages`, holds each committed task's result with the socket of the worker that holds its
     outputs.
     - **`ready()`** recomputes the runnable tasks on every pass: those neither committed nor running whose
       stage's parents have all committed. A task whose committed output is later lost then becomes ready
       again with no queue to repair.
     - **Attempts:** each spills under `s{stage}t{task}a{attempt}`, with inputs computed at dispatch from the
       parents' committed results.
     - **Rejected:** a queue of tasks per stage, which recovery would have to edit; one `map` per stage,
       which cannot reopen a finished stage.
     - **Verified:** 104 tests pass, and all 10 seeded bugs are caught, two by the suite's hang.
       - A three-stage job ending in `sort_by` gives `run_local`'s exact order.
       - Its seven attempts spill under `s0t0a0`–`s0t2a2` and `s1t0a3`–`s1t3a6`.
212. **Measure scheduling across stages (record 059).** `Run` is measured against one `Pool.map` per stage at
     `30035c3`, on 4 workers and the 64 MiB file.
     - **Reference job:** level, once the order is controlled: 373.34 / 380.34 ms against 377.50 / 379.24.
       A 5 ms difference in the first probe followed the second place in each round.
     - **Record 053's join:** 0.2–1.0% faster, since its two independent parent stages share the workers.
     - **`Run.inputs`:** 0.35–1.14 ms a run.
     - **Gaps:**
       - the join is 2.00–2.02× a new parallel practical, which combines counts in its map tasks where
         the engine shuffles all 1.4 M pairs;
       - it is 17.2–17.7× an ideal of 85.30 ms, estimated from record 054's per-row figures;
       - the reference job is 1.60–1.64× its practical.
213. **Explain scheduling across stages.** `explanations/076-run-scheduler.md` traces `Run` on 12 rows through
     three stages on 2 workers, pass by pass:
     - stages are sized when their parents complete;
     - attempts are numbered across stages;
     - a reduce partition gets no runs;
     - a pass finds nothing ready;
     - answers arrive out of order but return in task order.
     It covers `ready()`'s rule, the generator and `zip`'s pull order, the guard on `answers()` and the ten
     seeded bugs.
214. **Run pooled plans through `Run` and log each committed attempt.**
     - **`run_stages`:** with workers, it hands the plan to `lineage.Run` on a pool it closes even on failure,
       so one `Pool.map` per stage is gone from the executor.
     - **The log:** `Run` appends `(stage, task, attempt, worker pid, start, end, "committed")` per commit to
       a list `run_stages` can pass in.
     - **`test_lineage.py`** gets the 10 s watchdog of `test_scheduler.py`.
     - **Rejected:** logging inside `Pool`, which knows neither stages nor attempts.
     - **Verified:** 105 tests pass, and all 6 seeded bugs are caught.
       - A join whose first left task sleeps 0.3 s logs its two parent stages overlapping, and every join
         task starting after both have committed. A stage-at-a-time barrier fails it.
       - `run_stages`'s log names exactly the pids that ran its 3 tasks.
215. **Measure `run_stages` through `Run` (record 060).** This is an A/B against `30035c3`, three processes
     each, with both practicals in every process.
     - **Heat:** the package held 94–95 °C and every median drifted up 6–9%, practicals included.
     - **Results, divided by the same process's practical:** the codes agree within 0.6%. The reference job
       is 1.639–1.689 with `Run` against 1.640–1.691, and the join 2.029–2.069 against 2.017–2.073. Four
       workers still run the reference job 3.12–3.19× as fast as one process.
     - **A first run is set aside:** it gave the practicals only to the new code, and its rounds differed.
     - **Résumé:** unchanged.
216. **Explain `run_stages` through `Run`.** `explanations/077-stages-through-run.md` logs the overlap test's
     join.
     - **The trace:** one worker runs every other task while the first sleeps 0.3 s, and the join's tasks
       start 0.1 ms after the last parent commit.
     - **Also covered:**
       - the import inside `run_stages` that breaks the module cycle;
       - `contextlib.closing`;
       - why `log` defaults to `None`;
       - `time.monotonic`;
       - the watchdog and the six seeded bugs.
217. **W5-01 · Check the reference DAG against forked Counters.** Use independent byte parsing so a shared executor defect cannot validate itself.
     Verified 105 tests and the sorted oracle in [061](perf/061-reference.md).
     No new résumé performance claim from five short runs.
218. **Measure and explain W5-01.** Repeated the paired oracle on `5851cc9`
     ([61](perf/061-reference.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/078-reference.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
219. **W5-02 · Track committed inputs and schedule only demanded partitions.** Walk back from unfinished consumers to avoid rebuilding ancestors whose results are no longer needed.
     Verified 106 tests and the sorted oracle in [062](perf/062-dependencies.md).
     No new résumé performance claim from five short runs.
220. **Measure and explain W5-02.** Repeated the paired oracle on `e9cebe3`
     ([62](perf/062-dependencies.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/079-dependencies.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
221. **W5-03 · Replay missing shuffle partitions on worker death.** Invalidate outputs immediately but let live readers finish before unlinking, since their lazy opens could still fail.
     Verified 107 tests and the sorted oracle in [063](perf/063-recovery.md).
     No new résumé performance claim from five short runs.
222. **Measure and explain W5-03.** Repeated the paired oracle on `4545d9d`
     ([63](perf/063-recovery.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/080-recovery.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
223. **W5-04 · Race slow attempts against an idle worker.** Wake epoll at twice the stage median so silence cannot postpone the backup. Controlled retirement preserves earlier commits.
     Verified 108 tests and the sorted oracle in [064](perf/064-backup.md).
     No new résumé performance claim from five short runs.
224. **Measure and explain W5-04.** Repeated the paired oracle on `3ba65a8`
     ([64](perf/064-backup.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/081-backup.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
225. **W5-05 · Fold associative sums before the hash shuffle.** Give SUM its own identity so strict left folds and joins sharing a raw producer keep every row.
     Verified 109 tests and the sorted oracle in [065](perf/065-partials.md).
     No new résumé performance claim from five short runs.
226. **Measure and explain W5-05.** Repeated the paired oracle on `20de6b8`
     ([65](perf/065-partials.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/082-partials.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
227. **W5-06 · Store a sorted partition in bounded mapped blocks.** Fall back as a unit when the tail exceeds its allowance to preserve run ordering.
     Verified 110 tests and the sorted oracle in [066](perf/066-shared-tail.md).
     No new résumé performance claim from five short runs.
228. **Measure and explain W5-06.** Repeated the paired oracle on `7519c6d`
     ([66](perf/066-shared-tail.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/083-shared-tail.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
229. **W5-07 · Route pooled shuffle tails through shared memory.** Reserve up to 4 MiB for each of the first 16 attempts so retries cannot exceed 64 MiB per job. Overflow still spills.
     Verified 111 tests and the sorted oracle in [067](perf/067-pooled-shm.md).
     No new résumé performance claim from five short runs.
230. **Measure and explain W5-07.** Repeated the paired oracle on `d5a01e5`
     ([67](perf/067-pooled-shm.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/084-pooled-shm.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
231. **W5-08 · Stream terminal CSV partitions and publish in order.** Keep output rows off the control sockets and replace the destination only after all part copies succeed.
     Verified 112 tests and the sorted oracle in [068](perf/068-parts.md).
     No new résumé performance claim from five short runs.
232. **Measure and explain W5-08.** Repeated the paired oracle on `1009e96`
     ([68](perf/068-parts.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/085-parts.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
233. **W5-09 · Interrupt two active workers during the reference job.** Choose the second worker from current output owners to exercise loss of a committed map as well as running tasks.
     Verified 112 tests and the sorted oracle in [069](perf/069-two-kills.md).
     No new résumé performance claim from five short runs.
234. **Measure and explain W5-09.** Repeated the paired oracle on `0e67199`
     ([69](perf/069-two-kills.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/086-two-kills.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
235. **W6-01 · Report attempt output and worker memory counters.** Send a compact report with each successful frame so the coordinator can distinguish missing metrics from zeros.
     Verified 113 tests and the sorted oracle in [070](perf/070-metrics.md).
     No new résumé performance claim from five short runs.
236. **Measure and explain W6-01.** Repeated the paired oracle on `f751523`
     ([70](perf/070-metrics.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/087-metrics.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
237. **W6-02 · Render every attempt on a shared SVG clock.** Keep one lane per attempt so overlapping copies stay visible and print outcomes alongside colors.
     Verified 114 tests and the sorted oracle in [071](perf/071-timeline.md).
     No new résumé performance claim from five short runs.
238. **Measure and explain W6-02.** Repeated the paired oracle on `270135e`
     ([71](perf/071-timeline.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/088-timeline.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
239. **W6-03 · Verify scaling and fault logs against sorted CSV.** Pin the same worker pool to different CPU sets to isolate parallel capacity from partition count.
     Verified 114 tests and the sorted oracle in [072](perf/072-scaling.md).
     No new résumé performance claim from five short runs.
240. **Measure and explain W6-03.** Repeated the paired oracle on `cf99e27`
     ([72](perf/072-scaling.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/089-scaling.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
241. **W6-04 · Verify exact transfer sizes and portable sort digests.** Trim the last IPC row to count payload bytes exactly. Stream SHA-256 on Python 3.10 and allow one acceptance iteration.
     Verified 115 tests and the sorted oracle in [073](perf/073-payload.md).
     No new résumé performance claim from five short runs.
242. **Measure and explain W6-04.** Repeated the paired oracle on `b7acfa2`
     ([73](perf/073-payload.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/090-payload.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
243. **W6-05 · Run all acceptance workloads with one command.** Start each benchmark in a fresh interpreter so the transfer feeder and previous allocations cannot inflate later worker address spaces.
     Verified 115 tests and the sorted oracle in [074](perf/074-suite.md).
     No new résumé performance claim from five short runs.
244. **Measure and explain W6-05.** Repeated the paired oracle on `4ee01bb`
     ([74](perf/074-suite.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/091-suite.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
245. **W6-06 · Seek directly to relevant range-shuffle blocks.** Follow ledger entry 185 before full acceptance. Last keys keep ties crossing block boundaries visible.
     Verified 116 tests and the sorted oracle in [075](perf/075-range-seek.md).
     No new résumé performance claim from five short runs.
246. **Measure and explain W6-06.** Repeated the paired oracle on `5712f52`
     ([75](perf/075-range-seek.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/092-range-seek.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
247. **W6-07 · Keep a healthy sibling after a failed speculative attempt.** The new failure tests first reproduced a premature FileExistsError and an unlogged peer. Suppress another backup after failure and cancel all peers on terminal exit.
     Verified 118 tests and the sorted oracle in [076](perf/076-peer-failure.md).
     No new résumé performance claim from five short runs.
248. **Measure and explain W6-07.** Repeated the paired oracle on `9a719b5`
     ([76](perf/076-peer-failure.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/093-peer-failure.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
249. **W6-08 · Test crash limits and verify only winning files survive.** Use observed winner IDs so legitimate speculation cannot break the test. Leave a partial file in the sleeping attempt to expose missed deletion.
     Verified 120 tests and the sorted oracle in [077](perf/077-failure-checks.md).
     No new résumé performance claim from five short runs.
250. **Measure and explain W6-08.** Repeated the paired oracle on `e103c31`
     ([77](perf/077-failure-checks.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/094-failure-checks.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
251. **W6-09 · Audit each worker limit and count every replay.** A set hides a third replay of a twice-lost task. Check the full list and require actual kill events for the targeted pids.
     Verified 121 tests and the sorted oracle in [078](perf/078-replay-audit.md).
     No new résumé performance claim from five short runs.
252. **Measure and explain W6-09.** Repeated the paired oracle on `e97fc5c`
     ([78](perf/078-replay-audit.md)) to separate committed results from the working tree.
     [Walkthrough](explanations/095-replay-audit.md) traces the change and its checks.
     Retained the earlier résumé timings because this workload is smaller.
253. **Document the runnable DAG and its resource boundaries.** Replaced the stale milestone-one introduction with a tested four-row
     example. The lazy plan printed three stages and two capped workers wrote /a,2 and /b,1.
     ElementTree found six SVG titles, one per attempt. Included separate collection and
     streaming limits because treating the cap as a total RSS guarantee would be misleading.
     The full suite is documented separately from the demo. No performance or résumé change.
254. **Connect six invariants to their failure checks.** Documented the actual scheduler, shared-memory budget, range-index
     and output semantics alongside the original targets. Reconciled entries 156 and 157
     in the index with git log order. Six isolated mutations under work/ each failed the
     intended test, disabling invalidation, speculation, reverse demand or shared tails,
     replacing bisect_left with bisect_right, and changing all SUM consumers to any.
     Recorded these checks separately from previously measured résumé numbers.
255. **Verify the completed 2 GiB roadmap.** 2026-12-29, i7-10750H, CPython 3.14.4, `6a87b9f`, 3263 MiB
     available and 43827 MiB swap used. `python3 -m unittest discover -s tests -v` passed 121 tests.
     `taskset -c 2-5 ./bench.sh` matched GNU sort and the aggregate pipeline. Reference DAG
     38.54/19.91/11.82 s, two kills 14.89 s. CSV SHA-256 matched across all runs.
     [079](perf/079-acceptance.md) separates the earlier clean-checkout run from the final numbers.
     Updated the résumé with the measured CPU comparison and recovery outcome.
256. **Publish the measured results and recovery trace.** Linked the README to the final comparison and explained the extra
     attempts, disk spill and memory accounting from the JSON logs in [079](perf/079-acceptance.md).
     Kept the two IPC sizes separate because the smaller transfer ranges overlap.
     Checked CSV sort order and distinct keys, worker caps, hashes and SVG title counts.
     The résumé already reflects this evidence.
257. **Trace the path from word count to stage scheduling.** Grouped commits 1–216 by the problems that drove each design
     decision. Used historical records for their original contexts instead of attributing
     earlier probe results to the final implementation. Checked the links and milestone
     boundaries against the ledger. No new measurement or résumé change.
258. **Explain retry semantics and remaining limits.** Connected recovery to the specific fault injection and shared-reader
     cases. Captured the risks of skew, coordinator loss, concurrent jobs and hostile inputs
     separately from verified behavior. Cross-checked against [079](perf/079-acceptance.md)
     and the new regression tests. Kept the supported résumé claims unchanged.
259. **Index all commits in the retrospective.** Recorded the full chronological sequence with the same numbering
     as the decision log. Matched all preceding entries against git log --reverse and kept
     this commit self-referential to avoid a circular hash. No code or résumé changes.

## Benchmarks

Every result names its commit, command, workload and the memory state at its start.
Rows for records 001–005 ran under the background load that record 007 describes; their
quiet-host values are the rows marked "quiet".

| Commit | Workload | Measured | Ideal | Practical | Record |
| --- | --- | --- | --- | --- | --- |
| `9661607` | Read 256 MiB (5.58 M lines) as 4 ranges, warm cache, 1 CPU | 1,282–1,306 ms, 230–234 ns a line | 36.2 ms | 324–361 ms | [001](perf/001-input-splits.md) |
| `3802b90` | The same | 369–386 ms, 66–69 ns a line | 36.2 ms | 344–366 ms | [002](perf/002-block-reads.md) |
| `2b9419b` | Round trip of a 68-byte task frame between CPUs 2 and 4 | 52.3–52.9 µs | 10.0 µs | 22.8–23.6 µs | [003](perf/003-ipc-frames.md) |
| `2b9419b` | One 64 MiB message between CPUs 2 and 4 | 183.7–184.9 ms | 17.6 ms reused, 53.3 ms new (est.) | 17.1–17.9 ms reused, 67.9–68.4 ms new | [003](perf/003-ipc-frames.md) |
| `6946f85` | Round trip of a 68-byte task frame between CPUs 2 and 4 | 31.1–31.7 µs | 9.09 µs (same session) | 22.5 µs | [004](perf/004-reused-receive-buffer.md) |
| `6946f85` | One 64 MiB message between CPUs 2 and 4 | 181.8–184.8 ms | 16.7 ms reused, 52.4 ms new (est.) | 15.7–17.4 ms reused, 65.5–68.6 ms new | [004](perf/004-reused-receive-buffer.md) |
| `7f4a4c7` | A worker's life (fork, one task, exit, reap) on CPU 2 | 1,734–1,761 µs | 411 µs (est.) | 1,192–1,360 µs | [005](perf/005-forked-workers.md) |
| `7f4a4c7` | Round trip of a task through `serve` between CPUs 2 and 4 | 30.8–31.3 µs | 9.36 µs (same session) | 23.4 µs | [005](perf/005-forked-workers.md) |
| `9ffd0c2` | 10,000 tiny tasks with 1 and 4 workers on separate cores | 15.7–15.8 and 5.8–5.9 µs a task | 3.87 and 2.65 µs (est.) | 12.0 and 4.5 µs | [006](perf/006-scheduler-pool.md) |
| `9ffd0c2` | 64 CPU-bound tasks of 5.1–5.4 ms on 4 workers | 93.7–95.2 ms, 3.6–3.8× one process | 88.1 ms (est.) | 91.2–93.3 ms | [006](perf/006-scheduler-pool.md) |
| `9661607` | Read 256 MiB as 4 ranges, quiet | 589–591 ms, 106 ns a line | 30.1 ms | 160–175 ms | [007](perf/007-quiet-host.md) |
| `3802b90` | The same, quiet | 161–176 ms, 29–32 ns a line | 30.1 ms | 160–175 ms | [007](perf/007-quiet-host.md) |
| `2b9419b` | Round trip of a 68-byte task frame, quiet | 26.5–26.6 µs | 3.88 µs | 10.2 µs | [007](perf/007-quiet-host.md) |
| `6946f85` | The same, quiet | 15.2–15.3 µs | 3.88 µs | 10.1–10.5 µs | [007](perf/007-quiet-host.md) |
| `7f4a4c7` | A worker's life, quiet | 826–831 µs | 199 µs (est.) | 590–591 µs | [007](perf/007-quiet-host.md) |
| `c7cb421` | Count 41.4 M words of Zipf text with 1 and 4 workers | 4.86–4.96 s and 2.43–2.45 s, 1.85–1.96× one process | 717.6 and 297.0 ms | 4.50–4.81 s and 2.41–2.48 s | [008](perf/008-word-count.md) |
| `7abdb39` | Pack 2,176,388 log rows, 100 MiB, into `/dev/shm` blocks on one core | 520.2–520.9 ms, 239 ns a row | 51.2 ms | 337.5–338.4 ms | [009](perf/009-block-writer.md) |
| `a038f44` | The same, with `write()`'s lookups bound once | 381.0–382.8 ms, 175 ns a row; 1.40× `7abdb39` in the same process | 50.5 ms | 339.5–339.9 ms | [010](perf/010-faster-block-write.md) |
| `0f3739a` | Read those 1,701 blocks back, dropping each block's rows, on one core | 360.9–361.5 ms, 166 ns a row | 18.9 ms | 330.0–330.7 ms | [011](perf/011-block-reader.md) |
| `f8256be` | A worker's life (fork, one task, exit, reap) on CPU 2, uncapped; capped in the same process | 813–814 µs; capped +9.9 µs (1.2%) | 190.9 µs (est.) | 576–587 µs | [012](perf/012-worker-cap.md) |
| `f8256be` | Round trip of a task past its worker's 283 MiB cap, CPUs 2 and 4 | 181.2 µs, as for any failed task | 4–5 µs (est.) | 7.64 µs | [012](perf/012-worker-cap.md) |
| `45d8f24` | Delete one coordinator's 1,000 segments of 64 KiB, CPU 3 | 7.00–7.01 ms | 5.95–6.20 ms | 6.31–6.42 ms | [013](perf/013-segment-sweep.md) |
| `45d8f24` | Startup sweep of `/dev/shm` holding 1,000 segments of a running coordinator, CPU 3 | 0.357–0.360 ms | about 0.08 ms (est.) | 0.357–0.360 ms (ours) | [013](perf/013-segment-sweep.md) |
| `8411049` | `SIGTERM` to a coordinator holding 1,000 segments of 64 KiB, until it is reaped and they are gone, CPU 3 | 7.38–7.48 ms | about 6.2 ms (est.) | 6.83–6.84 ms | [014](perf/014-owned-cleanup.md) |
| `4526ece` | Move 97.9 MiB of log rows (2,176,388) from a forked producer, CPUs 2 and 3: by descriptor; by `multiprocessing.Queue` | 0.785–0.821 s, CPU 0.79–0.82 s; 0.230–0.233 s, CPU 0.33 s | 76.2 ms; 45.6 ms (est.) | 0.174 s; 0.100 s | [015](perf/015-transfer.md) |
| `4526ece` | The same five times, 489.6 MiB | 2.494–2.578 s, CPU 4.11–4.29 s; 1.228–1.243 s, CPU 1.72–1.74 s | 281.0 ms; 228 ms (est.) | 0.679 s; 0.504 s | [015](perf/015-transfer.md) |
| `594c24b` | Pack the 2,176,388 log rows into marshalled blocks, then read them back, one core | 299.1–300.4 ms and 66.9–67.5 ms; 1.34× and 5.53–5.54× `ebd4160` in the same process | 51.2 ms and 18.9 ms | 115.9–116.0 ms and 53.8–55.7 ms | [016](perf/016-marshal-blocks.md) |
| `594c24b` | Move 97.9 MiB of log rows by descriptor, CPUs 2 and 3; queue alongside | 0.365–0.379 s, CPU 0.36–0.38 s; queue 0.232–0.235 s | 76.2 ms | 0.172 s | [016](perf/016-marshal-blocks.md) |
| `b3f5872` | Cut the 2,176,388 log rows into 1,734 blocks with `cuts`, CPU 3 | 43.6–45.0 ms, 3.0–3.1× a loop over every row | 11.5 ms (est.) | 25.9–27.1 ms | [017](perf/017-cuts.md) |
| `9ac3414` | Pack the 2,176,388 log rows into blocks as whole lists, one core | 110.8–111.9 ms; 2.62–2.64× `b3f5872`, 3.5–3.6× `ebd4160` in the same process | 51.2 ms | 111.1–111.2 ms | [018](perf/018-whole-lists.md) |
| `9ac3414` | Move 97.9 MiB of log rows by descriptor, CPUs 2 and 3; queue alongside | 0.180 s, CPU 0.18 s; queue 0.230–0.233 s, CPU 0.33 s | 76.2 ms | 0.169 s | [018](perf/018-whole-lists.md) |
| `9ac3414` | The same five times, 489.6 MiB | 0.616–0.621 s, CPU 0.96 s; queue 1.217–1.238 s, CPU 1.73–1.75 s | 281.0 ms | 0.605 s | [018](perf/018-whole-lists.md) |
| `2d8b6a7` | Move 97.9 MiB of log rows, CPUs 2 and 3: by descriptor; by `multiprocessing.Queue`, both cut alike | 0.177–0.182 s, CPU 0.18 s; 0.177–0.179 s, CPU 0.27–0.28 s | 76.2 ms; 45.6 ms (est.) | 0.166 s; 0.098 s | [019](perf/019-transfer-comparison.md) |
| `2d8b6a7` | The same five times, 489.6 MiB | 0.605–0.626 s, CPU 0.93–0.96 s; 0.941–0.944 s, CPU 1.43–1.45 s | 281.0 ms; 228 ms (est.) | 0.600 s; 0.489 s | [019](perf/019-transfer-comparison.md) |
| `7fc65ac` | Write the 2,176,388 log rows, sorted, as a zlib run, then read it back, CPU 3 | 665.4–669.9 ms and 261.9–263.7 ms; 20,079,194 bytes, 5.1× smaller | 502.2–506.1 ms and 203.0–203.3 ms (est.) | the same | [020](perf/020-runs.md) |
| `85c2fda` | The same with the end marker; `7fc65ac` alongside | 655.1–670.7 ms and 262.2 ms; 0.993–1.006× and 1.000–1.002× `7fc65ac` | 502.2–506.1 ms and 203.0–203.3 ms (est.) | the same | [021](perf/021-end-marker.md) |
| `d0982fb` | Spill the 2,176,388 log rows, as 801 block lists, under a 64 MiB budget into four range partitions, CPU 3 | 1,585.1–1,586.8 ms; 20 runs, 22,492,121 bytes | 1,140.4–1,141.5 ms (est.) | 1,572.7–1,576.6 ms | [022](perf/022-spill-buffer.md) |
| `17ce72a` | Merge record 022's 20 runs as four reduce tasks and write the 104,857,557 sorted bytes, CPU 3 | 732.1–741.9 ms | 414.4–414.6 ms (est.) | 427.5–432.7 ms, block-wise | [023](perf/023-merge.md) |
| `ef75910` | One map task over the first 100 MiB of the log, 64 MiB budget, sampled bounds, CPU 3 | 1,743.0–1,743.3 ms; 20 runs, 22,493,913 bytes | 1,157.1–1,158.2 ms (est.) | 1,713.0–1,729.4 ms | [024](perf/024-sort-tasks.md) |
| `ef75910` | `sample_bounds`: 10,000 samples of the 256 MiB log, CPU 3 | 13.74–15.6 ms | 6.6 ms (est.) | 11.81–11.89 ms, by `mmap` | [024](perf/024-sort-tasks.md) |
| `2485125` | `external_sort` of the 256 MiB log, 4 workers capped at 128 MiB, 64 MiB budget, CPUs 2–5 | 2,414.0 ms [2,376.0–2,451.4]; 48 runs, 57,764,424 bytes; workers ≤ 66 MiB RSS | 1,116.0–1,117.6 ms (est.) | 2,448.9 ms, `multiprocessing` | [025](perf/025-sort-job.md) |
| `1cf9f59` | `vm_size()`, the budget check's cost, CPU 3 | 15.82 µs [15.65–16.46] | 2.5 µs (est.) | 2.82 µs, raw `statm` | [026](perf/026-budget-check.md) |
| `f657291` | `bench.sort`: `external_sort` of the 2 GiB log, 4 workers capped at 128 MiB, CPUs 2–5 | 25.26–25.42 s (bench); 23.47–24.45 s (probe); 352 runs, 459,531,546 bytes; workers ≤ 66.9 MiB | 8.75–9.41 s (est.) | 24.39–24.48 s, `multiprocessing` | [027](perf/027-milestone-3-sort.md) |
| `8efbe2e` | `write_run` of 1,000,000 sorted `(key, int)` pairs, and of record 020's 2,176,388 rows, CPU 3 | 185.2–186.0 ms, 3,517,062 bytes; rows 667.1–675.7 ms | 105.0–106.1 ms (est.); rows 502.2–506.1 ms (est.) | 183.4–184.3 ms, sizes first; rows 667.7–676.1 ms at `1cf9f59` | [028](perf/028-pair-runs.md) |
| `e812b46` | `CombineBuffer.extend` over 2,176,388 log pairs of 300 keys; `spill` of 1,000,000 keys, CPU 3 | 239.4 ms [238.4–241.0]; spill 1,204.2 ms [1,195.7–1,219.0] | 37.7 ms (est.); spill 368.3 ms (est.) | 190.2 ms, `try`/`except`; spill 1,167.6 ms, one sort | [029](perf/029-combine-buffer.md) |
| `24a2ede` | `CombineBuffer.extend` with the charge: 2,176,388 log pairs, and 1,000,000 new keys; peaks for 8–64 MiB budgets, CPU 3 | 237.7–248.1 ms; new keys 215.6–219.7 ms; peaks 79.1–81.7% of the budget | 37.7 ms (est.); ≥ 17.9 ms (est.) | 237.7–248.1 ms; 196.2–198.2 ms, locals | [030](perf/030-combine-charge.md) |
| `f293509` | `fold_runs` over 8 runs of 2,000,000 pairs: each key in two runs; 300 keys, CPU 3 | 1,028.1–1,033.2 ms; 778.7 ms | ≤ 262.7 ms (est.); ≤ 254.6 ms (est.) | 849.0 ms, a Python loop; 778.7 ms, ours | [031](perf/031-fold-runs.md) |
| `502819f`, `f1c7d20` | `aggregate` COUNT by path of the 2 GiB log, 4 workers capped at 128 MiB, with and without the combiner, CPUs 2–5 | 4.68–5.41 s; without, 26.56–28.80 s; probes 4.36–4.59 s | 0.99 s from the drive; 0.59 s in the probes' cache state (est.) | 2.88–2.90 s, four forked `Counter`s | [032](perf/032-milestone-3-aggregate.md) |
| `c0b7bf9` | `external_sort` of the 256 MiB log through `run_job`, against `cc010d5`, CPUs 2–5 | 2,468.1 ms [2,416.5–2,508.8]; before, 2,450.9 ms [2,419.1–2,496.5] | 1,117.6 ms (est., record 025) | 2,448.9 ms (record 025) | [033](perf/033-run-job.md) |
| `4b9ff81` | `PairBuffer.extend` and `spill` of 2,176,388 log pairs, CPU 3 | 217.1 ms [214.1–218.3]; spill 1,536.1 ms [1,527.7–1,558.7] | 24.0 ms (est.); spill ≤ 592.6 ms (est.) | 179.3 ms, locals; spill 1,409.0 ms, a dict of partitions | [034](perf/034-pair-buffer.md) |
| `4ba1003` | `order` of the reference job's 7-node plan, and of a 5,001-node chain, CPU 3 | 12.40 µs [12.36–12.77]; 8,745 µs [8,695–8,866] | 0.035 µs; 25 µs (est.) | 1.76 µs, depth-first; 2,124 µs, Kahn's | [035](perf/035-plan-order.md) |
| `6cb42ce` | `run_local` of the reference pipeline over 16 MiB, 348,218 rows, CPU 3 | 404.5 ms [396.4–410.1] | 12.4 ms (est.) | 143.2 ms, `rsplit` and two C-key sorts | [036](perf/036-local-run.md) |
| `a9dbff9` | `run_local` of DESIGN's reference job over 16 MiB, 348,218 rows, CPU 3 | 322.22 ms [317.44–326.06] | 6.52 ms (est.) | 106.23 ms, `Counter` of `rsplit` paths | [037](perf/037-group-reduce.md) |
| `dcf37e3` | `run_local` of a diamond join over 16 MiB, 348,218 rows, CPU 3 | 424.05 ms [413.14–426.16] | 11.31 ms (est.) | 216.24 ms, `rsplit` triples, a `Counter` and lookups | [038](perf/038-join.md) |
| `6169beb` | `Dataset.write`'s lines for 99,375 sorted records, 1.86 MB, to ext4, CPU 3 | 45.02 ms [44.24–47.73] | 1.35 ms (est.) | 25.52 ms, one `write` of joined f-strings | [039](perf/039-write.md) |
| `67f1483` | `stages` of the reference job (6 nodes) and of a 5,001-node chain, CPU 3 | 16.36 µs [15.77–16.52]; 10,662 µs [10,376–10,730] | 0.06 µs; 50 µs (est.) | 5.37 µs; 1,713 µs, a hand-written cutter | [040](perf/040-stages.md) |
| `1b020c9` | `describe` of the reference job's 3 stages, CPU 3 | 3.22 µs [3.18–3.31] | 0.20 µs (est.) | 1.71 µs, a hand-written formatter | [041](perf/041-describe.md) |
| `1b83275` | `stages` of a 20,001-node chain, against `67f1483`, alternating, CPU 3 | 37,862–37,914 µs (was 70,513–71,003) | 200 µs (est.) | 8,210–8,280 µs, a hand-written cutter | [042](perf/042-linear-walk.md) |
| `14827e2` | The reference job's stage 1 fused, 16 MiB slice, 348,218 rows, CPU 3 | 198.20 ms [197.79–200.54]; 0 collections; peak 48.2 MiB | 4.79 ms (est.) | 105.28 ms, one comprehension without `Row`s | [043](perf/043-fuse.md) |
| `ef5fda1` | The reference job's stage 1 fused, 16 MiB slice, against `14827e2`, alternating, CPU 3 | 183.34–185.84 ms (was 199.89–201.49) | 4.79 ms (est.) | 105.71–105.91 ms, one comprehension without `Row`s | [044](perf/044-make-once.md) |
| `200ce94` | `place` of the reference job's 99,375 error paths into 4 partitions, CPU 3 | 14.542 ms [14.425–15.173], 146.3 ns a key | 0.79 ms (est.) | 10.764 ms, `crc32(k.encode()) % 4` inline | [045](perf/045-place.md) |
| `4650f00` | `ShuffleBuffer` of the reference job's 99,375 map output pairs into 4 partitions, one spill, CPU 3 | 73.07 ms [72.17–77.94] | 10.3 ms (est.) | 41.62 ms, an inline partition, sort and `write_run` | [046](perf/046-shuffle-buffer.md) |
| `486940a` | `ShuffleBuffer` of the reference job's 99,375 map output pairs, one spill, against `4650f00`, alternating, CPU 3 | 65.75–66.99 ms (was 74.01–74.81) | 10.3 ms (est.) | 44.30–45.26 ms, an inline partition, sort and `write_run` | [047](perf/047-batch-charge.md) |
| `e2814eb` | `ShuffleBuffer` with stride 256 of 348,218 `(ms, path)` pairs in one partition, 64 MiB and 2 MiB budgets, CPU 3 | 230.18 and 193.79 ms, against 229.81 and 193.13 without a stride | 14 µs for the sample (est.) | The same slice; the split is within 0.5% and 3.5% of even | [048](perf/048-range-sample.md) |
| `f13c352` | `group_runs` and `join_groups` over the reference job's 99,375 error pairs from 4 map tasks in 4 partitions, CPU 3 | 33.18–34.29 ms (4 runs a partition), 50.10–50.91 ms (24); join 41.86–43.02 ms; rerun with the probe's input no longer held | 3.23, 4.52 and 3.73 ms (est.) | 15.28–15.52, 19.87–20.02 and 22.12–23.64 ms, a stable block-wise merge | [049](perf/049-group-join.md) |
| `2930266` | `range_of`, 4 ranges of a range shuffle of 348,218 `(ms, path)` pairs from 4 map tasks in 4 runs and in 40, CPU 3 | 323.08–325.67 ms (4 runs), 515.98–518.79 ms (40) | 21.27 and 27.13 ms (est.) | 130.92–133.29 and 203.75–206.89 ms, a stable block-wise merge; 66.50–66.76 ms with a block index | [050](perf/050-range-reader.md) |
| `7e9a4c1` | `run_task` on the reference job's first two stages over the 16 MiB slice: 4 map tasks into 4 partitions, then 4 reduce tasks, in this process, CPU 3 | map 228.58–231.88 ms, reduce 33.99–34.49 ms | 16.82 and 3.73 ms (est.) | 130.17–130.52 and 16.08–16.40 ms, hand-written tasks | [051](perf/051-stage-task.md) |
| `46c8fd8` | `run_stages` on the reference job's counts over the 16 MiB slice, in this process: 4 tasks a stage, 4 partitions, 64 MiB budget, CPU 3 | 261.21–263.93 ms, 3.52 MiB peak allocated; `run_local` 321.41–322.36 ms, 149.23 MiB | 20.54 ms (est.) | 140.02–143.50 ms, hand-written tasks | [052](perf/052-run-stages.md) |
| `e8a59c0` | `run_stages` in this process over the 16 MiB slice: a sort of 348,218 rows, a join of 99,375 errors with counts, the reference job; CPU 3 | sort 1,051.77–1,080.51 ms (54.21 MiB peak); join 837.39–843.41 ms (16.92 MiB); reference 266.39–269.16 ms (3.52 MiB) | sort 50.0 ms, join 74.5 ms (est.) | sort 782.25–786.24 ms, bounded; join 187.40–190.82 ms in memory; `run_local` 314.57–319.23 ms for the reference | [053](perf/053-join-sort-stages.md) |
| `4028ff7` | The reference job with `sort_by` over the 64 MiB file (1,400,000 rows), 4 tasks, 4 partitions, 64 MiB budget, CPUs 2–5 | 4 workers 368.32–375.85 ms; 2 workers 633.23–644.55; in this process 1,121.63–1,142.88; workers peak at 28.0–28.3 MiB RSS | 24.01 ms on 4 cores, 82.62 on one (est.) | 229.81–232.28 ms on a `multiprocessing` pool of 4; 624.43–657.37 in this process | [054](perf/054-stages-on-workers.md) |
| `45b62f0` | `Dataset.write` of the reference job and `collect` of the 399,678 error rows over the 64 MiB file, 4 workers, CPUs 2–5 | write 361.98–370.54 ms; collect `Row`s 1,270.33–1,289.82 ms, tuples 637.76–648.79, this process 782.08–802.85 | write 24.01 ms, collect 63.52 ms (est.) | write: `run_stages` direct 365.16–374.24 ms; collect: 649.55–658.50 ms, tuples on a `multiprocessing` pool | [055](perf/055-collect-and-write.md) |
| `808454e` | `collect` of the 399,678 error rows of the 64 MiB file as `Row`s, 4 workers, CPUs 2–5, A/B against `45b62f0` | 815.41–823.44 ms, against 1,276.43–1,286.62 before | 63.52 ms (est.) | 659.31–663.76 ms, tuples on a `multiprocessing` pool | [056](perf/056-row-packing.md) |
| `fb65d11` | 2,000 maps of one tiny task per worker, 1 and 4 workers, CPU 2 and separate cores, A/B against `be3516e` | 16.90–17.41 and 28.28–28.36 µs a map, against 24.45–25.08 and 40.41–41.75 before | 3.88 and 10.64 µs (est.) | 11.93–12.52 and 19.07–19.08 µs, raw dispatcher with one selector | [057](perf/057-pool-selector.md) |
| `fb65d11` | The reference job on the 64 MiB file, 4 workers, CPUs 2–5 | 354.91–358.77 ms, as before (352.28–356.47) | 24.01 ms | 224.71–225.14 ms, record 054's, interleaved | [057](perf/057-pool-selector.md) |
| `107d069` | SIGKILL of an idle worker until its death is reported, reaped and replaced; pool of 4, CPUs 2–5 | 698.5–717.0 µs a death | about 330 µs (est.) | 429.4–437.4 µs, kill, `waitpid` and fork in CPython | [058](perf/058-worker-death.md) |
| `30035c3` | The reference job and record 053's join on the 64 MiB file, 4 workers, CPUs 2–5, `Run` against one `map` per stage | reference level (373.34–380.34 against 377.50–379.24 ms); join 1,469.32–1,510.10 against 1,472.51–1,526.13 ms | 24.01 and 85.30 ms (est.) | 231.28–236.36 and 735.53–745.90 ms | [059](perf/059-run-scheduler.md) |
| `fd34186` | `run_stages` through `Run`, reference job and join, 4 workers, A/B against `30035c3` at 94–95 °C | ÷ same-process practical: 1.639–1.689 against 1.640–1.691 (reference), 2.029–2.069 against 2.017–2.073 (join) | 24.01 and 85.30 ms (est.) | 257.49–261.35 and 794.59–810.05 ms | [060](perf/060-stages-through-run.md) |
