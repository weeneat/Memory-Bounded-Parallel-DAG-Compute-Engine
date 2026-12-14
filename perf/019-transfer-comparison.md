# Perf record 019: milestone 2's transfer comparison

| | |
| --- | --- |
| Measured code | `bench/transfer.py` at `2d8b6a7` "Cut the queue's lists like the blocks", with `dagrun/shm.py` as at `9ac3414` |
| Commands | `taskset -c 2,3 python3 -m bench.transfer`, three times (`work/transfer-2d8b6a7.txt`). Record 015's prototypes with `taskset -c 2,3 python3 work/transfer_variants_4526ece.py 1 7`, then `5 3` (`work/transfer-variants-2d8b6a7.txt`) |
| Ideal | Record 015: 76.2 ms for one pass by descriptor and 281.0 ms for five; 45.6 ms and 228 ms for a stream (estimates) |
| Practical baselines | Same-session prototypes: descriptors read with `pread`, and the cheapest transfer found, marshalled lists through a socket pair |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; producer and consumer on CPUs 2 and 3 |
| State at start | Runs at 16:51:32, 16:51:44 and 16:51:55: load 0.07, 0.22 and 0.34, package 65, 74 and 75 °C. Prototypes at 16:52:15: load 0.59, 71 °C. MemAvailable 5,951–6,031 MiB; swap in use 1,792 MiB; nothing else busy in `top` |
| Workload | The 2,176,388 log rows of records 009–018, 97.9 MiB, sent once, or five times (489.6 MiB, 10,881,940 rows), from a forked producer. Both methods send the same 1,734 lists a pass, cut by `cuts` |

## The two methods

- **By descriptor:**
  - The producer writes each pass into a `/dev/shm` segment with `BlockWriter.write(rows)`.
  - It sends the segment's name and its blocks' `(name, offset, length)` descriptors through a socket
    pair.
  - The consumer maps and reads each block with `read_block`, then deletes the segment.
- **By `multiprocessing.Queue`:**
  - The producer puts each slice `rows[start:end]` on the queue.
  - The queue's feeder thread pickles each list and writes it into a pipe.
  - The consumer's `get` reads and unpickles each list.

## Results

| Run | Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- | --- |
| 1 | descriptor | **0.178 s** [0.176–0.185], 548.8 MiB/s; CPU 0.106 + 0.074 s | **0.605 s** [0.605–0.632], 808.9 MiB/s; CPU 0.532 + 0.416 s |
| 1 | queue | 0.177 s [0.174–0.179], 552.4 MiB/s; CPU 0.177 + 0.100 s | 0.941 s [0.906–0.977], 520.2 MiB/s; CPU 0.942 + 0.488 s |
| 2 | descriptor | **0.177 s** [0.175–0.181], 552.3 MiB/s; CPU 0.105 + 0.072 s | **0.610 s** [0.607–0.610], 802.7 MiB/s; CPU 0.537 + 0.397 s |
| 2 | queue | 0.179 s [0.175–0.184], 548.5 MiB/s; CPU 0.179 + 0.095 s | 0.942 s [0.905–0.988], 519.5 MiB/s; CPU 0.943 + 0.484 s |
| 3 | descriptor | **0.182 s** [0.180–0.184], 538.5 MiB/s; CPU 0.105 + 0.076 s | **0.626 s** [0.620–0.626], 782.3 MiB/s; CPU 0.545 + 0.416 s |
| 3 | queue | 0.178 s [0.177–0.180], 549.7 MiB/s; CPU 0.178 + 0.099 s | 0.944 s [0.913–0.970], 518.6 MiB/s; CPU 0.945 + 0.503 s |

**At 97.9 MiB, the two take the same wall time,** and descriptors use 1.53–1.55× less CPU.
- The wall time of the queue over the descriptor method is 0.177 ÷ 0.178, 0.179 ÷ 0.177 and 0.178 ÷
  0.182: 0.98–1.01.
- In CPU, the queue's 0.277, 0.274 and 0.277 s against 0.180, 0.177 and 0.181 s.

**At 489.6 MiB, descriptors are 1.51–1.56× faster and use 1.51–1.53× less CPU.**
- 0.941 ÷ 0.605, 0.942 ÷ 0.610 and 0.944 ÷ 0.626.
- In CPU, the queue's 1.430, 1.427 and 1.448 s against 0.948, 0.934 and 0.961 s.

**The cuts made the queue faster.** Against record 018's runs, where `batches()` looped over every row:
- 0.230–0.233 s became 0.177–0.179 s at 97.9 MiB;
- 1.217–1.238 s became 0.941–0.944 s at 489.6 MiB;
- the producer's CPU for one pass fell from 0.231–0.234 to 0.177–0.179 s.

**Same-session prototypes:**

| Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- |
| descriptor, committed | 0.181 s; CPU 0.105 + 0.075 s | 0.615 s; CPU 0.537 + 0.419 s |
| queue, committed | 0.175 s; CPU 0.175 + 0.094 s | 0.902 s; CPU 0.902 + 0.509 s |
| marshal, mapped (prototype) | 0.178 s; CPU 0.105 + 0.074 s | 0.615 s; CPU 0.538 + 0.420 s |
| marshal, `pread` (prototype) | 0.166 s; CPU 0.104 + 0.063 s | 0.600 s; CPU 0.533 + 0.350 s |
| queue, cut by guess and step (prototype) | 0.175 s; CPU 0.175 + 0.094 s | 0.980 s; CPU 0.975 + 0.525 s |
| socket, marshalled lists (prototype) | 0.098 s; CPU 0.097 + 0.055 s | 0.489 s; CPU 0.488 + 0.294 s |

