# Perf record 018: writing whole lists

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` at `9ac3414` "Write whole lists of records". It is compared in one process with `b3f5872`'s writer, copied to `work/shm_b3f5872.py`, and with `ebd4160`'s, in `work/shm_ebd4160.py` |
| Commands | On CPU 3, twice each: `work/shm_compare_9ac3414.py` (`work/shm-compare-9ac3414.txt`), `work/writer_parts_9ac3414.py` (`work/writer-parts-9ac3414.txt`), `python3 -m bench.shm` (`work/bench-shm-9ac3414.txt`) and `work/shm_ebd4160_vs_9ac3414.py` (`work/shm-ebd4160-vs-9ac3414.txt`). On CPUs 2 and 3: `python3 -m bench.transfer`, twice (`work/transfer-9ac3414.txt`), and record 015's prototypes with `work/transfer_variants_4526ece.py 1 7`, then `5 3` (`work/transfer-variants-9ac3414.txt`) |
| Ideal | perf/000's C rows: 51.2 ms to pack and write the rows. Record 015's 76.2 ms for one pass of the transfer and 281.0 ms for five |
| Practical baselines | Writing: the same work handing `marshal.dumps` the guess's own list, grown or shrunk in place, so that each block is sliced once. The transfer: record 015's prototypes, rerun in the same session |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3 for one process, CPUs 2 and 3 for transfers |
| State at start | 16:38:15: load 0.12, package 64 °C, MemAvailable 6,056 MiB, swap in use 1,795 MiB, nothing busy in `top`. Later runs up to 16:41:11 began at load 0.14–0.56 and 66–74 °C |
| Workload | The 2,176,388 log rows of records 009–017, 102,681,169 bytes, in 1,734 blocks. Each timed write creates, fills and deletes a segment. Transfers move them once (97.9 MiB) or five times (489.6 MiB) |

## What changed

- **`BlockWriter.write(records)` takes a list.** It cuts it with `cuts` (record 017) and writes each
  slice with one `marshal.dumps` and one `pwrite`, through `put`.
- **The writer no longer runs Python per record:**

  | Version | Python run per block |
  | --- | --- |
  | Before | about 1,255 calls of `write`, 30 instructions each |
  | Now | one guess of `cuts`, about 3.5 steps, one `put` |

## Results

**Writers, one process, CPU 3.** Seven interleaved calls each:

| | Run 1 | Run 2 |
| --- | --- | --- |
| per record, `b3f5872` | 293.0 ms [292.2–295.6], 134.6 ns a row | 292.6 ms [291.1–295.8], 134.4 ns a row |
| whole list, `9ac3414` | **111.9 ms** [110.9–115.8], 51.4 ns a row | **110.8 ms** [109.9–112.7], 50.9 ns a row |
| one slice a block | 111.1 ms [110.3–112.5], 51.0 ns a row | 111.2 ms [109.4–111.8], 51.1 ns a row |
| whole list, no `pwrite` | 81.0 ms [79.1–84.7], 37.2 ns a row | 81.3 ms [79.8–82.0], 37.3 ns a row |

- **Writing is 2.62–2.64× faster:** 293.0 ÷ 111.9 and 292.6 ÷ 110.8.
- **Slicing each block once gains nothing:** 111.1–111.2 ms against 110.8–111.9.
- **Against `ebd4160`, in one process:**
  - writing is 3.5–3.6× faster: 399.0 ÷ 111.4 and 402.1 ÷ 114.4 ms, or 183.3–184.8 → 51.2–52.6 ns a
    row;
  - reading is 5.7–5.8× faster: 372.1 ÷ 65.7 and 373.5 ÷ 64.5 ms, or 171.0–171.6 → 29.6–30.2 ns a row.
- **`python3 -m bench.shm`:**
  - `block_writer` 112.0 ms [110.1–113.4] and 112.1 ms [111.9–113.3], 874 MiB/s;
  - `read_block` 68.0 and 66.7 ms, unchanged by this commit.

**The writer's parts.** Seven interleaved calls each, twice:

| Part | Run 1 | Run 2 | Its share |
| --- | --- | --- | --- |
| `cuts` | 43.6 ms | 44.5 ms | 43.6–44.5 ms |
| and the second slice | 48.0 ms | 48.4 ms | 3.9–4.4 ms |
| and `marshal.dumps` | 80.9 ms | 80.5 ms | 32.1–32.9 ms |
| and `pwrite`, page by page, and the segment's deletion | 111.9 ms | 110.8 ms | 29.5–30.9 ms, the comparison's whole list less no `pwrite` |

**The transfer benchmark, CPUs 2 and 3:**

| Run | Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- | --- |
| 1 | descriptor | **0.180 s** [0.178–0.211], 542.8 MiB/s; CPU 0.105 + 0.075 s | **0.616 s** [0.615–0.622], 794.6 MiB/s; CPU 0.540 + 0.418 s |
| 1 | queue | 0.230 s [0.229–0.238], 425.6 MiB/s; CPU 0.231 + 0.102 s | 1.238 s [1.194–1.271], 395.5 MiB/s; CPU 1.239 + 0.510 s |
| 2 | descriptor | **0.180 s** [0.176–0.185], 544.7 MiB/s; CPU 0.106 + 0.075 s | **0.621 s** [0.619–0.628], 788.2 MiB/s; CPU 0.544 + 0.415 s |
| 2 | queue | 0.233 s [0.230–0.237], 420.3 MiB/s; CPU 0.234 + 0.100 s | 1.217 s [1.202–1.257], 402.2 MiB/s; CPU 1.223 + 0.505 s |

- **The descriptor method now beats the queue.**
  - At 97.9 MiB: 1.28–1.29× on wall time and 1.84–1.85× on CPU (0.333 ÷ 0.180, 0.334 ÷ 0.181).
  - At 489.6 MiB: 1.96–2.01× on wall time and 1.80–1.83× on CPU.
- **Against record 016,** the descriptor method is 2.0–2.1× faster at 97.9 MiB (0.365–0.379 s became
  0.180 s) and 2.5× at 489.6 MiB (1.557–1.585 s became 0.616–0.621 s).
- **The queue still batches its rows with a loop over every row.** The prototypes give it the same
  cuts.

**Record 015's prototypes, same session, interleaved:**

| Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- |
| descriptor, committed | 0.179 s; CPU 0.107 + 0.073 s | 0.612 s; CPU 0.534 + 0.414 s |
| queue, committed | 0.236 s; CPU 0.236 + 0.094 s | 1.176 s; CPU 1.177 + 0.485 s |
| marshal, mapped (prototype) | 0.178 s; CPU 0.106 + 0.072 s | 0.617 s; CPU 0.537 + 0.424 s |
| marshal, `pread` (prototype) | 0.169 s; CPU 0.106 + 0.062 s | 0.605 s; CPU 0.536 + 0.368 s |
| queue, cut by guess and step (prototype) | 0.180 s; CPU 0.180 + 0.095 s | 0.955 s; CPU 0.955 + 0.490 s |
| socket, marshalled lists (prototype) | 0.100 s; CPU 0.099 + 0.056 s | 0.495 s; CPU 0.494 + 0.299 s |

- **The committed descriptor method now matches its mapped prototype:** 0.179 against 0.178 s, and
  0.612 against 0.617 s.
- **Against the queue cut the same way:**
  - at 97.9 MiB, the same wall time (0.179 and 0.180 s), with 1.5× less CPU (0.180 against 0.275 s);
  - at 489.6 MiB, 1.56× faster (0.955 ÷ 0.612), with 1.52× less CPU (1.445 ÷ 0.948).

## Ideal on this host

- **Writing: 51.2 ms,** perf/000's C pass packing and writing the same rows. It includes creating and
  deleting the segment, as each timed call here does.
- **Transfer: 76.2 ms for one pass and 281.0 ms for five,** record 015's derivation from perf/000's C
  rows.
- **Reading is unchanged by this commit;** record 016's gaps stand.

## Practical in CPython

- **Writing: 111.1–111.2 ms,** slicing each block once. No cheaper CPython writer has been found:
  - record 015's other four ways to cut all cost more than `cuts`;
  - record 017 measured `cuts` at 1.6–1.7× the floor of reading every length once.
- **Transfer by descriptor: 0.169 s and 0.605 s,** the `pread` prototype. Mapped, as the brief requires,
  it takes 0.178 s and 0.617 s.
- **Any transfer:** the socket stream, at 0.100 s and 0.495 s.

## Gap

| | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| write, run 1 | 111.9 ÷ 111.1 = **1.01×** | 111.9 ÷ 51.2 = **2.19×** | 111.1 ÷ 51.2 = 2.17× |
| write, run 2 | 110.8 ÷ 111.2 = **1.00×** | 110.8 ÷ 51.2 = **2.16×** | 111.2 ÷ 51.2 = 2.17× |
| transfer, 97.9 MiB | 0.179 ÷ 0.169 = **1.06×**, same run | 0.180 ÷ 0.0762 = **2.36×** | 0.169 ÷ 0.0762 = 2.22× |
| transfer, 489.6 MiB | 0.612 ÷ 0.605 = **1.01×**, same run | 0.616 ÷ 0.281 = **2.19×**, 0.621 ÷ 0.281 = **2.21×** | 0.605 ÷ 0.281 = 2.15× |

Before this commit, the writer stood at 5.84–5.87× the ideal and the transfer at 4.8–5.6× (record
016).

## Where the time goes

**Writing, 51 ns a row:**

| Part | Share | Why |
| --- | --- | --- |
| `cuts` | 20.0–20.5 ns a row | Its first touch of each row, from DRAM (record 017) |
| The second slice | about 2 ns a row | The block's rows, about 110 KB, are still in L2 from `cuts` |
| `marshal.dumps` | 14.8–15.1 ns a row | Copying 102.7 MB at perf/000's memcpy rate would take 12.9 ms (an estimate). The other 19–20 ms is marshal's work per record: a type byte and a length for each, and the growth of its output buffer (an estimate by subtraction) |
| `pwrite` and deletion | 13.6–14.2 ns a row | perf/000 measured 21.4 ms for writing into new `/dev/shm` pages and 7.0 ms for deleting them, 28.4 ms in all. 29.5–30.9 ms here |

**The transfer:**
- **One pass is serial:** 0.180 s of wall time is 0.105 s of producer plus 0.075 s of consumer CPU.
  The producer writes the whole pass before it sends the segment's descriptors, as a map task commits
  its output before reducers start.
- **Five passes overlap:** the consumer reads one pass while the producer writes the next. Wall time is
  0.616–0.621 s against 0.955–0.959 s of CPU.
- **The consumer's 0.075 s:**
  - reading, about 66 ms (`read_block`);
  - deleting the segment, about 7 ms (perf/000);
  - receiving descriptors.

## What it means for milestone 2

DESIGN.md's check compares 100 MiB and 500 MiB transfers with `multiprocessing.Queue`: wall time,
throughput and both processes' CPU seconds.
- **Against the committed queue,** descriptors win at both sizes.
- **Against a queue cut the same way,** they tie at 100 MiB on wall time, and win at 500 MiB and on
  CPU at both sizes.

The benchmark's queue should get those cuts before the comparison is recorded as milestone 2's
result.

## Next steps

1. **In `bench/transfer.py`:**
   - cut the queue's lists with `cuts`, replacing `batches()`;
   - reap the producer when the consumer fails;
   - then rerun the comparison for milestone 2.
2. **Test the writer's short-write check** with a patched `os.pwrite`. It is the one seeded bug in
   `write` that survives.
3. **Update DESIGN.md's block format:** marshal's format 2, with 5-byte prefixes.

## Résumé impact

The hot-paths bullet now cites shared-memory blocks, measured in one process against `ebd4160`:
- **writing:** 3.5–3.6× faster, 183–185 → 51–53 ns a row;
- **reading:** 5.7–5.8× faster, 171–172 → 30 ns a row.

They replace its earlier 239 → 175 ns a row. The transfer bullet waits for the queue's cuts.
