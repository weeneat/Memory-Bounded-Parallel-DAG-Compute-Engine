# Perf record 002: block reads

> **Measured under load.** Seven stuck `ssh-add` processes kept about six of this host's CPUs busy
> during this record. [Record 007](007-quiet-host.md) re-measures its main results on a quiet host:
> absolute times about halved, and the before-and-after comparisons held.

| | |
| --- | --- |
| Measured code | `dagrun/splits.py` at `3802b90` "Read ranges in blocks and split their lines in C" |
| Command | `taskset -c 2 python3 -m bench.splits`, run twice; raw output in `work/bench-splits-3802b90.txt` |
| Alternatives | `taskset -c 2 python3 -m work.line_readers_3802b90`, one run that rotates nine readers through 11 rounds; output in `work/line-readers-3802b90.txt` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, pinned to CPU 2; load average 6.3 |
| State at start | MemAvailable 4,100 and 4,096 MiB; swap in use 17,510 MiB both times |
| Input | `work/access-256MiB-seed7.csv`, as in record 001: 268,842,039 bytes, 5,580,000 lines, warm page cache |
| Repetitions | 7 timed calls after one warm-up call; `split_ranges` 1,000 calls; alternatives 11 calls each |

## What the code does

Each of the 4 ranges costs one `open`, 513 `pread`s of up to 128 KiB and one `close`. `strace -c` counts
2,057 `pread64` calls for the whole job: 2,052 blocks, the 3 cut-point scans and 2 more, likely from
the interpreter. That is one read per 128 KiB, as before. Each cut block
rereads its partial last line, 24 bytes on average and 49 KB in all (0.02%).

- **Per block (2,052):** 55 bytecode instructions in `read_blocks`. `pread` returns a new 128 KiB bytes
  object, `rfind` finds its last `\n` and `block[:cut]` copies everything before it into a second
  object. `map` wraps the result in a `BytesIO`, which keeps a reference instead of copying.
- **Per line (5.58 M):** 3 bytecode instructions in the caller. The rest is C: `chain` asks the current
  `BytesIO` for its next line, which runs memchr to the next `\n` and allocates a 48-byte bytes object.
  Rebinding `_` frees the previous line, so the allocator hands back the same memory, still in L1.

Specialized bytecode after one full pass, from `dis.dis(read_blocks, adaptive=True)` (full listing in
`work/dis-3802b90.txt`), on the path a cut block takes:

```
45  LOAD_FAST_BORROW_LOAD_FAST_BORROW (start, end); COMPARE_OP_INT (<); POP_JUMP_IF_FALSE; NOT_TAKEN
46  LOAD_GLOBAL_MODULE (os); LOAD_ATTR_MODULE (pread); PUSH_NULL; LOAD_FAST_BORROW (fd)
    LOAD_GLOBAL_BUILTIN (min); LOAD_GLOBAL_MODULE (CHUNK); LOAD_FAST_BORROW_LOAD_FAST_BORROW (end, start)
    BINARY_OP_SUBTRACT_INT; CALL_BUILTIN_FAST_WITH_KEYWORDS 2; LOAD_FAST_BORROW (start)
    CALL_BUILTIN_FAST 3; STORE_FAST (block)
47  LOAD_FAST_BORROW (block); TO_BOOL; POP_JUMP_IF_TRUE
49  LOAD_FAST_BORROW (start); LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (block); CALL_LEN
    BINARY_OP_ADD_INT; LOAD_FAST_BORROW (end); COMPARE_OP_INT (<); POP_JUMP_IF_FALSE; NOT_TAKEN
50  LOAD_FAST_BORROW (block); LOAD_ATTR_METHOD_NO_DICT (rfind); LOAD_CONST_MORTAL (b'\n')
    CALL_METHOD_DESCRIPTOR_FAST 1; LOAD_SMALL_INT 1; BINARY_OP_ADD_INT; STORE_FAST (cut)
51  LOAD_FAST_BORROW (cut); LOAD_SMALL_INT 0; COMPARE_OP_INT (==); POP_JUMP_IF_FALSE
55  LOAD_FAST_BORROW (block); LOAD_CONST_IMMORTAL (None); LOAD_FAST_BORROW (cut); BINARY_SLICE
    STORE_FAST (block)
56  LOAD_FAST_BORROW (start); LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (block); CALL_LEN
    BINARY_OP_ADD_INT (+=); STORE_FAST (start)
57  LOAD_FAST_BORROW (block); YIELD_VALUE; RESUME_CHECK; POP_TOP; JUMP_BACKWARD_NO_JIT
caller, per line: FOR_ITER; STORE_FAST (_); JUMP_BACKWARD_NO_JIT
```

