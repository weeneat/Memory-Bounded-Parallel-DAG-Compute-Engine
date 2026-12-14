# Perf record 016: blocks as marshalled lists

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` at `594c24b` "Pack each block as one marshalled list". It is compared in one process with `ebd4160`'s version, copied to `work/shm_ebd4160.py` |
| Commands | `taskset -c 3 python3 work/shm_compare_594c24b.py`, twice (`work/shm-compare-594c24b.txt`). `taskset -c 2,3 python3 -m bench.transfer`, twice (`work/transfer-594c24b.txt`). Record 015's prototypes, rerun with `taskset -c 2,3 python3 work/transfer_variants_4526ece.py 1 7`, then `5 3` (`work/transfer-variants-594c24b.txt`) |
| Ideal | perf/000's C rows: 51.2 ms to pack and write the rows; 18.9 ms to `pread` and parse them, 25.0 ms mapped |
| Practical baselines | In the comparison script: whole lists cut by guess and step, with one `marshal.dumps` and one `pwrite` a block; one `pread` and one `marshal.loads` a block. For the transfer, record 015's prototypes |
| Diagnostics | Specialized bytecode of `write` after warming it on log rows (`work/dis_write_594c24b.py`, `work/dis-write-594c24b.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3 for the comparison, CPUs 2 and 3 for the transfers |
| State at start | Comparison 16:08:19: load 0.46, package 75 °C. Transfers 16:08:54 and 16:09:11: load 0.48 and 1.00, 71 and 83 °C. Prototypes 16:09:44: load 0.78, 73 °C. MemAvailable 2,916–3,038 MiB; swap in use 14,709 MiB; nothing else busy in `top` |
| Workload | The 2,176,388 log rows of records 009–015, 102,681,169 bytes. They now fill 1,734 blocks of 65,497 bytes on average, 1,701 before. Each timed write creates, fills and deletes a segment; each timed read reads every block of a segment written once and drops its rows |

## What changed

- **`BlockWriter.write(record)`** appends the record to a list and adds `5 + len(record)` to the block's
  running size.
- **`flush`** writes the list as one `marshal.dumps(records, 2)`, after checking that it has exactly
  that size.
- **`read_block`** returns `marshal.loads` of the mapped block.

## Results

**Writer and reader, one process, CPU 3.** 7 interleaved calls each:

| | Run 1 | Run 2 |
| --- | --- | --- |
| write, `ebd4160` (4-byte lengths) | 401.5 ms [399.4–407.2], 184.5 ns a row | 403.5 ms [400.4–406.5], 185.4 ns a row |
| write, `594c24b` (marshal) | **299.1 ms** [297.4–299.5], 137.4 ns a row | **300.4 ms** [298.5–303.0], 138.0 ns a row |
| read, `ebd4160` | 369.9 ms [364.5–373.6], 169.9 ns a row | 373.8 ms [370.9–376.8], 171.8 ns a row |
| read, `594c24b` | **66.9 ms** [65.4–69.8], 30.7 ns a row | **67.5 ms** [65.5–71.5], 31.0 ns a row |

- **Writing is 1.34× faster:** 401.5 ÷ 299.1 and 403.5 ÷ 300.4.
- **Reading is 5.53–5.54× faster:** 369.9 ÷ 66.9 and 373.8 ÷ 67.5.

**The transfer benchmark, CPUs 2 and 3:**

| Run | Method | 97.9 MiB, 7 runs | 489.6 MiB, 3 runs |
| --- | --- | --- | --- |
| 1 | descriptor | **0.365 s** [0.361–0.367], 268.5 MiB/s; CPU 0.290 + 0.074 s | **1.557 s** [1.539–1.564], 314.5 MiB/s; CPU 1.479 + 0.401 s |
| 1 | queue | 0.232 s [0.230–0.244], 421.7 MiB/s; CPU 0.233 + 0.097 s | 1.228 s [1.209–1.272], 398.6 MiB/s; CPU 1.230 + 0.498 s |
| 2 | descriptor | **0.379 s** [0.375–0.381], 258.5 MiB/s; CPU 0.304 + 0.075 s | **1.585 s** [1.579–1.589], 308.9 MiB/s; CPU 1.508 + 0.381 s |
| 2 | queue | 0.235 s [0.233–0.244], 417.3 MiB/s; CPU 0.235 + 0.097 s | 1.252 s [1.223–1.270], 391.2 MiB/s; CPU 1.253 + 0.511 s |

