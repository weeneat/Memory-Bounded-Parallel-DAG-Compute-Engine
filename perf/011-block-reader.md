# Perf record 011: the `/dev/shm` block reader

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` at `0f3739a` "Read one block by mapping only its pages"; benchmark `bench/shm.py` at `929d0ea` |
| Command | `taskset -c 3 python3 -m bench.shm`, run twice at `929d0ea` (`work/bench-shm-reader.txt`). `dagrun/` is unchanged since `0f3739a`; `ec46d2d` and `8d4de58` changed documents only |
| Same-session ideal | `work/shm_read` from `bench/shm_read.c` on CPU 3 (`work/shm-read-c-0f3739a.txt`) |
| Practical baseline | `pread_block` in the benchmark: one `os.pread` per block, then `read_block`'s loop. The fastest of the variants in `work/shm_read_variants_0f3739a.py` (`work/shm-read-variants-0f3739a.txt`) |
| Diagnostics | the parse of one block from three buffers, and the mapping and `pread` cycles alone (`work/shm_read_parse_0f3739a.py`, `.txt`); `unpack_from` on five kinds of buffer (`work/unpack_buffers_0f3739a.py`, `.txt`); the mmap module's buffer functions, disassembled with `objdump -d`; `strace` of one call of each reader (`work/one_read_0f3739a.py`, `work/one_pread_929d0ea.py`); specialized bytecode (`work/dis_read_0f3739a.py`, `work/dis-read-0f3739a.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; one core, CPU 3 |
| State at start | Quiet for the benchmark: load average 0.12 and 0.26 before the two runs. MemAvailable 3,668 and 3,683 MiB; swap in use 17,978 MiB. The C ideal and the `unpack_from` comparison ran at 10:41, at load 0.48–0.52 and falling, with nothing else running. Their first runs overlapped an `ssh-add` that the desktop's SSH agent left spinning on CPU 3 from 10:31 until it was stopped at 10:40, so they were discarded. The benchmark (10:12) and the parse diagnostics (10:20) ran before it |
| Workload | The 2,176,388 log rows of records 009 and 010, written once into one segment of 1,701 blocks. Each timed call reads every block and drops its rows, as a reducer that consumes them would. 7 timed calls per reader |

## What changed

`read_block((name, offset, length))` opens the segment read-only and maps only that block. It closes its
descriptor, copies each record out of the mapping as `bytes` and unmaps before returning.

## Results

| Run | `read_block` | `pread_block` |
| --- | --- | --- |
| 1 | 360.9 ms [360.0–362.5], 165.8 ns a row, 271.4 MiB/s | 330.7 ms [329.0–331.8], 151.9 ns a row, 296.1 MiB/s |
| 2 | 361.5 ms [359.2–363.3], 166.1 ns a row, 270.8 MiB/s | 330.0 ms [327.5–335.2], 151.6 ns a row, 296.7 MiB/s |

Each time is the median of 7 calls, with the range in brackets. Per block, `read_block` takes 212.1 and
212.5 µs; `pread_block` takes 194.4 and 194.0 µs.

## Ideal on this host

`bench/shm_read.c` writes the same rows into a segment as `bench/shm_write.c` does. Then it reads every
block back 7 times in each of four ways. Where records are parsed, each is copied out to a 64 KiB buffer,
as slicing copies it into a new object. Two runs, each the median of 7 passes over the 1,701 blocks:

| C pass | Run 1 | Run 2 | Per block |
| --- | --- | --- | --- |
| `pread` each block, copy each record out | **18.9 ms** [18.6–20.4] | 19.2 ms [18.7–19.9] | 11.1–11.3 µs |
| `mmap` each block, copy each record out, `munmap` | 25.0 ms [24.3–26.2] | 24.5 ms [24.1–26.8] | 14.4–14.7 µs |
| `pread` each block, nothing parsed | 11.6 ms [11.5–12.7] | 11.5 ms [11.4–12.3] | 6.8 µs |
| `mmap` each block, read one byte of each page, `munmap` | 11.7 ms [11.6–12.1] | 11.7 ms [11.6–13.3] | 6.9 µs |

Every pass opens and closes the block's segment, as `read_block` does, and the passes that parse
return all 2,176,388 records.

- **The ideal is the cheapest pass, `pread` and copy each record out:** 18.9 ms in run 1 and 19.2 ms
  in run 2, 8.7–8.8 ns a row. This record uses 18.9 ms.
- **The system calls cost about the same either way.** Opening, `pread`ing and closing take 6.8 µs a
  block. Opening, mapping, reading a byte of each page and unmapping take 6.9 µs.
