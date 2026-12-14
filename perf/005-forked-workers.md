# Perf record 005: forked workers

> **Measured under load.** Seven stuck `ssh-add` processes kept about six of this host's CPUs busy
> during this record. [Record 007](007-quiet-host.md) re-measures its main results on a quiet host:
> absolute times about halved, and the before-and-after comparisons held.

| | |
| --- | --- |
| Measured code | `dagrun/workers.py` at `7f4a4c7` "Fork workers that answer tasks over socket pairs" |
| Commands | `taskset -c 2 python3 -m bench.workers`, run twice (`work/bench-workers-7f4a4c7.txt`); round trips through `serve` with the loop below, run twice (`work/serve-trips-7f4a4c7.txt`, `work/serve-trips-7f4a4c7-run2.txt`) |
| Same-session ideals | `taskset -c 2 work/fork_limits 0`, `8` and `16`, from `bench/fork_limits.c` (`work/fork-limits-7f4a4c7.txt`, plus two more 8 MiB runs in the files above); `work/unix_limits` for the round trip |
| Diagnostics | page faults per life in both processes, and with 4 KiB receive buffers (`work/life_breakdown_7f4a4c7.py`, `work/life-breakdown-7f4a4c7.txt`); `strace -f` of two bare forks and two lives (`work/strace-life-7f4a4c7.txt`); `dis` inside a worker after 2,000 tasks (`work/dis_serve_7f4a4c7.py`, `work/dis-serve-7f4a4c7.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; the benchmark process holds 8.5 MiB of anonymous memory (`RssAnon`) |
| State at start | MemAvailable 4,006–4,013 MiB; swap in use 17,543 MiB; load average 7.1–7.5. Seven `ssh-add` processes, started by the desktop's `gcr-ssh-agent`, each used 72–99% of a CPU when sampled at 06:42. They may run on any CPU, including CPUs 2 and 4 |
| Workloads | A worker's life: 7 timed calls of 200 lives each, with no warm-up call, parent and children on CPU 2. Round trips: 7 timed passes of 10,000 tasks after one warm-up pass, parent on CPU 2 and worker on CPU 4 |

The round-trip loop is `bench.ipc`'s loop, aimed at a worker that `start_worker(abs)` forked on CPU 4:

```python
for i in range(10_000):
    send(sock, (i, -i))  # the worker replies (i, True, abs(-i))
    while not receiver.receive():
        pass
```

## What changed

`start_worker` forks a child that closes the sockets it inherited, runs `serve` and leaves through
`os._exit`. `serve` answers each `(task_id, task)` with `(task_id, True, result)` or
`(task_id, False, traceback)` until end of file. A job pays for a worker's life once, so its fork, exit
and reap are timed whole. Per task, it pays for one round trip.

## Results

| Workload | Run 1 median [min–max] | Run 2 median [min–max] | Child page faults |
| --- | --- | --- | --- |
| Bare `os.fork()` and reap | 986 µs [856–1,198] | 990 µs [893–1,232] | 173, 171 |
| Raw life (practical) | 1,360 µs [1,028–1,390] | 1,192 µs [991–1,376] | 177, 180 |
| `start_worker` life, one task | 1,761 µs [1,471–1,958] | 1,734 µs [1,580–1,957] | 309, 305 |
| Round trip through `serve` | 30.83 µs [30.53–47.16] | 31.27 µs [29.98–32.47] | — |

Each life time is a timed call divided by 200; the faults come from `getrusage(RUSAGE_CHILDREN)`. In
the same session, `bench.ipc` measured 32.12 µs for its framed echo and 23.41 µs for the raw floor.

## Ideal on this host

`bench/fork_limits.c` forks a child that calls `_exit(0)` at once and reaps it, 7 × 1,000 times, after
making a given number of MiB resident:

| Resident | Median [min–max] | Faults per fork |
| --- | --- | --- |
| 0 MiB | 146.4 µs [105.2–153.1] | parent 2.0, child 11.0 |
| 8 MiB | 402.1 µs [323.9–407.1] | parent 2.0, child 11.0 |
| 16 MiB | 643.6 µs [600.5–742.6] | parent 2.0, child 37.5 |

Two earlier 8 MiB runs this session gave medians of 400.3 and 422.0 µs. The 16 MiB child's extra
faults are unexplained. Each resident page adds (402.1 − 146.4) ÷ 2,048 = 0.125 µs or
(643.6 − 146.4) ÷ 4,096 = 0.121 µs, so this host's fork costs about 146 µs plus 31–32 µs per resident
MiB (an estimate from three sizes).

- **A worker's life (estimate):** a C fork at 8 MiB plus a C round trip of this session,
  402.1 + 9.36 = **411 µs**. It is a sum of two measurements, not one program.
- **Round trip:** **9.36 µs** [8.81–9.91] from `work/unix_limits`, 7 × 100,000 round trips.

## Practical in CPython

- **Life:** the raw life with a socket pair, `os.fork()`, one `sendall` and `recv` each way,
  `os._exit(0)` and `os.waitpid`: 1,360 and 1,192 µs.
- **Round trip:** `bench.ipc`'s raw floor, which pickles over plain `send`/`recv`: 23.41 µs.

## Gap

| Comparison | Run 1 | Run 2 |
| --- | --- | --- |
| life: ours ÷ practical | 1,761 ÷ 1,360 = **1.29×** | 1,734 ÷ 1,192 = **1.45×** |
| life: ours ÷ ideal (estimate) | 1,761 ÷ 411 = **4.3×** | 1,734 ÷ 411 = **4.2×** |
| round trip: ours ÷ practical | 30.83 ÷ 23.41 = **1.32×** | 31.27 ÷ 23.41 = **1.34×** |
| round trip: ours ÷ ideal | 30.83 ÷ 9.36 = **3.3×** | 31.27 ÷ 9.36 = **3.3×** |

`serve` adds nothing measurable to a round trip: 30.83–31.27 µs against 32.12 µs for `bench.ipc`'s
framed echo in the same session, and 31.09–31.70 µs in record 004.

## Where a worker's life goes

Medians of 7 × 200 lives in two rounds (`work/life-breakdown-7f4a4c7.txt`):

| Variant | Time | Parent faults | Child faults |
| --- | --- | --- | --- |
| Bare fork | 924, 1,102 µs | 23.1, 23.1 | 173.0, 177.0 |
| Raw life | 1,263, 1,196 µs | 80.1, 85.1 | 174.0, 178.5 |
| `start_worker` life | 1,799, 1,720 µs | 161.1, 159.1 | 315.0, 314.0 |
| The same with 4 KiB receive buffers | 1,491, 1,503 µs | 99.0, 97.0 | 252.0, 249.0 |

**Even a bare Python fork is 2.5× a C fork** (986 ÷ 402.1 = 2.45; 990 ÷ 402.1 = 2.46). Before
`os.fork()` returns in the child, CPython resets its locks and thread state and runs the at-fork hooks
of `threading` and of `random`, which reseeds with a 32-byte `getrandom`; `strace` shows that call only
when `random` is imported. Each write to a page still shared with the parent copies it. The child
takes 160–166 more faults than a C child and the parent 21 more. At the 2.18 µs first-touch rate, a
proxy since a copy-on-write fault copies a page instead of zeroing one, that is about 400 µs
(estimate). After every fork the parent also opens and reads `/proc/self/stat` to count threads:
`openat`, `fstat`, `read`, two `lseek` and `close`. CPython 3.12 added this check for its warning
against forking a multi-threaded process.

**The receive buffers explain about half of the gap to the raw life.** `bytearray(256 KiB)` zero-fills
64 new pages in each process. With 4 KiB buffers, lives took 217–308 µs less and 125–127 fewer faults,
as record 004 predicted (64 × 2.18 µs ≈ 0.14 ms per buffer). The other 228–307 µs comes with 82–97
more faults: running `serve`, `receive`, `send` and pickle in the child writes to more shared pages,
through reference counts and the specialization counters inside code objects. At 2.18 µs, those
faults cost about 180–210 µs (estimate). A life makes 29 system calls, 18 in the parent and 11 in the
child, against 16 for a bare fork. At no more than a few µs each (estimate), they are a small share.

**Not worth fixing now.** A job forks each worker once, so four workers cost about 4 × 1.75 = 7 ms per
job (an estimate). For scale, one core spends 369–386 ms just reading the 256 MiB input's lines
(record 002).

## Bytecode

`dis.dis(serve, adaptive=True)`, run inside a worker after 2,000 tasks. The handler there was a Python
function, so its call specialized to `CALL_PY_EXACT_ARGS`.

```
35  NOP                                       # while True: no test, only a jump back
36  NOP                                       # try: costs nothing on entry
37  LOAD_FAST_BORROW (receiver); LOAD_ATTR_METHOD_WITH_VALUES (receive); CALL_PY_EXACT_ARGS 0
    STORE_FAST (tasks)
40  LOAD_FAST (tasks); GET_ITER; FOR_ITER_LIST; UNPACK_SEQUENCE_TWO_TUPLE
    STORE_FAST_STORE_FAST (task_id, task)
41  NOP                                       # the inner try
42  LOAD_GLOBAL_MODULE (send); LOAD_FAST_LOAD_FAST (sock, task_id); LOAD_CONST_IMMORTAL (True)
    LOAD_FAST (handler); PUSH_NULL; LOAD_FAST (task); CALL_PY_EXACT_ARGS 1; BUILD_TUPLE 3
    CALL_PY_EXACT_ARGS 2; POP_TOP; JUMP_BACKWARD_NO_JIT (to FOR_ITER_LIST)
ExceptionTable: line 37 -> the EOFError handler; line 42 -> the Exception handler
```

- Since CPython 3.11, a `try` compiles to a `NOP`. The exception table maps the guarded instructions
  to their handlers, which run only when something raises.
- A task costs 15 of `serve`'s own instructions, from `FOR_ITER_LIST` to `JUMP_BACKWARD_NO_JIT`; each
  `receive()` call adds about a dozen. `receive` and `send` run their own, as listed in records 003 and 004.
- `start_worker` runs once per worker, so it stays unspecialized. Its `finally` body,
  `os._exit(status)`, is compiled twice: once on the normal path and once in the exception handler.

## Next steps

1. **Fork workers early.** The coordinator loop and parallel word count come next. Each MiB resident
   in the coordinator adds 31–32 µs to every fork in C, before the child copies a page, so the pool
   should fork before the coordinator reads any input.
2. **Small receive buffers, if workers ever fork often.** 4 KiB buffers would save 0.2–0.3 ms per
   life. Speculation and recovery fork rarely, so this waits.

## Résumé impact

None yet. Worker numbers enter a bullet once the parallel word count runs.
