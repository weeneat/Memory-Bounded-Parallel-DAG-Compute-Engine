# Perf record 009: the `/dev/shm` block writer

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` at `7abdb39` "Write records into /dev/shm blocks"; benchmark `bench/shm.py` at `f59cbbe` |
| Command | `taskset -c 3 python3 -m bench.shm`, run twice at `f59cbbe` (`work/bench-shm-f59cbbe.txt`). `dagrun/` is unchanged since `7abdb39`: `3fdcebb` changed documents only |
| Same-session ideal | `work/shm_write` from `bench/shm_write.c` on CPU 3 (`work/shm-write-c-7abdb39.txt`) |
| Practical baseline | `one_loop` in the benchmark, the fastest of six CPython variants (`work/shm_write_variants_7abdb39.py`, `work/shm-write-variants-7abdb39.txt`) |
| Diagnostics | `write()`'s specialized bytecode, and timings of an empty method and of a `write()` without attribute lookups (`work/shm_write_breakdown_7abdb39.py`, `work/shm-write-breakdown-7abdb39.txt`); page faults per call (`work/shm_write_faults_f59cbbe.py`, `work/shm-write-faults-f59cbbe.txt`); 8 fresh processes with the clock sampled (`work/shm_write_processes_f59cbbe.py`, `work/shm-write-processes-f59cbbe.txt`); `strace -c` of one call |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; one core, CPU 3, at 4.70 GHz throughout the process experiment |
| State at start | Quiet: load average 0.14 and 0.21 before the two runs. MemAvailable 4,095 and 4,096 MiB; swap in use 18,022 MiB |
| Workload | The first 100 MiB of `work/access-256MiB-seed7.csv` from `make_log`, cut at the last newline: 2,176,388 rows, 102,681,169 bytes without newlines, 47.2 bytes a row. 7 timed calls per function, each creating, filling and deleting a segment of 1,701 blocks |

## What changed

`BlockWriter.write(record)` appends a 4-byte length and the record to a `bytearray`. When the next
record would not fit in 64 KiB, `flush()` writes the block with one `pwrite` at a multiple of 4,096
and keeps its `(name, offset, length)` descriptor.

## Results

| Run | `BlockWriter` | `one_loop` |
| --- | --- | --- |
| 1 | 520.9 ms [519.6–521.8], 239.3 ns a row, 188.0 MiB/s | 337.5 ms [335.4–338.3], 155.1 ns a row, 290.2 MiB/s |
| 2 | 520.2 ms [518.6–558.1], 239.0 ns a row, 188.2 MiB/s | 338.4 ms [337.4–358.7], 155.5 ns a row, 289.4 MiB/s |

Each time is the median of 7 calls, with the range in brackets. ns a row is the median divided by
2,176,388, and MiB/s is 102,681,169 payload bytes over the median.

**Between processes, the writer varies more than it does within one.** Eight fresh processes, 10 s
apart, each timed 3 calls of each function, at 4.70 GHz every time:

| Function | Range of the 8 medians | Spread |
| --- | --- | --- |
| `BlockWriter` | 527.3–567.5 ms | 7.6% |
| A `write()` with no attribute lookups (see below) | 385.6–400.7 ms | 3.9% |
| `one_loop` | 336.4–344.0 ms | 2.3% |

The two benchmark runs, at 520 ms, fall just below that range. The variant scripts, at 565–576 ms,
fall at or just above its top. The clock did not change, and no call took a page fault, so the
spread grows with the Python work each row does. Where objects and the interpreter's caches land in
memory differs from process to process (an interpretation: the hardware counters that could test it
need root, since `perf_event_paranoid` is 4). Comparisons below are made within one process.

## Ideal on this host

`bench/shm_write.c` does the same work in C. It packs each row behind a big-endian length into a
64 KiB buffer, `pwrite`s each block at a multiple of 4,096 into a new segment, closes the segment
and deletes it. It writes the same 1,701 blocks. On CPU 3, 7 runs:

- **The whole job: 51.2 ms** [49.7–54.1], 23.5 ns a row.
- **The kernel's share.** 1,701 full 64 KiB `pwrite`s into a new segment, with nothing to pack, take
  **21.4 ms** [21.0–23.0], 5.2 GB/s. Deleting the segment takes **7.0 ms** [6.9–7.8], 0.26 µs for each
  of its 27,205 pages. Writing into tmpfs is faster than first-touching anonymous memory (2.83 GB/s in
  perf/000), because whole pages that are written need no zeroing and no page fault.
- **Packing in C:** 51.2 − 21.4 − 7.0 ≈ 22.8 ms, 10.5 ns a row (an estimate by subtraction).

Both become rows in [000-host-ceilings.md](000-host-ceilings.md).

## Practical in CPython

`one_loop` does `BlockWriter`'s steps in one loop over local names, with `HEADER.pack` looked up once:
**337.5 and 338.4 ms**. A test checks that it writes a byte-identical segment. Six variants were tried
in one process (`work/shm-write-variants-7abdb39.txt`, SHA-256 identical):

| Variant | Median | Per row |
| --- | --- | --- |
| `BlockWriter` (in that process) | 572.3 ms [561.4–576.6] | 262.9 ns |
| One loop with two `+=`, as `one_loop` | 349.6 ms [346.6–353.3] | 160.6 ns |
| The same, counting the block's bytes in a local int | 350.7 ms | 161.1 ns |
| A list of parts per block, then `b"".join` | 362.0 ms | 166.3 ns |
| Headers made by `map` inside `zip` | 391.6 ms | 179.9 ns |
| One fixed 64 KiB buffer, `pack_into` and slice assignment | 631.2 ms | 290.0 ns |
| Batch: all rows packed by `map` and `join`, cut with `bisect` | 636.6 ms | 292.5 ns |
| The loop alone, `for record in records: pass` | 22.8 ms | 10.5 ns |
| The loop with `pack(len(record))` | 105.2 ms | 48.4 ns |

## Gap

| | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| Run 1 | 520.9 ÷ 337.5 = **1.54×** | 520.9 ÷ 51.2 = **10.2×** | 337.5 ÷ 51.2 = 6.6× |
| Run 2 | 520.2 ÷ 338.4 = **1.54×** | 520.2 ÷ 51.2 = **10.2×** | 338.4 ÷ 51.2 = 6.6× |
| 8 processes | **1.55–1.65×** | **10.3–11.1×** | 6.6–6.7× |

Unlike the word count, the engine's own code is a large part of the gap: 84 ns of a row's 239 are
`BlockWriter`'s, beyond what the fastest CPython needs.

## Where a row's time goes

From the breakdown process, where `BlockWriter` took 264.6 ns a row. Each line adds to the one before:

| Step | Per row | How it was measured |
| --- | --- | --- |
| Iterate over the 2,176,388 rows | 10.5 ns | `for record in records: pass` |
| + `pack(len(record))`: a C call that makes a 4-byte `bytes` | 37.9 ns | 48.4 − 10.5 |
| + the fit check, two `+=` and, per block, `pwrite`, a new buffer and the deletion | 112.2 ns | `one_loop`: 160.6 − 48.4 |
| + a method call per row, loading `self.pending` | 25.5 ns | a `write()` with locals: 186.1 − 160.6 |
| + generic lookups of `HEADER.size` and `HEADER.pack`, and two stores to `self.pending` | 78.5 ns | `BlockWriter`: 264.6 − 186.1 |

- **The loop alone costs 10.5 ns a row, twice perf/000's 5.1 ns per list item.** Each iteration adds
  a reference to its row and later drops it, which writes to the row's own 80-byte object. The rows
  span 174 MB, so every one of those writes misses the caches. Reading and writing back one 64-byte
  line per row is 2 × 64 × 2,176,388 = 279 MB in 22.8 ms, 12.2 GB/s: near the 17.3 GB/s that one core
  reads from DRAM (an estimate of the traffic, not a measurement).
- **The kernel's part of the 112.2 ns** is (21.4 + 7.0) ms ÷ 2,176,388 = 13.0 ns, using C's timings for
  the same blocks. The remaining ~99 ns are the check and the two appends (an estimate by
  subtraction). Neither `+=` specializes: each goes through `PyNumber_InPlaceAdd` to bytearray's
  concatenation, which asks the right side for a buffer, grows the array if needed and copies.
- **An empty method call costs 14.4 ns:** 24.9 ns a row against the bare loop's 10.5.
- **The 78.5 ns come mostly from `HEADER` being imported.** Since CPython 3.12, the compiler does not
  emit the method-call form of `x.m(...)` when `x` is a name the module imports, because it might be a
  module. So `HEADER.pack(...)` compiles to a plain `LOAD_ATTR` and a `PUSH_NULL`.
  - Measured: a function compiled with `H` imported gets `LOAD_ATTR pack` and `PUSH_NULL`; with `H`
    assigned, it gets `LOAD_ATTR pack + NULL|self`.
  - `H.pack(5)` costs 100.7 ns against 73.9 ns, 27 ns more per call.
  - The plain `LOAD_ATTR` on a `Struct` cannot specialize. Every row looks `pack` up on the type
    again and builds a bound-method object to call it. `HEADER.size` is a second unspecialized
    lookup.

## System calls and memory

- **System calls.** Per segment: one `openat`, 1,701 `pwrite64`s (one per block), one `close` and one
  `unlink`. `strace -c` counted the 1,701 `pwrite64` calls, and 7.1 ms in `unlink`.
- **Page faults.** None per timed call, for either function. The 64 KiB buffers reuse heap memory, and
  tmpfs allocates the segment's pages inside `pwrite`, which does not count as a page fault of the
  process.
- **The writer's memory.** One block of up to 64 KiB, plus up to an eighth of growth slack, and 1,701
  descriptor tuples.
- **The segment's memory.** 111,431,680 bytes allocated for 111,386,721 bytes of records and headers:
  page alignment costs 0.04% when blocks are full. It shows in `/proc/meminfo` as `Shmem`.

## Bytecode

`dis.dis(BlockWriter.write, adaptive=True)` after 10,000 calls, CPython 3.14.4
(`work/shm-write-breakdown-7abdb39.txt`):

```
 27   LOAD_GLOBAL_BUILTIN (len + NULL); LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending)
      CALL_LEN 1; LOAD_GLOBAL_MODULE (HEADER); LOAD_ATTR (size); BINARY_OP_ADD_INT (+)
      LOAD_GLOBAL_BUILTIN (len + NULL); LOAD_FAST_BORROW (record); CALL_LEN 1; BINARY_OP_ADD_INT (+)
      LOAD_GLOBAL_MODULE (BLOCK); COMPARE_OP_INT (bool(>)); POP_JUMP_IF_FALSE (to L1); NOT_TAKEN
 28   LOAD_FAST_BORROW (self); LOAD_ATTR_METHOD_WITH_VALUES (flush + NULL|self); CALL_PY_EXACT_ARGS 0; POP_TOP
 29   L1: LOAD_FAST_BORROW (self); COPY 1; LOAD_ATTR_INSTANCE_VALUE (pending); LOAD_GLOBAL_MODULE (HEADER)
      LOAD_ATTR (pack); PUSH_NULL; LOAD_GLOBAL_BUILTIN (len + NULL); LOAD_FAST_BORROW (record); CALL_LEN 1
      CALL_BUILTIN_FAST 1; BINARY_OP (+=); SWAP 2; STORE_ATTR_INSTANCE_VALUE (pending)
 30   LOAD_FAST_BORROW (self); COPY 1; LOAD_ATTR_INSTANCE_VALUE (pending); LOAD_FAST_BORROW (record)
      BINARY_OP (+=); SWAP 2; STORE_ATTR_INSTANCE_VALUE (pending); LOAD_CONST_IMMORTAL (None); RETURN_VALUE
