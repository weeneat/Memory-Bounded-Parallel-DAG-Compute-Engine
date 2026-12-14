# Perf record 006: a pool of forked workers

| | |
| --- | --- |
| Measured code | `dagrun/scheduler.py` at `9ffd0c2` "Run tasks on a pool of forked workers" |
| Command | `python3 -m bench.scheduler`, run twice (`work/bench-scheduler-9ffd0c2.txt`); a trial run is in `work/bench-scheduler-9ffd0c2-try.txt` |
| Same-session ideals | `work/unix_limits`: the C round trip and the parent's CPU time per round trip (`work/limits-9ffd0c2.txt`); each core's speed alone and with 1, 2 and 4 cores busy (`work/spin_cores_9ffd0c2.py`, `work/spin-cores-9ffd0c2.txt`) |
| Practical baselines | a raw-socket dispatcher (`work/raw_dispatch_9ffd0c2.py`, `work/raw-dispatch-9ffd0c2.txt`); free-running forks, alternated with the pool (`work/shares_ab_9ffd0c2.py`, `work/shares-ab-9ffd0c2.txt`) |
| Diagnostics | `dis` of `Pool.map` in the coordinator after three maps of 2,000 tasks (`work/dis_map_9ffd0c2.py`, `work/dis-map-9ffd0c2.txt`); `bench.ipc` and round trips through `serve` in the same session (`work/limits-9ffd0c2.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; coordinator on CPU 2, workers on CPUs 4, 3, 5 and 1, which are separate physical cores |
| State at start | Quiet: the seven stuck `ssh-add` processes of record 005 were stopped at 07:01, and the load average was 0.2–0.7. MemAvailable 4,060–4,078 MiB; swap in use 17,531 MiB |
| Workloads | 10,000 tiny tasks `("tiny", i)`; 64 CPU-bound tasks of 200,000 interpreter loop steps each, 5.1–5.4 ms on one core; the same 64 spins as one task per worker. Each takes 7 timed calls with no warm-up call |

## What changed

`Pool(handler, n)` forks n workers. `map(tasks)` registers every worker's socket with one
`selectors.DefaultSelector`, which is epoll on Linux. It sends a task to each idle worker, waits until
some socket is readable, collects the replies and refills the workers that are idle again. Each worker
has at most one task in flight.

## Results

| Workload | Workers | Run 1 median [min–max] | Run 2 median [min–max] |
| --- | --- | --- | --- |
| Tiny task | 1 | 15.78 µs [15.69–15.99] | 15.68 µs [15.62–15.85] |
| | 2 | 7.75 µs [7.47–8.07] | 8.05 µs [7.89–8.14] |
| | 4 | 5.79 µs [5.57–6.06] | 5.90 µs [5.73–6.17] |
| 64 spins, one task each | 1 | 365.9 ms [364.4–366.9] | 383.4 ms [382.4–384.9] |
| | 2 | 186.1 ms [185.5–186.5] | 185.4 ms [183.6–187.2] |
| | 4 | 95.2 ms [92.7–97.0] | 93.7 ms [93.0–94.0] |
| 64 spins, one task per worker | 1 | 352.6 ms [351.3–356.8] | 364.9 ms [363.8–380.0] |
| | 2 | 181.0 ms [180.1–183.5] | 182.4 ms [181.2–190.1] |
| | 4 | 92.8 ms [91.5–95.4] | 92.2 ms [91.8–93.8] |
| 64 spins in the coordinator itself | — | 345.6 ms [344.1–350.4] | 354.1 ms [353.5–354.7] |

During the tiny tasks, the coordinator used 9.01 and 9.01 µs of CPU per task with one worker, 7.20 and
7.37 µs with two, and 5.81 and 5.92 µs with four.

**Speedup.** Four workers ran the 64 spins 345.6 ÷ 95.2 = **3.6×** and 354.1 ÷ 93.7 = **3.8×** faster
than the coordinator alone; two workers ran them 1.9× faster (345.6 ÷ 186.1 = 1.86; 354.1 ÷ 185.4 = 1.91).

## Ideal on this host

- **Tiny task, one worker:** the C round trip, **3.87 µs** [3.86–3.90].
- **Tiny task, two or four workers (estimate):** the coordinator must send and receive every task, which
  costs the C parent **2.65 µs** [2.64–2.66] of CPU per round trip. That bounds the coordinator at 2.65 µs
  per task, however many workers wait. A C coordinator would also call `epoll_wait`, but could take
  several replies per call.
- **CPU-bound (estimate):** 64 ÷ n spins × the time per spin with n cores busy. Alone, CPUs 3, 5 and 1
  take 5.12–5.16 ms per spin and CPUs 2 and 4 take 5.32–5.39 ms. With 1, 2 and 4 cores busy, the medians
  are 5.35, 5.435 and 5.505 ms, because the clock falls from 4.35–4.50 GHz to 4.27–4.30 GHz. So the
  ideal is 64 × 5.35 = **342.4 ms**, 32 × 5.435 = **173.9 ms** and 16 × 5.505 = **88.1 ms**, assuming
  every worker finishes at once.

## Practical in CPython

- **Tiny tasks:** the same loop with raw pickles and one `recv` per message, which only works because
  messages are tiny and one is in flight per worker: **12.04 µs** [11.55–12.35], **5.98 µs** [5.50–6.52]
  and **4.47 µs** [4.23–4.57] per task for 1, 2 and 4 workers. Its coordinator used 7.17, 5.54 and
  4.43 µs of CPU per task.
- **CPU-bound:** n pinned forks that each run a fixed share, timed from the first fork to the last reap:
  **178.0 ms** for two (both A/B runs) and **91.2 and 93.3 ms** for four. For one worker the practical
  is the coordinator running the spins itself: 345.6 and 354.1 ms.

## Gap

| Workload | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| Tiny, 1 worker | 15.78 ÷ 12.04 = **1.31×**; 15.68 ÷ 12.04 = **1.30×** | 15.78 ÷ 3.87 = **4.1×**; 15.68 ÷ 3.87 = **4.1×** |
| Tiny, 2 workers | 7.75 ÷ 5.98 = **1.30×**; 8.05 ÷ 5.98 = **1.35×** | 7.75 ÷ 2.65 = **2.9×**; 8.05 ÷ 2.65 = **3.0×** (estimate) |
| Tiny, 4 workers | 5.79 ÷ 4.47 = **1.30×**; 5.90 ÷ 4.47 = **1.32×** | 5.79 ÷ 2.65 = **2.2×**; 5.90 ÷ 2.65 = **2.2×** (estimate) |
| 64 spins, 1 worker | 365.9 ÷ 345.6 = **1.06×**; 383.4 ÷ 354.1 = **1.08×** | 365.9 ÷ 342.4 = **1.07×**; 383.4 ÷ 342.4 = **1.12×** |
| 64 spins, 2 workers | 186.1 ÷ 178.0 = **1.05×**; 185.4 ÷ 178.0 = **1.04×** | 186.1 ÷ 173.9 = **1.07×**; 185.4 ÷ 173.9 = **1.07×** |
| 64 spins, 4 workers | 95.2 ÷ 91.2 = **1.04×**; 93.7 ÷ 93.3 = **1.00×** | 95.2 ÷ 88.1 = **1.08×**; 93.7 ÷ 88.1 = **1.06×** |

## Where the time goes

**With four workers, the coordinator is the bottleneck for tiny tasks.** Its CPU time per task equals
the wall time per task: 5.81 µs against 5.79 µs, and 5.92 against 5.90. Its CPU time per task also falls
as workers are added, from 9.0 to 7.2–7.4 to 5.8–5.9 µs. With one worker it sleeps in `epoll_wait`
before every reply and pays for each wakeup. With four, replies are usually waiting, so `epoll_wait`
returns at once, often with several sockets ready.

**Framing costs 1.4–1.8 µs of coordinator CPU per task** (9.01 − 7.17 = 1.84; 7.20–7.37 − 5.54 =
1.66–1.83; 5.81–5.92 − 4.43 = 1.38–1.49). That is `send`'s header and `Receiver`'s buffer handling,
plus `map`'s own bookkeeping. With one worker, the worker's side costs about as much again: 15.7 against
12.0 µs per round trip. `map` adds about 0.5 µs to a bare round trip through `serve` (15.15 µs, same
session).

**CPU-bound tasks barely notice dispatch.** Each task costs its worker one round trip of idle time:
64 × 15.7 µs ≈ 1.0 ms spread over the workers, 0.3% of the run (calculation). The measured 0–5% over
the practical is larger than that and was not isolated. The likely causes are an uneven finish across
cores of slightly different speeds, and clock drift between runs (an estimate): the coordinator's own
64 spins took 345.6 ms in run 1 and 354.1 ms in run 2. Alternating one task per worker in the pool
with free-running forks under the same conditions put the pool 1.8–3.9% behind (92.9 against 91.2
and 96.8 against 93.3 ms on four cores; 181.9 and 181.2 against 178.0 ms on two), even though the
forks paid for fork and reap. That too is unexplained.

## Bytecode

`dis.dis(Pool.map, adaptive=True)` in the coordinator after three maps of 2,000 tasks:

```
38  LOAD_FAST_BORROW (todo); TO_BOOL_LIST; POP_JUMP_IF_TRUE ... CALL_LEN 1; ... CALL_LEN 1; COMPARE_OP_INT (<)
39  LOAD_FAST_BORROW (todo); TO_BOOL_LIST; POP_JUMP_IF_FALSE; LOAD_FAST_BORROW (idle); TO_BOOL_LIST; ...
40  LOAD_GLOBAL_MODULE (send); LOAD_FAST_BORROW (idle); LOAD_ATTR_METHOD_NO_DICT (pop)
    CALL_METHOD_DESCRIPTOR_FAST 0; LOAD_FAST_BORROW (todo); LOAD_ATTR_METHOD_NO_DICT (pop)
    CALL_METHOD_DESCRIPTOR_FAST 0; CALL_PY_EXACT_ARGS 2; POP_TOP
41  LOAD_FAST_BORROW (selector); LOAD_ATTR_METHOD_WITH_VALUES (select); CALL_PY_GENERAL 0; GET_ITER
    FOR_ITER_LIST; UNPACK_SEQUENCE_TWO_TUPLE; STORE_FAST_STORE_FAST (key, _)
42  LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (workers); LOAD_FAST_BORROW (key); LOAD_ATTR (fileobj)
    BINARY_OP_SUBSCR_DICT; LOAD_SMALL_INT 1; BINARY_OP_SUBSCR_TUPLE_INT
    LOAD_ATTR_METHOD_WITH_VALUES (receive); CALL_PY_EXACT_ARGS 0; GET_ITER; FOR_ITER_LIST
    UNPACK_SEQUENCE_TUPLE 3; STORE_FAST_STORE_FAST (task_id, ok); STORE_FAST (value)
43  LOAD_FAST_BORROW (ok); TO_BOOL_BOOL; POP_JUMP_IF_TRUE
45  LOAD_FAST_BORROW_LOAD_FAST_BORROW (value, results); LOAD_FAST_BORROW (task_id); STORE_SUBSCR_LIST_INT
46  LOAD_FAST_BORROW (idle); LOAD_ATTR_METHOD_NO_DICT (append); LOAD_FAST_BORROW (key); LOAD_ATTR (fileobj)
    CALL_LIST_APPEND 1; POP_TOP; JUMP_BACKWARD_NO_JIT
```

- One task with one worker runs about 70 of `map`'s own instructions (counted from the listing), plus
  `send`, `receive` and `selector.select`.
- `key.fileobj` stays a generic `LOAD_ATTR`. A `SelectorKey` is a named tuple, and this access did not
  specialize.
- `select()` and `register()` take default arguments, so their calls specialize only to
  `CALL_PY_GENERAL`. `EpollSelector.select` is itself Python code that builds a list of `(key, events)`
  pairs on every call.
- `idle.append(...)` became `CALL_LIST_APPEND`, and `results[task_id] = value` became
  `STORE_SUBSCR_LIST_INT`.

## Next steps

1. **Parallel word count**, the milestone 1 check, on this pool.
2. **Not now:** two tasks in flight per worker would hide the 15.7 µs gap between a worker's tasks, and
   calling `select.epoll` directly would skip the Python layer of `selectors`. Both matter only for tasks
   shorter than about a millisecond. The word count's tasks run for tens of milliseconds.

## Résumé impact

A parallel speedup now has a record: four workers ran CPU-bound tasks 3.6–3.8× faster than one process,
within 0–4% of free-running processes doing the same work.
