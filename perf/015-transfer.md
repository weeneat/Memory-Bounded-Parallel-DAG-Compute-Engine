# Perf record 015: moving rows between two processes, by descriptor and by `multiprocessing.Queue`

| | |
| --- | --- |
| Measured code | `bench/transfer.py` at `4526ece` "Send rows by descriptor, and run the transfer benchmark", over `dagrun/shm.py` at `0f3739a` and `dagrun/segments.py` at `8411049`. Runs 3 and 4 print `eddb103`, which changed documents only |
| Command | `taskset -c 2,3 python3 -m bench.transfer`, four times: runs 1–2 in `work/transfer-4526ece.txt`, runs 3–4 in `work/transfer-4526ece-cool.txt` |
| Practical baselines | Prototypes run through the same harness in one process, interleaved with the two committed methods: `work/transfer_variants_4526ece.py`, output in `work/transfer-variants-4526ece.txt` |
| Diagnostics | Per-row costs in one process on CPU 3: the committed format against two others (`work/encodings_probe.py`, `work/encodings-probe-4526ece-cool.txt`); ways to cut rows into blocks and to pickle or marshal them (`work/pickled_blocks_probe_4526ece.py`, `work/marshal_blocks_probe_4526ece.py`, and their `.txt` outputs); the queue producer's parts (`work/queue_breakdown_4526ece.py`, `.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; two cores, CPUs 2 and 3 |
| State at start | Runs 1–2, 15:24 and 15:25: an `ssh-add` (PID 2440693) had spun at 100% for 78 minutes until it was stopped at 15:24:10. Load 0.58 and 0.81; MemAvailable 3,681 and 3,720 MiB; swap in use 17,510 MiB. The package was at 86 °C at 15:26. Runs 3–4, 15:58: load 0.10 and 0.54, package 67 and 78 °C; MemAvailable 3,008 and 2,920 MiB; swap 14,710 MiB. Prototypes at 15:38–15:39 (load 0.05 and 0.39, 79 °C afterwards). Probes at 15:34–16:00, at load 0.00–0.54 |
| Workload | The first 100 MiB of `work/access-256MiB-seed7.csv`, cut at its last newline: 2,176,388 rows, 102,681,169 bytes (97.9 MiB), 47.2 bytes a row. One pass, 97.9 MiB, 7 times per method; five passes, 489.6 MiB, 3 times; the methods interleaved |

## What was measured

- **descriptor:** the producer writes each pass into its own segment with `BlockWriter.write`, one call
  per row. It sends the segment's name and block descriptors through a socket pair. The consumer
  reads every block with `read_block`, which maps it, then deletes the segment.
- **queue:** the producer cuts the rows into lists of about one block with `batches()` and puts each
  list on a fork-context `multiprocessing.Queue`; the consumer gets them.

The wall clock runs from the go until the consumer has every row. CPU time is user plus kernel time,
all threads included, from the go.

## Results

| Run | Method | 97.9 MiB | 489.6 MiB |
| --- | --- | --- | --- |
| 3 | descriptor | 0.785 s [0.777–0.798], 124.7 MiB/s; CPU 0.414 + 0.378 s | 2.494 s [2.493–2.500], 196.4 MiB/s; CPU 2.112 + 1.993 s |
| 3 | queue | **0.233 s** [0.226–0.246], 420.1 MiB/s; CPU 0.233 + 0.096 s | **1.243 s** [1.214–1.285], 393.8 MiB/s; CPU 1.244 + 0.477 s |
| 4 | descriptor | 0.821 s [0.812–0.825], 119.3 MiB/s; CPU 0.403 + 0.419 s | 2.578 s [2.561–2.588], 190.0 MiB/s; CPU 2.132 + 2.161 s |
| 4 | queue | **0.230 s** [0.228–0.242], 425.4 MiB/s; CPU 0.230 + 0.095 s | **1.228 s** [1.205–1.260], 398.7 MiB/s; CPU 1.229 + 0.507 s |
| 1 | descriptor | 0.922 s [0.917–0.926], 106.3 MiB/s; CPU 0.495 + 0.426 s | 2.977 s [2.949–2.978], 164.5 MiB/s; CPU 2.535 + 2.378 s |
| 1 | queue | 0.268 s [0.267–0.282], 365.2 MiB/s; CPU 0.269 + 0.107 s | 1.424 s [1.403–1.458], 343.7 MiB/s; CPU 1.426 + 0.567 s |
| 2 | descriptor | 0.917 s [0.912–0.924], 106.8 MiB/s; CPU 0.452 + 0.464 s | 2.923 s [2.912–2.949], 167.5 MiB/s; CPU 2.442 + 2.400 s |
| 2 | queue | 0.264 s [0.258–0.272], 371.4 MiB/s; CPU 0.264 + 0.111 s | 1.390 s [1.375–1.428], 352.2 MiB/s; CPU 1.391 + 0.580 s |

