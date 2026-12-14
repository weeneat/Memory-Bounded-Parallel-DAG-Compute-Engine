# Project ledger

## Résumé bullets

Each bullet rests on evidence recorded below. A number enters only after a perf record measures it.

- Designed a single-host parallel DAG engine in Python, specifying zero-copy shared-memory shuffles,
  kernel-enforced worker memory caps, external merge sort and lineage-based recovery.
- Built a per-commit performance ledger that measures each engine change against this laptop's
  hardware ceilings (8.4 GB/s page-cache reads; DRAM bandwidth that saturates near 18.8 GB/s with
  just two cores) and against the fastest equivalent CPython loop, tracing each gap through bytecode,
  system calls and page faults.
- Profiled and fixed two hot paths: line input became 3.3–3.7× faster (230 → 66–69 ns a line, within
  1–12% of CPython's fastest line loop) by moving per-line Python work into per-block work, and
  coordinator–worker round trips 1.7× faster (52 → 31 µs) after `strace` showed glibc mapping and
  unmapping a 256 KiB buffer on every `recv()`.

## Milestones

| Milestone | Status | Evidence |
| --- | --- | --- |
| Project design | Done | DESIGN.md follows one log line from a lazy pipeline through a map task, a `/dev/shm` shuffle, an external merge and a worker crash, and defines a check for each milestone. |
| Vertical slice | In progress | Newline-aligned input splits (commit 3); line reading within 1–12% of the CPython floor (commit 6); framed messages over socket pairs (commit 8). |
| Zero-copy and caps | Planned | — |
| Spill and external sort | Planned | — |
| DAG and stages | Planned | — |
| Lineage and speculation | Planned | — |
| Measure and present | Planned | — |

## Commits

Each entry gives the change, the decision with the alternatives it rejected, the verification and the
perf record. Commits that leave `dagrun/` unchanged have no perf record.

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

## Benchmarks

Every result names its commit, command, workload and the memory state at its start.

| Commit | Workload | Measured | Ideal | Practical | Record |
| --- | --- | --- | --- | --- | --- |
| `9661607` | Read 256 MiB (5.58 M lines) as 4 ranges, warm cache, 1 CPU | 1,282–1,306 ms, 230–234 ns a line | 36.2 ms | 324–361 ms | [001](perf/001-input-splits.md) |
| `3802b90` | The same | 369–386 ms, 66–69 ns a line | 36.2 ms | 344–366 ms | [002](perf/002-block-reads.md) |
| `2b9419b` | Round trip of a 68-byte task frame between CPUs 2 and 4 | 52.3–52.9 µs | 10.0 µs | 22.8–23.6 µs | [003](perf/003-ipc-frames.md) |
| `2b9419b` | One 64 MiB message between CPUs 2 and 4 | 183.7–184.9 ms | 17.6 ms reused, 53.3 ms new (est.) | 17.1–17.9 ms reused, 67.9–68.4 ms new | [003](perf/003-ipc-frames.md) |
| `6946f85` | Round trip of a 68-byte task frame between CPUs 2 and 4 | 31.1–31.7 µs | 9.09 µs (same session) | 22.5 µs | [004](perf/004-reused-receive-buffer.md) |
| `6946f85` | One 64 MiB message between CPUs 2 and 4 | 181.8–184.8 ms | 16.7 ms reused, 52.4 ms new (est.) | 15.7–17.4 ms reused, 65.5–68.6 ms new | [004](perf/004-reused-receive-buffer.md) |
