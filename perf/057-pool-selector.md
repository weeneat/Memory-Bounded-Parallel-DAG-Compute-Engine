# Perf record 057: one selector per pool

| | |
| --- | --- |
| Measured code | `dagrun/scheduler.py` `Pool.answers` and `Pool.map` at `fb65d11` "Keep one selector in the pool and let callers wait for answers", loaded from `work/code-fb65d11`, against `be3516e`, whose `dagrun/` is `808454e`'s, from `work/code-808454e` |
| Command | From the repository root: `python3 -u work/answers_probe_fb65d11.py`, with `CODE` unset (the practical), `CODE=work/code-808454e`, `CODE=work/code-fb65d11`, the same two again, then unset again (`work/answers-probe-fb65d11.txt`). Then twice each, alternately, the practical with its added cases and `CODE=work/code-fb65d11 taskset -c 2-5 python3 -u work/practical_ref_057.py` (`work/answers-practical-fb65d11.txt`). Then the practical twice more with a case that makes a selector it does not use (`work/answers-unused-fb65d11.txt`) |
| Ideal | Record 000's: an AF_UNIX round trip of 3.88 µs, of which the parent spends 2.66 µs of CPU; record 054's 24.01 ms for the reference job on 4 cores |
| Practical baseline | Record 006's raw dispatcher (raw pickles, one `recv` per message) over its own forked workers, keeping one selector; record 054's hand-written tasks on a `multiprocessing` fork pool of 4 for the reference job |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4. The coordinator is on CPU 2 and the workers on CPUs 4, 3, 5 and 1, separate physical cores, as in record 006. For the reference job, the whole process is on CPUs 2–5, as in record 054 |
| State | 2026-12-15 07:36:43: load 0.05, 840 tasks, MemAvailable 2,115 MiB, package 57 °C. `top` showed nothing busy and no spinning `ssh-add`. During the runs the package went from 52 to 93 °C and the load to 1.08 |
| Workload | **Tasks are record 006's `("tiny", i)`, answered with `i`.** With 1 and 4 workers: **one map of 10,000 tasks** (time per task) and **2,000 maps of one task per worker** (time per map). Then **the reference job on 4 workers** through `run_stages`, over the 64 MiB `work/access-64MiB-seed7.csv` (1.4 M rows), each run in a new directory under `work/`, removed afterwards. Each case has one untimed call, then 7 timed runs with `gc.collect()` before each. The coordinator's CPU time is from `time.process_time()` |

## What changed

Before, every `map` call made a `selectors.DefaultSelector` (an epoll instance), registered each worker's
socket with it and closed it on return. Now `Pool.__init__` makes one after the forks, and `answers()` waits
on it. Each answer becomes `(key.fileobj, *answer)`: `BUILD_LIST`, `LIST_EXTEND` and
`CALL_INTRINSIC_1 (INTRINSIC_LIST_TO_TUPLE)` in `dis`. That costs 68 ns in `timeit` on CPU 3, against 29.2 ns
for indexing the three fields. With one more method call per wait, that is about 0.1 µs added per answer
(an estimate).

## Results

Medians in µs, [min–max] of 7 runs, in time order (before, after, before, after):

| Workload | Workers | Before | After | Before | After |
| --- | --- | --- | --- | --- | --- |
| Per map of one task per worker | 1 | 25.08 [24.78–25.61] | 17.41 [17.07–18.93] | 24.45 [24.19–25.84] | 16.90 [16.67–17.24] |
| | 4 | 41.75 [41.39–44.06] | 28.28 [28.01–30.07] | 40.41 [40.28–41.66] | 28.36 [27.90–28.53] |
| Coordinator CPU per map | 1 | 17.98 | 10.20 | 17.51 | 10.04 |
| | 4 | 39.75 | 26.56 | 38.41 | 26.59 |
| Per task, one map of 10,000 | 1 | 15.83 [15.43–16.03] | 15.94 [15.73–16.00] | 15.19 [14.90–15.49] | 15.82 [15.75–15.98] |
| | 4 | 5.94 [5.85–6.01] | 5.82 [5.78–5.95] | 5.65 [5.56–5.83] | 5.98 [5.86–6.02] |
| Reference job, ms | 4 | 352.28 [351.34–354.52] | 354.91 [353.42–358.73] | 356.47 [355.82–357.41] | 358.77 [357.38–360.25] |

- **A map of one task per worker** is 1.44–1.45× as fast with 1 worker (25.08 / 17.41 = 1.44 and
  24.45 / 16.90 = 1.45) and 1.42–1.48× with 4 (40.41 / 28.36 = 1.42 and 41.75 / 28.28 = 1.48).
  - It saves 7.55–7.67 µs a map with 1 worker and 12.05–13.47 µs with 4. The coordinator's CPU falls by
    about as much: 7.47–7.78 µs and 11.82–13.19 µs.
- **A long map's time per task** has no change outside the spread between processes. The before runs
  differ by 0.64 µs (15.83 and 15.19) with 1 worker, more than the estimated 0.1 µs added.