- **Against record 015's runs 3–4** (other processes, a similar state), the descriptor method:
  - at 97.9 MiB, is 2.1–2.2× faster: 0.785–0.821 s became 0.365–0.379 s;
  - at 489.6 MiB, is 1.6× faster: 2.494–2.578 s became 1.557–1.585 s.

  The consumer's CPU fell from 0.378–0.419 s to 0.074–0.075 s, the producer's from 0.403–0.414 s to
  0.290–0.304 s.
- **The queue still wins, by less.**
  - At 97.9 MiB: 1.57–1.61× on wall time (0.365 ÷ 0.232, 0.379 ÷ 0.235) and 1.10–1.14× on CPU
    (0.364 ÷ 0.330, 0.379 ÷ 0.332).
  - At 489.6 MiB: 1.27× on wall time and 1.07–1.09× on CPU.
- **The producer is now 80% of the descriptor method's CPU.** It still calls `write` once per row.

## Ideal on this host

- **Writing: 51.2 ms,** perf/000's C pass packing and writing the same rows, the segment's creation and
  deletion included.
  - The new format adds a byte per row and 33 blocks: about 2.2 MB more.
  - At 5.2 GB/s that costs about 0.4 ms (an estimate), so the ideal stays 51.2 ms.
- **Reading: 18.9 ms,** the cheapest C pass: `pread` each block and copy each record out. Mapped, as
  `read_block` does, C takes 25.0 ms.
- **Transfer:** record 015's 76.2 ms for one pass and 281.0 ms for five.

## Practical in CPython

- **Writing whole lists: 115.9 and 116.0 ms,** 53.2–53.3 ns a row. Each block's rows are cut by guess
  and step, then written with one `marshal.dumps` and one `pwrite`. That is the next commit's design.
- **Reading with one `pread` and one `marshal.loads` a block: 53.8 and 55.7 ms,** 24.7–25.6 ns a row.
- **Transfer:** the same-session prototypes took 0.172 and 0.622 s with `pread`, 0.185 and 0.638 s
  mapped. The committed descriptor method in that run took 0.384 and 1.583 s.

## Gap

| | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| write, run 1 | 299.1 ÷ 115.9 = **2.58×** | 299.1 ÷ 51.2 = **5.84×** | 115.9 ÷ 51.2 = 2.26× |
| write, run 2 | 300.4 ÷ 116.0 = **2.59×** | 300.4 ÷ 51.2 = **5.87×** | 116.0 ÷ 51.2 = 2.27× |
| read, run 1 | 66.9 ÷ 53.8 = **1.24×** | 66.9 ÷ 18.9 = **3.54×** | 53.8 ÷ 18.9 = 2.85× |
| read, run 2 | 67.5 ÷ 55.7 = **1.21×** | 67.5 ÷ 18.9 = **3.57×** | 55.7 ÷ 18.9 = 2.95× |
| transfer, 97.9 MiB | 0.384 ÷ 0.172 = **2.23×**, same process | 0.365 ÷ 0.0762 = **4.8×**, 0.379 ÷ 0.0762 = **5.0×** | 0.172 ÷ 0.0762 = 2.3× |
| transfer, 489.6 MiB | 1.583 ÷ 0.622 = **2.55×**, same process | 1.557 ÷ 0.281 = **5.5×**, 1.585 ÷ 0.281 = **5.6×** | 0.622 ÷ 0.281 = 2.2× |

Before this commit the reader stood at 19.1× the ideal (record 011) and the writer at 7.5–7.6× (record 010).
Against C reading mapped blocks (25.0 ms), the reader is now at 2.7×.

## Where the time goes