- 55 instructions per block come to 0.02 per line, down from 27 per line in record 001.
- `BINARY_SLICE` has no specialized form for bytes. It allocates and copies the slice, unless the
  slice covers the whole block, in which case it returns the block itself.
- Lines 52–53, which read a line longer than a block, kept their generic forms (`LOAD_GLOBAL`, `CALL`,
  `BINARY_OP`). The specializer never saw them run, because no line in this input is longer than 50 bytes.
- The caller runs the generic `FOR_ITER`, not `FOR_ITER_GEN`, because `chain` is a C iterator. No Python
  frame is resumed per line.

## Results

| Code | Run 1 median [min–max] | Run 2 median [min–max] | Throughput | Per line |
| --- | --- | --- | --- | --- |
| `os_ceiling`: `readinto` a reused 128 KiB buffer | 34.7 ms [34.3–36.1] | 32.7 ms [29.1–35.9] | 7.7–8.2 GB/s | 5.9–6.2 ns |
| `python_floor`: `for line in f` | 366.4 ms [272.3–460.3] | 343.5 ms [276.6–470.1] | 0.73–0.78 GB/s | 61.6–65.7 ns |
| `ours`: `split_ranges` + `read_lines` over 4 ranges | 369.1 ms [246.9–395.5] | 386.2 ms [279.7–470.0] | 0.70–0.73 GB/s | 66.2–69.2 ns |
| `split_ranges(path, 4)` alone | 33 µs [32–101] | 44 µs [41–124] | — | — |

The spreads overlap: ours ran as fast as 246.9 ms and the floor as slow as 470.1 ms, so on this busy
host the two are within noise of each other. Record 001 measured `ours` at 1,282–1,306 ms in a similar
machine state, so this commit is 3.3–3.5× faster
(1,282 ÷ 386.2 and 1,306 ÷ 369.1).

## The alternatives in one session

Each reader that makes lines was checked to yield the same 5,580,000 lines as `f.readlines()`. All
read the same 4 ranges, except the floor, which reads the file in one pass.

| Reader | Median [min–max] | Per line | ÷ floor |
| --- | --- | --- | --- |
| `pread` 128 KiB blocks, no lines | 32.6 ms [31.2–37.2] | 5.8 ns | — |
| `read_blocks` alone | 74.2 ms [67.9–88.2] | 13.3 ns | — |
| floor: `for line in f` | 348.8 ms [267.8–475.8] | 62.5 ns | 1.00 |
| **ours: `read_lines`, a `BytesIO` per block** | **368.1 ms [280.3–459.7]** | **66.0 ns** | **1.06** |
| a `FileIO` subclass whose `readinto` stops at `end` | 474.9 ms [351.1–642.4] | 85.1 ns | 1.36 |
| `readlines(hint)` batches | 571.5 ms [519.8–663.9] | 102.4 ns | 1.64 |
| `splitlines(keepends=True)` per block | 589.4 ms [508.2–659.5] | 105.6 ns | 1.69 |
| `for line in f` with a position check in a generator | 828.6 ms [704.6–926.7] | 148.5 ns | 2.38 |
| `readline(limit)`, the code of record 001 | 1,353.0 ms [1,206.5–1,432.2] | 242.5 ns | 3.88 |