Each time is a median, with the range of the runs' wall times in brackets. CPU is the producer's
median plus the consumer's.

- **Runs 3–4 are this record's results.**
- **Runs 1–2 ran 12–19% slower for both methods.** They started within two minutes of the spinning
  `ssh-add` being stopped, on an 86 °C package. The prototype run at 15:38 measured the committed methods
  at runs 3–4's speed (0.789 and 0.238 s). Heat and the package's power limit are the likely cause, an
  interpretation that no clock sample during those runs confirms.
- **The queue wins.**
  - At 97.9 MiB: 3.4–3.6× on wall time (0.785 ÷ 0.233, 0.821 ÷ 0.230) and 2.4–2.5× on CPU
    (0.792 ÷ 0.329, 0.822 ÷ 0.325).
  - At 489.6 MiB: 2.0–2.1× on wall time and 2.4–2.5× on CPU.
- **At 97.9 MiB, the descriptor method's wall time is the sum of both CPU times.** The consumer hears of
  a pass only once it is all written, so the two processes never run at once. At 489.6 MiB the
  consumer reads each pass while the producer writes the next one, so wall time falls to 60% of the
  CPU total.

## Ideal on this host

Both from perf/000's C measurements of the same rows on one core:

**Descriptor, one pass.**
- The producer is "pack rows into 64 KiB blocks in C": 51.2 ms, creating and deleting the segment
  included.
- The consumer is "read and parse 64 KiB blocks in C", mapped as `read_block` does: 25.0 ms.
- The consumer starts only once the pass is written: **76.2 ms** = 51.2 + 25.0 of wall time, and the
  same of CPU.

**Descriptor, five passes.**
- The producer takes 5 × 51.2 = 256.0 ms.
- The consumer needs 25.0 ms per pass, while the next pass takes 51.2 ms to write, so it keeps up. Only
  the last pass is read after the producer ends: **281.0 ms** = 256.0 + 25.0.
- CPU: 5 × 76.2 = 381.0 ms. Which side deletes the segment moves at most 7 ms between the two.

**A stream between the processes, the queue's work (estimate).** No C stream of these rows was measured.
- The producer packs the rows, 10.5 ns a row (22.9 ms), and writes the 111.4 MB of packed blocks into
  the pipe.
- At perf/000's AF_UNIX rate, 4.91 GB/s, the bytes cross in 22.7 ms, both sides copying at once.
- The consumer parses each block from cache, 3.4 ns a row (7.4 ms), and keeps up.
- Wall time is the producer's 22.9 + 22.7 = **45.6 ms**, and 5 × 45.6 = **228 ms** for five passes.
- CPU: 45.6 + 22.7 + 7.4 = 75.7 ms a pass.
- It is an estimate twice over: a socket's rate stands in for a pipe's, and each side is charged the
  whole transfer time.

**Even in C, a stream beats `/dev/shm` between two running processes on wall time.** Both spend about
76 ms of CPU a pass, but a stream lets the two processes work at once.

## Practical in CPython

The prototypes run the same rows through the same harness in one process, interleaved with the committed
methods (`work/transfer-variants-4526ece.txt`):

| Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- |
| descriptor, committed | 0.789 s [0.782–0.819]; CPU 0.412 + 0.378 s | 2.562 s [2.464–2.582]; CPU 2.143 + 2.067 s |
| queue, committed | 0.238 s [0.235–0.256]; CPU 0.238 + 0.098 s | 1.290 s [1.261–1.583]; CPU 1.291 + 0.507 s |
| descriptor, marshalled lists, mapped | 0.185 s [0.179–0.194]; CPU 0.108 + 0.075 s | 0.686 s [0.681–0.794]; CPU 0.603 + 0.456 s |
| descriptor, marshalled lists, `pread` | **0.174 s** [0.165–0.188]; CPU 0.110 + 0.064 s | **0.679 s** [0.633–0.688]; CPU 0.614 + 0.370 s |
| queue, lists cut as the marshalled blocks are | 0.180 s [0.173–0.190]; CPU 0.180 + 0.101 s | 0.994 s [0.970–1.130]; CPU 0.995 + 0.501 s |
| socket pair, marshalled lists behind a 4-byte length | **0.100 s** [0.097–0.110]; CPU 0.100 + 0.061 s | **0.504 s** [0.502–0.536]; CPU 0.503 + 0.304 s |