**Writing, 137–138 ns a row.**
- `marshal.dumps` of each block costs about 35 ns a row (record 015 measured 37.3 ns, slicing
  included).
- The kernel's share is about 13 ns.
- That leaves about 90 ns a row for calling `write` (an estimate by subtraction).

After warming, every instruction of `write` is specialized (`work/dis-write-594c24b.txt`):

```
 27           RESUME_CHECK             0

 29           LOAD_FAST_BORROW         0 (self)
              LOAD_ATTR_INSTANCE_VALUE 0 (size)
              LOAD_GLOBAL_MODULE       2 (PREFIX)
              BINARY_OP_ADD_INT        0 (+)
              LOAD_GLOBAL_BUILTIN      5 (len + NULL)
              LOAD_FAST_BORROW         1 (record)
              CALL_LEN                 1
              BINARY_OP_ADD_INT        0 (+)
              LOAD_GLOBAL_MODULE       6 (BLOCK)
              COMPARE_OP_INT         148 (bool(>))
              POP_JUMP_IF_FALSE       17 (to L1)
              NOT_TAKEN

 30           LOAD_FAST_BORROW         0 (self)
              LOAD_ATTR_METHOD_WITH_VALUES 9 (flush + NULL|self)
              CALL_PY_EXACT_ARGS       0
              POP_TOP

 31   L1:     LOAD_FAST_BORROW         0 (self)
              LOAD_ATTR_INSTANCE_VALUE 10 (pending)
              LOAD_ATTR_METHOD_NO_DICT 13 (append + NULL|self)
              LOAD_FAST_BORROW         1 (record)
              CALL_LIST_APPEND         1
              POP_TOP

 32           LOAD_FAST_BORROW         0 (self)
              COPY                     1
              LOAD_ATTR_INSTANCE_VALUE 0 (size)
              LOAD_GLOBAL_MODULE       2 (PREFIX)
              LOAD_GLOBAL_BUILTIN      5 (len + NULL)
              LOAD_FAST_BORROW         1 (record)
              CALL_LEN                 1
              BINARY_OP_ADD_INT        0 (+)
              BINARY_OP_ADD_INT       13 (+=)
              SWAP                     2
              STORE_ATTR_INSTANCE_VALUE 0 (size)
              LOAD_CONST_IMMORTAL      1 (None)
              RETURN_VALUE
```

- **Per record, 30 instructions run here** when the block is not full, besides `RESUME_CHECK`: line 30,
  the call of `flush`, is skipped. The caller
  adds its loop step and the call itself, and each call pushes and pops a frame.
- **Each `+` that passes 256 makes a new `int`,** since only smaller ones are cached. The running size
  is one, and a 47-byte row's `size + 5 + len(record)` makes two more.
- **Nothing here can go faster per record.** The remedy is to stop calling Python once per record, which
  is the practical baseline's 53 ns a row.

**Reading, 31 ns a row.**
- `marshal.loads` costs about 17 ns a row (record 015's probe), 37 ms of the 67.
- The other 30 ms is about 17 µs a block (estimates by subtraction):
  - the system calls, about 7 µs in C;
  - the first read of each mapped block from DRAM, about 6.5 µs for 64 KiB at 10 GB/s;
  - Python's own work around each block.
- **Why `pread` is 1.21–1.24× cheaper:** its copy brings the block into L2 before `marshal.loads`
  reads it, as record 011 found in C.

## Next steps

1. **Replace `write(record)` with `write(records)`,** cut by guess and step: the practical baseline's
   116 ms, 2.6× faster writing (record 015, decision 2).
2. **Cut the queue's lists the same way** and rerun the transfer benchmark for milestone 2's check.
3. **Reap the producer in `bench/transfer.py`'s `transfer()` when the consumer fails.** A seeded bug
   showed a producer creating a segment after `owned()` had cleaned up.

## Résumé impact

Reading shared-memory blocks became 5.5× faster: 170 to 31 ns a row, once marshal's C code parsed them.
It does not yet change a bullet. The transfer comparison still favors the queue until the writer
changes.