```

- **A row that fits runs 37 instructions** inside `write()`: `RESUME_CHECK` and lines 27, 29 and 30,
  without `NOT_TAKEN`, which runs only when the jump is not taken. Line 28 runs about once in 1,280
  rows.
- **Most instructions specialized.**
  - `CALL_LEN` calls `len` without the general call machinery.
  - `BINARY_OP_ADD_INT` and `COMPARE_OP_INT` work on the ints directly.
  - `LOAD_ATTR_INSTANCE_VALUE` and `STORE_ATTR_INSTANCE_VALUE` read and write `self.pending` at a fixed
    slot.
- **Three did not specialize:** `LOAD_ATTR (size)`, `LOAD_ATTR (pack)` and `BINARY_OP (+=)`.
- **`self.pending += x` is load, add, store:** `COPY`, `LOAD_ATTR`, `BINARY_OP (+=)`, `SWAP`,
  `STORE_ATTR`. The store puts back the object that was already there, twice per row.

## Next steps

1. **Next commit: rewrite `write()`.** Keep `pending` in a local, and take `HEADER.pack` and
   `BLOCK - HEADER.size` from module globals.
   - Measured beforehand: 385.6–400.7 ms against 527.3–567.5 ms across the same 8 processes, 26–30%
     faster, and its spread halves.
   - That leaves about 50 ms of method calls above `one_loop`.
2. **Not now: a method that writes many records in one call.** It would reach `one_loop`, about 13%
   below the rewritten `write()`. Wait until the shuffle shows the writer matters.
3. **Compare variants within one process, or across several processes.** Between processes,
   Python-heavy loops here vary by up to 8%.

## Résumé impact

None yet. The writer is one piece of the shared-memory shuffle. Its bullet should come from the
milestone's transfer benchmark against `multiprocessing.Queue`, and from the fix above once a record
measures it.