**The prototypes share one block format and one way of cutting rows into blocks.**
- Each block is one list of rows in marshal's format 2, written by `marshal.dumps(rows[start:end], 2)`
  and read by `marshal.loads`. Format 2 has no back-references, so a list of n rows takes exactly
  5 + Σ(5 + len(row)) bytes: a type byte and a 4-byte count, then a type byte and a 4-byte length
  before each row.
- That exact size lets the writer fill each block to at most 65,536 bytes. These rows fill 1,734
  blocks of 65,497 bytes on average.
- Each block's rows are cut without a Python step per row: `sum(map(len, ...))` adds up as many rows
  as the previous block held, then the cut moves one row at a time to the exact end.

**The practical baselines:**
- **Descriptor's work:** the same rows through `/dev/shm` blocks, their descriptors through a socket.
  The cheapest is marshalled lists read with `pread`: 0.174 and 0.679 s. Mapped, as now, they take
  0.185 and 0.686 s.
- **Queue's work:** a stream of the rows from one process to the other. The cheapest is marshalled
  lists sent through a socket pair behind a 4-byte length, with no feeder thread: 0.100 and 0.504 s.

## Gap

Ours from runs 3 and 4. The practical baselines are compared with the committed methods of their own run.

| Method | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| descriptor, 97.9 MiB | 0.789 ÷ 0.174 = **4.5×** | 0.785 ÷ 0.0762 = **10.3×**, 0.821 ÷ 0.0762 = **10.8×** | 0.174 ÷ 0.0762 = 2.3× |
| descriptor, 489.6 MiB | 2.562 ÷ 0.679 = **3.8×** | 2.494 ÷ 0.281 = **8.9×**, 2.578 ÷ 0.281 = **9.2×** | 0.679 ÷ 0.281 = 2.4× |
| queue, 97.9 MiB | 0.238 ÷ 0.100 = **2.4×** | 0.233 ÷ 0.0456 = **5.1×**, 0.230 ÷ 0.0456 = **5.0×** (est.) | 0.100 ÷ 0.0456 = 2.2× (est.) |
| queue, 489.6 MiB | 1.290 ÷ 0.504 = **2.6×** | 1.243 ÷ 0.228 = **5.5×**, 1.228 ÷ 0.228 = **5.4×** (est.) | 0.504 ÷ 0.228 = 2.2× (est.) |

## Where the time goes

**Per row, the descriptor method runs Python bytecode on both sides.** From runs 3–4:
- the producer spends 185–190 ns a row (0.403–0.414 s), the consumer 174–193 ns (0.378–0.419 s);
- the encodings probe, in one process, measures the same loops at 188.2 ns a row for
  `BlockWriter.write` and 171.2 ns for `read_block`, writes and reads included;
- the kernel's share, by perf/000, is about 13 ns a row to write and free the pages and about 5 ns to
  map and read them (7 µs a block of about 1,280 rows): about 5% of the total (an estimate).

**The queue's per-row work is mostly C.** The queue breakdown probe, in one process:
- `batches()`, the one Python loop over the rows, costs 51.4 ns a row;
- `ForkingPickler.dumps` of each list costs 64.0 ns a row;
- together 115 ns, against the 106–107 ns that the queue's producer spends in the transfer;
- on the consumer's 44 ns a row, `pickle.loads` takes 28.5 ns. Reading the pipe and the queue's lock
  take the rest.

**Pickle is not cheap per row either.** It records every `bytes` object in its memo, in case the same
object appears again. Marshal's default format, 5 in Python 3.14, flags every object for
back-references the same way, as all formats from 3 on do. Format 2 does not.

| Per row, one process, CPU 3 | Encode | Decode |
| --- | --- | --- |
| Committed: `BlockWriter.write` per row, `read_block` (with I/O) | 188.2 ns | 171.2 ns |
| Lengths first: `array` of lengths, `b"".join`, sliced back in Python (with I/O) | 93.2 ns | 84.2 ns |
| `pickle.dumps` of each list, `pickle.loads` | 59.8 ns | 26.3 ns |
| The same with `Pickler.fast`, which keeps no memo | 42.5 ns | 22.0 ns |
| `marshal.dumps`, default format 5 | 58.3 ns | 21.1 ns |
| `marshal.dumps`, format 2 | **37.3 ns** | **17.0 ns** |

Encoding times without I/O include slicing each block's rows out of the list. Ways to choose where
each block ends:

| Cut | Per row |
| --- | --- |
| A Python loop adding each row's size, as `batches()` does | 62.5 ns |
| Running totals by `itertools.accumulate` in a list, then `bisect` with a key | 42.4–42.6 ns |
| The same with the 5-byte prefix added in C by `map(operator.add, ...)` | 53.1 ns |
| Running totals in an `array` of 8-byte integers | 57.9 ns |
| **Guess and step:** sum the lengths of as many rows as the last block held, then move one row at a time | **20.0 ns** |

The running totals cost more than expected: every total above 256 is a new `int` object.
- A list of them for these rows holds about 87 MB (an estimate): 2,176,388 objects of 32 bytes and an
  8-byte slot each.
- The array frees each object at once, yet ran slower still.
- Guess and step keeps no total per row. `sum` keeps its total in a C integer, and `len` of a row under
  257 bytes returns one of CPython's cached small integers, so these rows cost no new object.

## Decision

1. **Write each block as one list of records in marshal's format 2.**
   - **Why.** C packs and parses it: 37.3 ns a row to encode and 17.0 ns to decode, against 188.2 and
     171.2 ns now.
   - **It is still a block of length-prefixed records:** a type byte and a 4-byte little-endian
     length before each record, behind a 5-byte list header.
   - **Its exact size fills blocks to the byte.**
   - Rejected:
     - pickle, at 59.8 ns a row to encode because of its memo. Its size is only bounded: cut with a
       safe allowance of 6 bytes a row, its blocks averaged 61,754 bytes against marshal's 65,497.
     - `Pickler.fast`: 42.5 + 22.0 ns, but the attribute is deprecated and needs a pickler per block.
     - marshal's default format, 5: 58.3 ns, since it tracks references.
     - lengths first: 93.2 + 84.2 ns, since decoding still slices every row in Python.
     - tuning today's loops further: records 009–011 already did, and the interpreter's bare loop costs
       10.5 ns a row over these rows before any work.
   - **Risks.**
     - Marshal's format may change between Python versions. Writer and reader are always the same
       interpreter: the workers are forked.
     - Like pickle, marshal must never read untrusted data. Segments are created with mode 0600 by
       this user's processes, the same trust as today.
     - Records must be `bytes`, or another object that marshal writes as `len()` bytes; the writer
       should check each block's size.
2. **Write a whole list of records per call, cut by guess and step,** at 20.0 ns a row.
   - Each call ends its last block, so later partitioned output can keep each reduce partition's
     records in blocks of their own.
   - Rejected: one call per record, which costs a Python method call per row; running totals, which cost
     42.4–57.9 ns a row and, in a list, about 87 MB.
3. **Keep mapping blocks.** In the prototypes, `pread` saved 15–19% of the consumer's CPU: 0.064
   against 0.075 s, and 0.370 against 0.456 s. It saved only 1–6% of wall time, since the consumer
   waits on the producer. C agrees (perf/000: 18.9 against 24.5–25.0 ms). But the brief asks for
   zero-copy shared memory, and DESIGN.md has readers map 64 KiB windows. Switching to `pread` is the
   user's call.
4. **Give the queue the same cutting.** The benchmark should compare transports, not batching loops. With
   the same lists, the queue took 0.180 and 0.994 s instead of 0.238 and 1.290 s.

**Expected after the change** (estimates from the prototypes, mapped):
- 97.9 MiB: about 0.185 s and 0.18 s of CPU, against the fairly batched queue's 0.180 s and 0.281 s.
  That is the same wall time and 1.5× less CPU.
- 489.6 MiB: about 0.686 s and 1.06 s of CPU against 0.994 s and 1.50 s: 1.45× on wall time and
  1.4× on CPU.
- **The socket stream would still be faster than both,** as in C. `/dev/shm` earns its place where a
  stream cannot serve:
  - a map output must wait for a reduce stage that has not started yet;
  - several reducers read one map output;
  - the data stays outside the workers' memory caps;
  - the data never passes through the coordinator.

## Next steps

1. Remove `bench/shm.py`'s practical baselines for the old block format (`one_loop`, `pread_block`).
   Records 009–011 keep their results.
2. Switch blocks to marshalled lists, keeping `write(record)` for now; this measures the reading side's
   gain alone.
3. Replace `write(record)` with `write(records)`, cut by guess and step.
4. Cut the queue's lists the same way. Rerun this benchmark for milestone 2's check, then update
   DESIGN.md's decisions.

## Résumé impact

None yet. The comparison becomes résumé material once the change is measured.