- **The `FileIO` subclass** pays for its type, not its code. A subclass that overrides nothing adds the
  same 20 ns per line (90.3 against 70.4 ns in `work/fileio-subclass-check.txt`). `BufferedReader` checks
  whether its raw file is closed before every line. It reads the flag directly only when the raw file is
  exactly a `FileIO`; otherwise it looks up the `closed` attribute through Python.
- **Batches of lines** keep about 2,700 line objects alive per 128 KiB. Probably for that reason,
  allocation keeps reaching fresh memory instead of reusing the block it just freed. They were 64–69%
  slower than the floor.

## Ideal on this host

Unchanged from record 001, since the least work is unchanged: copy 268,842,039 bytes out of the page
cache and find 5,580,000 newlines.

- Copy: 268,842,039 B ÷ 8.4 GB/s = **32.0 ms**. `os_ceiling` measured 32.7–34.7 ms.
- Find newlines in chunks that are still in L2: 268,842,039 B ÷ 63.8 GB/s = **4.2 ms**.
- Ideal for one process: 32.0 + 4.2 = **36.2 ms**, which is 6.5 ns per line.

## Practical in CPython

`for line in f` is still the cheapest standard library code that hands Python one bytes object per
line: 343.5–366.4 ms in the official runs. Batching made lines slower, not faster. Practical ÷ ideal is
343.5 ÷ 36.2 = 9.5× to 366.4 ÷ 36.2 = 10.1×. CPython reaches about 10% of this machine's limit whenever
it creates an object per line.

## Gap

| Comparison | Run 1 | Run 2 | One session |
| --- | --- | --- | --- |
| ours ÷ practical | 369.1 ÷ 366.4 = **1.01×** | 386.2 ÷ 343.5 = **1.12×** | 368.1 ÷ 348.8 = **1.06×** |
| ours ÷ ideal (1 process) | 369.1 ÷ 36.2 = **10.2×** | 386.2 ÷ 36.2 = **10.7×** | 368.1 ÷ 36.2 = **10.2×** |
| share of the ideal reached | 9.8% | 9.4% | 9.8% |
| speedup over `9661607` | 1,306 ÷ 369.1 = 3.5× | 1,282 ÷ 386.2 = 3.3× | 1,353.0 ÷ 368.1 = 3.7× |

Ours is within 1–12% of the practical time. The remaining 10× gap to the ideal is the cost of making
one Python object per line.

## Where the time goes per line

From the one-session run, each row adds work to the row above:

| Step | ns per line | Added |
| --- | --- | --- |
| `pread` into new 128 KiB blocks | 5.8 | — |
| `read_blocks`: `rfind`, `block[:cut]` and the generator | 13.3 | 7.5: 41.6 ms, 20 µs a block |
| `read_lines`: split each block into lines in C | 66.0 | 52.7 |

The slice copy probably accounts for most of the 20 µs per block. This is an estimate: copying 131 KB at
the 7.74 GB/s measured memcpy rate takes 16.9 µs. Splitting lines with `BytesIO` costs 52.7 ns per line,
against 62.5 − 5.8 = 56.7 ns for `BufferedReader` in the floor. That wins back about half of the block
overhead (4.0 of 7.5 ns), a difference within this run's noise.

## Next steps

1. **Skip the slice copy.** Hand `BytesIO` the whole block and stop it at `cut`. That saves at most the
   41.6 ms that `read_blocks` adds over plain `pread`, 11% of the total (an estimate, not measured).
2. **Process whole blocks where a task allows it.** Counting words with `Counter.update(block.split())`
   creates words, not lines, and runs no bytecode per word.
3. **Read with 4 workers.** One reader uses 0.73 GB/s of the 18.8 GB/s DRAM limit, so 4 workers on
   4 cores stay CPU-bound. A practical target is 348.8 ÷ 4 ≈ 87 ms plus fork and merge costs, against
   the 15.4 ms four-process ideal of record 001 (both estimates).

## Résumé impact

Supports a new bullet: line reading is 3.3–3.7× faster (230–234 → 66–69 ns per line) and within 1–12%
of CPython's fastest line loop, because Python now runs once per 128 KiB block instead of once per line.
