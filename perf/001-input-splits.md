# Perf record 001: newline-aligned input splits

> **Measured under load.** Seven stuck `ssh-add` processes kept about six of this host's CPUs busy
> during this record. [Record 007](007-quiet-host.md) re-measures its main results on a quiet host:
> absolute times about halved, and the before-and-after comparisons held.

| | |
| --- | --- |
| Measured code | `dagrun/splits.py` at `9661607` "Split input files into newline-aligned byte ranges". The runs report HEAD `560ab66`, whose `dagrun/` is identical (`git diff --quiet 9661607 560ab66 -- dagrun`). |
| Command | `taskset -c 2 python3 -m bench.splits`, run twice; raw output in `work/bench-splits-9661607.txt` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, pinned to CPU 2 |
| State at start | MemAvailable 3,921 and 3,916 MiB; swap in use 17,525 MiB both times |
| Input | `work/access-256MiB-seed7.csv` from `make_log(path, 256 MiB, seed=7)`: 268,842,039 bytes, 5,580,000 lines of 48.2 bytes on average, SHA-256 `d5d856d0…108d793f`; warm page cache |
| Repetitions | 7 timed calls after one warm-up call; `split_ranges` 1,000 calls |

## What the code does

`split_ranges(path, 4)` makes six system calls: `open`, `fstat`, one 128 KiB `pread` per interior cut
point (three) and `close`. `read_lines` opens the file once per range, refills its 128 KiB buffer with
one `read` per 128 KiB (about 2,050 in all), and for each line runs 27 bytecode instructions. The generator
accounts for 24 of them and the caller's `for` loop for 3. The specialized listing of the per-line loop,
from `dis.Bytecode(read_lines, adaptive=True)` after 5,000 lines:

```
43  LOAD_FAST_BORROW_LOAD_FAST_BORROW (start, end); COMPARE_OP_INT (<); POP_JUMP_IF_FALSE; NOT_TAKEN
44  LOAD_FAST_BORROW (f); LOAD_ATTR_METHOD_LAZY_DICT (readline); LOAD_FAST_BORROW_LOAD_FAST_BORROW (end, start)
    BINARY_OP_SUBTRACT_INT; CALL_METHOD_DESCRIPTOR_FAST 1; STORE_FAST (line)
45  LOAD_FAST_BORROW (line); TO_BOOL; POP_JUMP_IF_TRUE
47  LOAD_FAST_BORROW (start); LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (line); CALL_LEN
    BINARY_OP_ADD_INT (+=); STORE_FAST (start)
48  LOAD_FAST_BORROW (line); YIELD_VALUE; RESUME_CHECK; POP_TOP; JUMP_BACKWARD_NO_JIT
caller: FOR_ITER_GEN; STORE_FAST (_); JUMP_BACKWARD_NO_JIT
```

The specializer turned almost every instruction into its fast form. `TO_BOOL` on a bytes object stays
generic, and `CALL_METHOD_DESCRIPTOR_FAST` still runs the full C method call: it converts the size
argument, then runs the buffered reader's memchr and allocates one bytes object per line.

## Results

| Code | Run 1 median [min–max] | Run 2 median [min–max] | Throughput | Per line |
| --- | --- | --- | --- | --- |
| `os_ceiling`: `readinto` a reused 128 KiB buffer | 33.4 ms [32.3–35.0] | 28.7 ms [27.7–30.7] | 8.0–9.4 GB/s | 5.1–6.0 ns |
| `python_floor`: `for line in f` | 361 ms [259–473] | 324 ms [278–468] | 0.74–0.83 GB/s | 58–65 ns |
| `ours`: `split_ranges` + `read_lines` over 4 ranges | 1,306 ms [1,140–1,346] | 1,282 ms [1,164–1,418] | 0.21 GB/s | 230–234 ns |
| `split_ranges(path, 4)` alone | 29 µs [27–106] | 32 µs [30–142] | — | — |