- **What differs is where the block is read from DRAM.** The segment, 111 MB, is nine times the 12 MiB
  L3, so every block comes from DRAM once a pass. `pread`'s copy does that read inside the kernel and
  leaves the copy in the core's 256 KiB L2, so parsing it afterwards costs 7.3–7.7 ms in all, 3.4–3.5 ns
  a record. A mapped block is read by the parse itself, which then costs 12.8–13.3 ms, 5.9–6.1 ns a
  record. Each is a parsing pass less the same pass without parsing (estimates by subtraction).
  Mapping saves the copy into a buffer but not the read from DRAM, and making and removing the mapping
  costs about what the copy did. This is an interpretation of the four timings.
- **The rows become perf/000 rows.**

## Practical in CPython

`pread_block`: **330.7 and 330.0 ms**. The variants, each returning exactly the rows written, on
CPU 3:

| Variant | Every row kept | Each block's rows dropped |
| --- | --- | --- |
| `read_block` | 401.4 ms | 370.4 ms |
| `mmap` with `trackfd=False` (no duplicate descriptor) | 392.5 ms | 362.3 ms |
| `mmap` with `MAP_POPULATE` | 395.4 ms | |
| One `pread` per block | 366.8 ms | **329.4 ms** |
| One `pread` per block, segment opened once | 362.6 ms | |
| One mapping of the whole segment, which DESIGN.md rules out | 370.8 ms | |

**Keeping every row makes the call fault in 187 MB of new memory.** That is 45,680 minor faults with
`pread` and 47,381 mapped: about 174 MB for 2.2 million row objects of about 80 bytes, and 17 MB for the
list that holds them.

- **Why the memory is new each call:** pymalloc gets it in 1 MiB arenas and returns each arena to the
  kernel when it empties, so every call faults it in again.
- **What that costs:** at perf/000's 1.45 µs a first touch, about 66 ms (an estimate).
- **Why the columns differ by less, 30–37 ms:** the variant script frees the kept rows after stopping
  the clock, while the variants that drop rows free each block's rows inside the timing.
- **What dropping leaves:** one fault per mapped block, 1,701 a call, and none for `pread`. So the kernel
  maps all 16 pages of a block on its first fault (its fault-around).

## Gap

| | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| Run 1 | 360.9 ÷ 330.7 = **1.09×** | 360.9 ÷ 18.9 = **19.1×** | 330.7 ÷ 18.9 = 17.5× |
| Run 2 | 361.5 ÷ 330.0 = **1.10×** | 361.5 ÷ 18.9 = **19.1×** | 330.0 ÷ 18.9 = 17.5× |

Against C reading the way `read_block` does, mapping each block (25.0 and 24.5 ms), the gap is
14.4–14.8×.

## Where a block's time goes

From `work/shm-read-parse-0f3739a.txt`: one full block of 1,280 rows, timed hot, best of 7. The three
parses are interleaved, so no buffer always runs first:

| Step | Per block | Per record |
| --- | --- | --- |
| Parse from the mapping, as `read_block` does | 189.1 µs | 147.7 ns |
| Parse from a `bytes` copy, as `pread_block` does | 177.4 µs | 138.6 ns |
| Parse from a `memoryview` of the mapping, keeping `memoryview` slices, no copy | 207.5 µs | 162.1 ns |
| Map, touch one byte, unmap: `openat`, `fstat`, dup, `mmap`, two `close`s, a fault, `munmap` | 9.88 µs | |
| The same with `trackfd=False` | 9.40 µs | |
| `openat`, `pread64` of the block, `close` | 3.85 µs | |
| `openat` and `close` alone | 1.01 µs | |

- **Parsing is nearly all of it:** 189.1 of the 199.0 µs that a hot block costs `read_block`.
  C parses and copies out a record of cached bytes in 3.4–3.5 ns. Python takes 138.6 ns from a `bytes`
  copy, 39–41 times as long. That is most of the gap to the ideal: about 140 ns of interpreted work for
  each of a block's 1,280 records.
- **The hot parts account for the whole difference between the two readers.** Mapping costs 6.0 µs
  more than `pread` (9.88 against 3.85), and parsing from the mapping costs 11.7 µs more (189.1 against
  177.4). That predicts 17.7 µs a block; the benchmark measured 17.7 and 18.5 µs.