- **The reference job** gives the same 300 keys, 399,678 errors and SHA-256 (`68f1b525eebe0e6c…`) in
  every run.
  - Its medians rise in time order by 2.63, 1.56 and 2.30 ms, before and after alike, as the package
    heated from 80 to 92 °C.
  - It runs 3 maps, so the change should save about 3 × 13 µs = 0.04 ms (an estimate), a fiftieth of that
    drift.

## Where the saving comes from

Each case below runs record 006's raw dispatcher in one process, keeping its selector, making a fresh one
per map, or making and closing one before each map and then waiting on the kept one. Each figure is the
extra time per map over keeping the selector:

| Selector over | Made and closed in a tight loop | Fresh per map | Made per map, not waited on |
| --- | --- | --- | --- |
| 1 socket | 2.88–2.99 µs | 7.42–7.83 µs | 7.47–7.62 µs |
| 4 sockets | 6.51–6.69 µs | 10.81–11.34 µs | 10.46–10.82 µs |

- **The raw dispatcher's fresh selector costs what the pool saved:** 7.4–7.8 µs against 7.55–7.67 µs, and
  10.8–11.3 µs against 12.05–13.47 µs. So the saving is all the per-map selector.
- **Waiting on a fresh epoll costs nothing extra.** A selector made and never waited on costs the same.
- **Between maps, making and closing a selector costs about 4.3–4.6 µs more than in a tight loop**, with 1
  socket or 4: a constant per selector, not per socket.
- **The core does not sleep deeply between maps.**
  - `/sys/devices/system/cpu/cpu2/cpuidle` shows CPU 2 entering only C1 (halt, which keeps the caches),
    once per map with 1 worker and never with 4, whether the selector is kept or fresh.
  - **Not verified:** the cause of the constant. Kernel tracing is unavailable here
    (`perf_event_paranoid` is 4). A candidate is that the epoll file, its kernel objects and the selector's
    Python objects are reused hot in a tight loop but come cold from their allocators after a map's
    messages and pickles.

## Gap

**Ideal (estimates built on record 000's C measurements):**
- **A map of one task:** one round trip, 3.88 µs.
- **A map of four tasks on four workers:** the coordinator's own CPU for four round trips,
  4 × 2.66 = 10.64 µs, since it sends and receives every message itself.
  - This takes the CPU a parent spends on a round trip with one peer as the cost with four. It also
    assumes the last reply's latency overlaps that work.
- **A long map's task:** 3.88 µs with 1 worker and 2.66 µs with 4, as in record 006.
- **The reference job:** record 054's 24.01 ms; the work is unchanged.

**Practical:**
- **Record 006's raw dispatcher, keeping one selector**, run just before and just after the A/B:
  - per map: 11.93 [11.43–12.28] and 12.52 [12.02–12.80] µs with 1 worker, and 19.07 [18.28–20.04] and
    19.08 [18.71–19.39] µs with 4;
  - per task: 10.98 and 11.21 µs with 1 worker, and 4.25 and 4.29 µs with 4.
- **For the reference job:** record 054's practical, interleaved with ours at `fb65d11`:
  - the practical took 224.71 [222.58–231.31] and 225.14 [222.55–225.61] ms;
  - ours took 359.77 [356.47–361.67] and 363.31 [361.30–390.41] ms.

| Workload | After | ÷ ideal | ÷ practical | Before ÷ practical |
| --- | --- | --- | --- | --- |
| Map of 1 task, 1 worker | 16.90–17.41 µs | 4.36–4.49× (÷ 3.88) | 1.35–1.46× (16.90 / 12.52, 17.41 / 11.93) | 1.95–2.10× |
| Map of 4 tasks, 4 workers | 28.28–28.36 µs | 2.66–2.67× (÷ 10.64) | 1.48–1.49× (÷ 19.07–19.08) | 2.12–2.19× |
| Task of a long map, 1 worker | 15.82–15.94 µs | 4.08–4.11× | 1.41–1.45× | — |
| Task of a long map, 4 workers | 5.82–5.98 µs | 2.19–2.25× (÷ 2.66) | 1.36–1.41× | — |
| Reference job, 4 workers | 354.91–358.77 ms | 14.8–14.9× (÷ 24.01) | 1.60–1.61× (interleaved) | — |

- **For short maps, the pool's gap to the practical fell** from about 2× to 1.35–1.49×.
- **What remains** is what record 006 found per task: the length-prefixed frames and the `Receiver`'s
  buffer, and `map`'s own lists.
- **The reference job's ratio** matches record 054's 1.60–1.62×.

## Decision

Keep it. The pool exists for milestone 5's scheduler, which waits across calls and must register
replacement workers in a selector it does not remake. That it also takes 7.6–13.5 µs off every short `map`
is a side effect, too small to see in a job of three stages.

Spelling the tuple as `(key.fileobj, answer[0], answer[1], answer[2])` would save about 40 ns per answer, at
the price of fixing the answer's length in two places. It was rejected.