The floor's wide range (259–473 ms) comes from a busy host with 17 GiB swapped out. The two runs' medians
differ by 2% for ours, 11% for the floor and 16% for the ceiling.

## Ideal on this host

The least work is to copy 268,842,039 bytes out of the page cache and find 5,580,000 newlines in them.

- Copy at the page-cache read rate: 268,842,039 B ÷ 8.4 GB/s = **32.0 ms**. `os_ceiling` measured
  28.7–33.4 ms, which agrees.
- Find newlines: each 128 KiB chunk is still in L2 after the copy, where memchr runs at 63.8 GB/s:
  268,842,039 B ÷ 63.8 GB/s = **4.2 ms**.
- Ideal for one process: 32.0 + 4.2 = **36.2 ms**, which is 6.5 ns per line or 7.4 GB/s.
- Ideal for four processes (estimate): copies share DRAM, and DRAM reads top out at 18.8 GB/s, so
  268,842,039 B ÷ 18.8 GB/s = 14.3 ms, plus 4.2 ÷ 4 = 1.1 ms of scanning, for **15.4 ms**. That is 2.4×
  the single-process ideal, not 4×.
- From a cold cache (estimate): at the measured NVMe rate, 268,842,039 B ÷ 2.0 GB/s = 134 ms.

## Practical in CPython

Python code downstream needs every line as a bytes object. `for line in f` is the cheapest standard
library loop that makes one, at 324–361 ms (58–65 ns per line). That is 8.9–10.0× the ideal: CPython can
reach about 10–11% of this machine's limit when it reads line by line. The cost goes to allocating and
freeing an object for every 48 bytes, plus one interpreter loop step.

## Gap

| Comparison | Run 1 | Run 2 |
| --- | --- | --- |
| ours ÷ practical | 1,306 ÷ 361 = **3.6×** | 1,282 ÷ 324 = **4.0×** |
| ours ÷ ideal (1 process) | 1,306 ÷ 36.2 = **36×** | 1,282 ÷ 36.2 = **35×** |
| share of the ideal reached | 2.8% | 2.8% |
| `split_ranges` ÷ its ideal (estimate) | 29 ÷ 6 ≈ 5× | 32 ÷ 6 ≈ 5× |

For `split_ranges`, the ideal is one 4 KiB `pread` per cut (3 × 1.4 µs), because the next newline is
about 24 bytes away. The three other calls cost about 0.6 µs each, an estimate, for roughly 6 µs in all.
Copying three 128 KiB reads that are mostly unused costs 3 × 10.1 µs = 30 µs, which matches the
measurement. It is 0.002% of the read time, so it is not worth changing now.

## Where the extra time per line goes

Measured on the same core in one session (medians of 7 runs). Each row adds one piece to the row above:

| Loop over the 5.58 M lines | ns per line | Added |
| --- | --- | --- |
| iterate a list of them | 12.1 | — |
| yield them from a generator | 33.4 | 21 for the generator switch |
| `for line in f` (memchr, allocate, loop) | 67.0 | — |
| `for line in f` inside a generator, with `start += len(line)` and an end check | 151.1 | 84 for the generator and bookkeeping |
| ours: `f.readline(end - start)` in a `while` loop | 253.0 | 102 for the method call and `TO_BOOL` |

## Next steps

1. **Iterate the file instead of calling `readline(limit)`.** Measured at 843 ms against 1,412 ms in
   the same session, 1.67× faster. Without the limit, a file that changed during a job could let one line
   run past `end`. The position check would still stop right after that line, and the design already
   requires inputs to stay unchanged during a job.
2. **Hand tasks a batch of lines per 128 KiB read** instead of one line per generator step. That would
   remove the generator switch and the bookkeeping: about 67 + 12 = 80 ns per line, roughly 3× faster
   (an estimate, not measured).
3. **Read 4 KiB first when looking for a cut's newline.** This saves about 25 µs per job (an estimate),
   which is negligible.

## Résumé impact

No throughput claim yet: line reading is a building block. This record and `000-host-ceilings.md` support
the methodology bullet in PROGRESS.md.