The committed methods now match their prototypes:
- the descriptor method its mapped prototype, 0.181 and 0.178 s, 0.615 and 0.615 s;
- the queue the queue with the same cuts, 0.175 and 0.175 s, 0.902 and 0.980 s.

## Ideal on this host

Record 015 derived both from perf/000's C rows and socket rates:
- **By descriptor:** 76.2 ms for one pass and 281.0 ms for five.
- **By a stream:** 45.6 ms and 228 ms (estimates). A queue is a stream with pickling on top.

## Practical in CPython

- **By descriptor: 0.166 s and 0.600 s,** reading with `pread`. Mapped, as the brief requires, 0.178 s
  and 0.615 s.
- **Any transfer: 0.098 s and 0.489 s,** marshalled lists through a socket pair.

## Gap

| | Ours ÷ practical, same run | Ours ÷ ideal |
| --- | --- | --- |
| descriptor, 97.9 MiB | 0.181 ÷ 0.166 = **1.09×** | 0.177–0.182 ÷ 0.0762 = **2.32–2.39×** |
| descriptor, 489.6 MiB | 0.615 ÷ 0.600 = **1.03×** | 0.605–0.626 ÷ 0.281 = **2.15–2.23×** |
| queue, 97.9 MiB | 0.175 ÷ 0.098 = **1.79×**, against the stream | 0.177–0.179 ÷ 0.0456 = **3.9×** (est.) |
| queue, 489.6 MiB | 0.902 ÷ 0.489 = **1.84×**, against the stream | 0.941–0.944 ÷ 0.228 = **4.1×** (est.) |

Record 015 found the descriptor method at 10.3–10.8× its ideal. Records 016–018 brought it to
2.2–2.4×.

## Where the time goes

**By descriptor, one pass: serial.** The wall time, 0.177–0.182 s, is the sum of the two processes'
CPU (0.105–0.106 + 0.072–0.076 s).
- **The producer writes the whole pass before it sends a descriptor,** as a map task commits its
  output before reducers start. Its 48 ns a row is the writer's 51 less the segment's deletion,
  which the consumer does (record 018).
- **The consumer reads only after that,** at 33–35 ns a row: `read_block`'s 30, the segment's deletion
  and the descriptors' message.

**By queue, one pass: overlapped.** The consumer unpickles one list while the producer pickles the next.
- **The wall time, 0.177–0.179 s, is the producer's CPU,** 81–82 ns a row:
  - `cuts` and the slices, 22 ns (record 018);
  - pickling each list and writing it into the pipe in the feeder thread, about 60 ns (an estimate by
    subtraction).
- **The consumer's 0.095–0.100 s runs alongside:** 44–46 ns a row, of which `pickle.loads` is about
  28.5 (record 015).

**Five passes.** The descriptor method overlaps too, across passes: the consumer reads pass k while the
producer writes pass k + 1.
- Its wall time, 0.605–0.626 s, is about its producer's CPU, 0.532–0.545 s, plus one pass's reading.
- The queue's stays its producer's CPU, 0.941–0.945 s.
- Both methods do the same work per pass, so the gap is the CPU each spends: 0.19 s a pass for the
  descriptor method against 0.29 s for the queue.

## Milestone 2

**DESIGN.md's check:** compare 100 MiB and 500 MiB transfers with `multiprocessing.Queue` on wall time,
throughput and both processes' CPU seconds.

| Size | Wall time | Throughput | CPU |
| --- | --- | --- | --- |
| 97.9 MiB | 0.98–1.01×, the same | 538.5–552.3 MiB/s against 548.5–552.4 | 1.53–1.55× less |
| 489.6 MiB | 1.51–1.56× faster | 782.3–808.9 MiB/s against 518.6–520.2 | 1.51–1.53× less |

The milestone's other checks passed earlier:
- an over-cap allocation becomes a reported task failure (commit 53);
- a capped reader that cannot map a segment leaves it intact (commit 56);
- no `dagrun-*` entry remains after a return, an exception, Ctrl-C or SIGTERM, and the next startup
  sweeps what a SIGKILLed coordinator left (commits 58, 61).

**Milestone 2 is done.**

## Why `/dev/shm`, though a stream is faster

**Between two running processes, a stream wins.**
- The marshalled socket stream moved the rows in 0.098 and 0.489 s.
- Its bytes are copied into the kernel by one process and out by the other.
- Through `/dev/shm`, the kernel allocates each page, the writer fills it, the reader maps and unmaps
  it, and the deletion frees it.

That stays true in C (record 015: 45.6 against 76.2 ms).

**The engine's shuffle is not between two running processes:**
- **A map task's output must outlive the task.** Reducers start after the whole stage commits, when the
  map worker may have moved on to other tasks. After a crash, lineage reruns only the lost partitions.
- **Several reducers read one map task's segment,** each only its own partitions' blocks.
- **The bytes never pass through the coordinator,** which only routes descriptors.
- **Segment pages count against no worker's `RLIMIT_AS` until mapped,** and each reader maps one 64 KiB
  block at a time.

A stream would need every map task to stay alive and connected to every reducer, or the coordinator to
relay the data. The descriptor method already uses 1.5× less CPU than the queue, the stream-based
alternative the brief names.

## Next steps

1. **Test the writer's short-write check** with a patched `os.pwrite` (record 018).
2. **Milestone 3, spill and external sort:**
   - buffer map output up to 80% of the worker's budget, then sort and write compressed runs;
   - merge them with `heapq.merge`;
   - check against `LC_ALL=C gnusort`.

## Résumé impact

A new bullet: moving 490 MiB of rows between processes, descriptors through `/dev/shm` are 1.5× faster
than `multiprocessing.Queue` and use 1.5× less CPU. At 98 MiB the wall times tie, with 1.5× less CPU.
