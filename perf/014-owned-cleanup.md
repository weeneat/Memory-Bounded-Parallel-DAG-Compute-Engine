# Perf record 014: cleaning up when a coordinator ends

| | |
| --- | --- |
| Measured code | `owned()` in `dagrun/segments.py` at `8411049` "Delete a coordinator's segments however it ends" |
| Commands | `taskset -c 3 python3 work/owned_8411049.py`, run twice (`work/owned-8411049.txt`). An earlier run without the 2 ms wait before `kill` is kept in `work/owned-8411049-race.txt`. `python3 work/signal_race_8411049.py` (`work/signal-race-8411049.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3 for both processes, except in the race script |
| State at start | 13:13–13:22. Load average 0.01–0.06; MemAvailable about 3,790 MiB; swap in use 17,523 MiB. `top` showed nothing busy, and no `ssh-add`. `/dev/shm` held one other entry |
| Workloads | (A) A forked coordinator inside `owned()` makes 1,000 segments of 64 KiB (62.5 MiB) and sleeps. The parent waits 2 ms, sends a signal, and times from `kill` until the child is reaped and none of its segments is left. 7 timings per case, cases interleaved. (B) `with owned(): pass`, 10,000 times × 7, with nothing to sweep or delete |

## Results

From `kill` until the child is reaped and its segments are gone, for run 1 / run 2:

| Case | Median [range] | Ideal (estimate) | Practical | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- | --- | --- | --- |
| `SIGTERM`, `owned()`, 1,000 segments | **7.379 / 7.483 ms** [7.362–8.053] | about 6.2 ms | 6.840 / 6.826 ms | **1.08× / 1.10×** | **1.19× / 1.21×** |
| `SIGINT`, `owned()`, 1,000 segments | 7.469 / 7.414 ms [7.322–8.588] | about 6.2 ms | 6.840 / 6.826 ms | 1.09× / 1.09× | 1.20× / 1.20× |
| `SIGKILL`, then the next startup's `sweep()` | 7.607 / 7.699 ms [7.553–7.953] | about 6.2 ms | 6.840 / 6.826 ms | 1.11× / 1.13× | 1.23× / 1.24× |
| `SIGTERM`, `owned()`, no segments | 0.445 / 0.467 ms [0.423–0.558] | under 0.2 ms | 0.417 / 0.425 ms | 1.07× / 1.10× | over 2× |

| `with owned(): pass` | Median [range] |
| --- | --- |
| Entering and leaving, nothing to delete | **9.00 / 8.93 µs** [8.75–9.22] |
| `os.listdir("/dev/shm")` alone | 1.89 / 1.87 µs |
| `signal.signal(SIGTERM, SIG_DFL)` alone | 0.529 / 0.525 µs |

## Ideal on this host

- **Deleting 1,000 segments of 64 KiB:** 5.95–6.20 ms, from perf/000's row for deleting `/dev/shm`
  files (record 013's C program).
- **Delivering the signal, ending the process and reaping it (estimate):** under 0.2 ms. perf/000's
  C fork, exit and reap of a process with 8 MiB resident takes 195 µs in all, and ending the process
  is only part of that.
- **Sum (estimate): about 6.2 ms.** The same holds for `SIGKILL` followed by a sweep, since the kernel
  frees the same pages either way.

## Practical in CPython

The cheapest Python that does the same work installs a `SIGTERM` handler that deletes the segments
itself and exits at once:

- it lists `/dev/shm` relative to an open directory descriptor;
- it calls `os.unlink(name, dir_fd=fd)` on each name with the prefix;
- it calls `os._exit(128 + signum)`.

It took 6.840 / 6.826 ms. It is a fair floor, not a design to copy: a handler that deletes segments
can run at any point in the coordinator, perhaps while it creates one (PROGRESS entry 61).

## Where the time goes

- **Deleting is almost all of it.**
  - Ours takes 0.54–0.66 ms more than the practical for 1,000 segments, 0.54–0.66 µs a segment.
  - That is the overhead of `delete()` that record 013 found: 0.36–0.60 µs a segment, mostly
    `os.path.join` and the prefix built for every name.
  - Unwinding through the `finally` costs about 0.03–0.04 ms: the gap with no segments, 0.445 −
    0.417 and 0.467 − 0.425.
- **`SIGINT` and `SIGTERM` cost the same.** Python raises `KeyboardInterrupt` for one and our handler
  raises `SystemExit` for the other, and both unwind through the same `finally`.
- **A crash only moves the work.** After `SIGKILL` the next coordinator's sweep frees the same pages:
  7.6–7.7 ms, against 7.4–7.5 ms for a clean `SIGTERM`. The sweep lists `/dev/shm` once more and checks
  the dead pid.
- **The fixed cost, 9 µs a run, is spent once per coordinator:**
  - two listings, one in `sweep()` and one in `delete()`: 2 × 1.9 µs;
  - two `signal.signal` calls: 2 × 0.53 µs;
  - matching the names, and entering and leaving the generator-based context manager: the remaining
    about 4 µs (an estimate by subtraction).

## A finding: a signal that arrives just before a blocking call waits for the call to end

The first run sent the signal as soon as the child wrote "ready", without the 2 ms wait.
- **Two timings took 60 s,** out of 28 with `SIGTERM` and none of 7 with `SIGINT`: one with `owned()`
  and one with the practical handler (`work/owned-8411049-race.txt`).
- **The child had handled the signal only when its `time.sleep(60)` ended.**

### Why it happens

- **CPython's C handler only records the signal.** The Python handler runs when the interpreter next
  checks for recorded signals between bytecodes.
- **A blocking call that starts after the signal arrived is not interrupted,** because the kernel has
  already delivered that signal. So it waits for its own end.

### How often (`work/signal_race_8411049.py`)

The child installs `owned()`'s handler, writes "ready" and blocks for 0.5 s. The parent sends
`SIGTERM` as soon as it reads "ready". 200 trials each:

| The child blocks in | Both on CPU 3 | Parent on CPU 2, child on CPU 3 |
| --- | --- | --- |
| `time.sleep` | 0 late | 101–109 late |
| `time.sleep`, one Python call deeper | 0 late | 116 late |
| `selectors` (`epoll_wait`) on a pipe that never becomes readable | 0 late | 1 late |

- **Waiting 2 ms before `kill` removes it:** 0 late of 100, against 55 of 100 without the wait
  (`work/signal_race_delay_8411049.py`). That is why the timings above wait.
- **The tests' own setup was never late:** 0 of 200 coordinators, unpinned, as
  `tests/test_segments.py` runs them (`work/signal_race_tests_8411049.py`).

### What it means for the engine

- **The coordinator blocks in `epoll_wait`** inside `Pool.map`. A `SIGTERM` or Ctrl-C that lands just
  before that call would be handled only when a worker next replies, which can be minutes away during
  long tasks.
- **The window is short:** one trial in 200, even when the signal is timed against the call.
- **The fix is the one asyncio uses.** `signal.set_wakeup_fd` makes the C handler also write the
  signal number to a socket. With that socket registered in the coordinator's selector, `epoll_wait`
  returns at once even for a signal that arrived just before it.

## Decisions and next steps

1. **Keep `owned()` as it is.** A clean `SIGTERM` or Ctrl-C ends a coordinator holding 1,000 segments
   in 7.4–7.5 ms, 1.08–1.10× the practical. Its fixed cost of 9 µs a run does not matter.
2. **Add a wakeup socket to the coordinator's event loop,** with `signal.set_wakeup_fd`, when
   milestone 3 writes that loop. Until then a signal can, rarely, wait for the next reply from a worker.
3. **The two savings from record 013 apply here too.** Building the prefix once and dropping
   `os.path.join` would save up to 0.3 ms per 1,000 segments.

## Résumé impact

The milestone 2 check about leftovers now passes for a coordinator under `owned()`: no `dagrun-*`
entry is left after a normal end, an error, Ctrl-C or `SIGTERM`, and the next startup sweeps what a
`SIGKILL` left. The pool bullet can say so. These numbers support it: a coordinator ended by
`SIGTERM` deletes 1,000 segments of 64 KiB in 7.4–7.5 ms, within 1.1× of the cheapest Python.