- **Of the 9.1 ns a record that the mapping adds to parsing, 6.7 ns is `unpack_from`:** 58.4 against
  51.7 ns at offset 4000. Slicing costs about the same from either: 26.6 against 26.1 ns.
  - `unpack_from` asks its argument for a buffer view, and releases it, for every record.
  - **Counting views is not the cause.** A `bytearray` counts its views as an mmap does, yet
    `unpack_from` costs only 1.3–1.7 ns more on it than on `bytes`. On an anonymous mmap it costs
    6.8 ns more, at either offset tried.
  - **Nor is the mapped memory.** Through a `memoryview`, the mapping and `bytes` cost the same:
    71.0–71.5 against 71.3–71.5 ns.
  - **So the cause is the mmap object's own buffer functions** (`work/unpack-buffers-0f3739a.txt`).
  - **Only differences within one process count.** One `unpack_from` on `bytes` took 65.5 ns in that
    process and 51.7 ns in the parse diagnostics' process; the differences agree, the absolute times
    do not.
  - Disassembled, the mmap's two buffer functions are short. `getbuffer` checks that the map is open,
    calls `PyBuffer_FillInfo` back in the interpreter through the PLT and adds 1 to the map's count of
    views; `releasebuffer` subtracts 1.
  - They live in `mmap.cpython-314-x86_64-linux-gnu.so`, a separately loaded module, while `_struct`
    is built into the interpreter.
  - What in those calls costs 7 ns was not measured further: this host allows no hardware counters.
- **In the full run, each reader takes about 13 µs a block more than its hot parts:** 212.1 against
  199.0, and 194.4 against 181.3. This covers blocks that come from DRAM and the differences between
  processes seen in record 010 (an estimate).

## System calls

- **`read_block`, seven per block:** `openat`, `fstat`, `fcntl(F_DUPFD_CLOEXEC)`, `mmap`, `close`,
  `close`, `munmap`.
- **`pread_block`, three:** `openat`, `pread64`, `close`.
- **`trackfd=False`** would drop the `fcntl` and one `close`. Python 3.13 added that parameter.

## Bytecode

`dis.dis(read_block, adaptive=True)` after three passes over 3,000 blocks, CPython 3.14.4
(`work/dis-read-0f3739a.txt`). The per-record loop:

```
 71   L4: LOAD_FAST_BORROW_LOAD_FAST_BORROW (pos, length); COMPARE_OP_INT (bool(<)); POP_JUMP_IF_FALSE (to L5); NOT_TAKEN
 72   LOAD_GLOBAL_MODULE (UNPACK + NULL); LOAD_FAST_BORROW_LOAD_FAST_BORROW (window, pos)
      CALL_BUILTIN_FAST_WITH_KEYWORDS 2; UNPACK_SEQUENCE_TUPLE 1; STORE_FAST (size)
 73   LOAD_FAST_BORROW (pos); LOAD_GLOBAL_MODULE (HEAD); BINARY_OP_ADD_INT (+=); STORE_FAST (pos)
 74   LOAD_FAST_BORROW (records); LOAD_ATTR_METHOD_NO_DICT (append + NULL|self)
      LOAD_FAST_BORROW_LOAD_FAST_BORROW (window, pos); LOAD_FAST_BORROW_LOAD_FAST_BORROW (pos, size)
      BINARY_OP_ADD_INT (+); BINARY_SLICE; CALL_LIST_APPEND 1; POP_TOP
 75   LOAD_FAST_BORROW_LOAD_FAST_BORROW (pos, size); BINARY_OP_ADD_INT (+=); STORE_FAST (pos); JUMP_BACKWARD_NO_JIT (to L4)
```

- **A record runs 24 instructions.** `NOT_TAKEN` is listed but skipped, as in record 009: when
  `POP_JUMP_IF_FALSE` falls through, it steps over the `NOT_TAKEN` after it. That instruction exists
  only for `sys.monitoring`'s branch events.
- **Every instruction that has specialized forms uses one.** Two still do general work:
  - **`CALL_BUILTIN_FAST_WITH_KEYWORDS`** calls `unpack_from`. That takes a buffer view of `window`,
    the cost measured above, and returns a new 1-tuple, which `UNPACK_SEQUENCE_TUPLE` takes apart.
  - **`BINARY_SLICE`** has no specialized form. It builds a slice object and calls the window's
    subscript, which allocates the new `bytes`.
- **`UNPACK` and `HEAD` are read with `LOAD_GLOBAL_MODULE`.** This applies the lesson of record 009
  from the start.

## Next steps

1. **Decide between mapping and `pread` at the end of milestone 2.**
   - `pread` is 9% faster here, and C shows the same direction (18.9–19.2 against 24.5–25.0 ms).
   - DESIGN.md's reason to map windows is never to map a whole segment under a memory cap, and that
     holds for `pread` too.
   - But mapping is the documented mechanism, and the end-to-end transfer benchmark against
     `multiprocessing.Queue` is the right place to judge it.
2. **If mapping stays, pass `trackfd=False`.** It saves two system calls a block and about 2%.
3. **Not now: a block layout with every length first.** One `struct.unpack_from` per block could then
   read all 1,280 lengths, instead of one call, one buffer view and one tuple per record. It changes
   the block format, so it waits until the reduce side shows the parse matters. The saving is
   unmeasured.

## Résumé impact

None yet. The reader's numbers become résumé material through the milestone's transfer benchmark.
