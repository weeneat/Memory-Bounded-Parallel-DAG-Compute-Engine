# Perf record 008: the parallel word count

| | |
| --- | --- |
| Measured code | `dagrun/wordcount.py` at `c7cb421` "Count words in parallel"; benchmark at `27a97df` |
| Command | `taskset -c 1-5 python3 -m bench.wordcount`, run twice (`work/bench-wordcount-c7cb421.txt`). Run 2 printed `8eec3cf`, a later commit that changed only documents |
| Same-session ideal | `work/wordcount` from `bench/wordcount.c`, alone and as 2 or 4 copies at once (`work/wc_contention_c7cb421.py`, `work/wc-contention-c7cb421.txt`) |
| Practical baselines | one process counting the whole file, and `free_running(n)`: n forks that count their range and exit, both in the benchmark |
| Diagnostics | the contention experiment above; the clock, temperature and throttle counts under 60 s of load on 1, 2 and 4 cores (`work/sustained_clock.py`, `work/sustained-clock-60s.txt`, `work/sustained-clock-1-2-cores.txt`); the size of one worker's `Counter` (`work/wc-counter-size-c7cb421.txt`); a per-word split of `Counter.update` (`work/wc_perword_c7cb421.py`, `work/wc-perword-c7cb421.txt`); a one-core breakdown into reading, splitting, counting, merging and pickling (`work/wc_breakdown_c7cb421.py`, `work/wc-breakdown-c7cb421.txt`); specialized bytecode (`work/dis_wordcount_c7cb421.py`, `work/dis-wordcount-c7cb421.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); Intel i7-10750H, 6 cores, 256 KiB L2 per core and one shared 12 MiB L3; CPython 3.14.4; every process on CPUs 1–5, five physical cores |
| State at start | Quiet: load average 0.02 before run 1 and 2.46 before run 2, from run 1 itself. MemAvailable 3,963 and 3,928 MiB; swap in use 17,558 MiB |
| Workload | `work/text-256MiB-seed7.txt` from `make_text`: 268,499,563 bytes, 41,436,000 words drawn with Zipf weights from a 50,000-word vocabulary. 7 timed calls each, after one untimed count that also fills the page cache |

## What changed

`count_range` reads one newline-aligned range in 128 KiB blocks and runs `Counter.update(block.split())`
on each. `word_count` maps the ranges over a `Pool` and merges the returned `Counter`s.

## Results

| Run | Workers | One process or forks that only count | `word_count` |
| --- | --- | --- | --- |
| 1 | 1 | 4,495 ms [4,417–4,932] in-process, 108.5 ns a word; fork 4,808 ms | 4,857 ms [4,808–4,898], 117.2 ns |
| 2 | 1 | 4,805 ms [4,770–4,898] in-process, 116.0 ns; fork 4,943 ms | 4,958 ms [4,929–5,073], 119.7 ns |
| 1 | 2 | 3,007 ms [2,980–3,036], 72.6 ns | 2,985 ms [2,950–3,033], 72.0 ns |
| 2 | 2 | 3,065 ms [3,024–3,137], 74.0 ns | 3,065 ms [3,048–3,150], 74.0 ns |
| 1 | 4 | 2,406 ms [2,349–2,461], 58.1 ns | 2,427 ms [2,326–2,524], 58.6 ns |
| 2 | 4 | 2,477 ms [2,453–2,495], 59.8 ns | 2,447 ms [2,419–2,547], 59.0 ns |

Each time is a median over 7 calls, with the range in brackets. ns per word is the median divided by
41,436,000.

Ours matches the forks that only count within ±1% at 2 and 4 workers (2,985 ÷ 3,007 = 0.99, 3,065 ÷
3,065 = 1.00, 2,427 ÷ 2,406 = 1.01, 2,447 ÷ 2,477 = 0.99). With one worker it is 0–1% slower than a fork
that counts (4,857 ÷ 4,808 and 4,958 ÷ 4,943) and 3–8% slower than counting in-process. Four workers run
**1.85–1.96×** faster than one process (4,495 ÷ 2,427 and 4,805 ÷ 2,447), far from 4×.

## Ideal on this host

`bench/wordcount.c` does the same work in C. It splits on the six bytes that `bytes.split()` treats as
whitespace, and counts in an open-addressing table keyed by pointers into the mapped file. It found
the same 41,436,000 words and 43,327 distinct words as Python. It becomes a new row in
[000-host-ceilings.md](000-host-ceilings.md).

- **One core:** **717.6 ms** [704.8–720.5] on CPU 3, 17.3 ns a word.
- **Two cores (estimate):** two copies at once each took 224.4 ms [220.9–227.7] for 64 MiB, at
  3.70 GHz. Each worker's half is 128 MiB, so 2 × 224.4 = **448.8 ms**.
- **Four cores:** four copies at once each took **297.0 ms** [283.9–300.8] for 64 MiB, a quarter of the
  words, at 2.90 GHz.
- **For scale:** reading the bytes alone from the page cache takes 268.5 MB ÷ 9.71 GB/s = 27.7 ms. Even
  in C, counting is 26× the cost of reading.

## Practical in CPython

- **One worker:** `count_range` over the whole file in one process: 4,495 and 4,805 ms.
- **Two and four workers:** `free_running(n)`, n forks that count their ranges and exit without
  sending or merging anything: 3,007 and 3,065 ms, then 2,406 and 2,477 ms.

No cheaper Python is known. The bytecode below runs about 10 instructions per 128 KiB block, and every
per-word step already runs in C.

## Gap

| Workers | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| 1 | 4,857 ÷ 4,495 = **1.08×**; 4,958 ÷ 4,805 = **1.03×** | 4,857 ÷ 717.6 = **6.8×**; 4,958 ÷ 717.6 = **6.9×** |
| 2 | 2,985 ÷ 3,007 = **0.99×**; 3,065 ÷ 3,065 = **1.00×** | 2,985 ÷ 448.8 = **6.7×**; 3,065 ÷ 448.8 = **6.8×** (estimate) |
| 4 | 2,427 ÷ 2,406 = **1.01×**; 2,447 ÷ 2,477 = **0.99×** | 2,427 ÷ 297.0 = **8.2×**; 2,447 ÷ 297.0 = **8.2×** |

The pool, the messages and the merge cost almost nothing. Nearly the whole gap is CPython's cost per
word against C's.

## Where a word's 115 ns go, on one core

`work/wc_breakdown_c7cb421.py` on CPU 3, medians of 7:

| Step | Time for 256 MiB | Per word |
| --- | --- | --- |
| `read_blocks` alone | 32.8 ms [31.3–34.4] | 0.79 ns |
| plus `block.split()` | 979.9 ms [977.5–986.9] | 22.86 ns more |
| plus `Counter.update`, that is `count_range` | 4,769.9 ms [4,568.1–4,800.2] | 91.47 ns more |

`work/wc_perword_c7cb421.py` repeats one 20,208-word block, which keeps its dict entries in cache:

- **`split()`:** 22.5 ns a word. It allocates a `bytes` object per word, copies the word into it and
  frees it again when the list dies.
- **`list(map(hash, ...))`:** 36.7 ns beyond `split()`, against 9.8 ns for `list(map(len, ...))`.
  So hashing a new `bytes` object and boxing the hash as an int costs about 27 ns.
- **`warm.update(block.split())`:** 73.7 ns beyond `split()`. The `Counter` already held 43,253 words.
  For each word, `_collections._count_elements` hashes it with SipHash, looks it up, adds 1 through
  `PyNumber_Add` and stores the result.
- **Counts as cached small ints:** when every count stays below 257, the update costs 69.6 ns. New int
  objects for large counts add only about 4 ns.
- **The remaining ~18 ns** of the 91.5 come from cache misses. Over the whole file, the words touch all
  43,327 entries, and one worker's `Counter` holds **3.11 MB**: a 1.31 MB dict table, 1.69 MB of key
  objects and 0.11 MB of int objects for the 3,757 counts above 256. That does not fit in a 256 KiB L2.
  The 64 MiB runs below agree: 110 ns a word with the 50,000-word vocabulary against 92 ns with 1,000
  words.

Merging the four 43,327-word `Counter`s takes 26.6 ms [25.8–29.5]. Pickling and unpickling all four,
480 KB each, takes 35.6 ms. Together that is about 2.5% of a four-worker run (an estimate, since the
pickling runs in the workers, in parallel).

## Why four workers give only 1.85–1.96×

Two shared limits, each measured directly.

**1. The clock falls under sustained load.** `work/sustained_clock.py` spins pure Python for 60 s after
30 s of rest and samples `scaling_cur_freq`, the package temperature and the kernel's thermal throttle
counters every 5 s:

| Busy cores | First 15–35 s | After that | Package | Thermal throttle events |
| --- | --- | --- | --- | --- |
| 1 | 4.60 GHz | 4.30 GHz after about 35 s | 93 °C, then 85–87 °C | 1,501 |
| 2 | 4.40 GHz | 3.70–3.80 GHz after about 15 s | 94 °C, then 83–84 °C | 781 package, 817 core |
| 4 | 3.90–4.18 GHz | 3.00–3.10 GHz after 15–20 s | 89 °C, then 75–76 °C | 0 |

On four cores the clock falls while the package *cools* and no thermal event is counted, so a power
limit is the cause, not heat. The firmware's long-term limit averages over a 28 s window. The limits it
reports, 200 W long-term and 135 W short-term, are far above what this 45 W processor sustains, so
another limit binds first. The energy counter that would show the watts needs root. The benchmark's
four-worker runs started minutes into its load, long past that window. The contention experiment's
four-process runs, as deep into its own load, sampled 2.80–2.90 GHz.

**2. Four `Counter`s overflow the shared L3.** `work/wc_contention_c7cb421.py` runs n processes at once,
each counting the same 64 MiB, on CPUs 3, 5, 1 and 4. If nothing were shared, each process's time
would stay flat. Per-process medians, with the clock sampled during each run, and cycles = time × clock:

| Workload | n = 1 | n = 2 | n = 4 | Cycles, n = 4 ÷ n = 1 |
| --- | --- | --- | --- | --- |
| Pure spin, 60 M steps | 1,685 ms at 4.58 GHz | 1,709 ms at 4.30 | 2,522 ms at 2.90 | 0.95 |
| Python, 50,000-word vocabulary | 1,140 ms at 4.59 | 1,495 ms at 3.60 | 2,493 ms at 2.90 | **1.38** |
| Python, 1,000-word vocabulary | 958 ms at 4.48 | 1,175 ms at 3.60 | 1,537 ms at 2.80 | 1.00 |
| C, 50,000-word vocabulary | 183 ms at 4.60 | 224 ms at 3.70 | 297 ms at 2.90 | 1.02 |
| C, 1,000-word vocabulary | 149 ms at 4.59 | 181 ms at 3.70 | 229 ms at 2.90 | 0.97 |

- **Only Python with the big vocabulary needs more cycles as processes are added:** +3% at two and +38%
  at four. Each process holds about 3.1 MB of `Counter` plus a block of fresh word objects. Two fit in
  the 12 MiB L3 that all cores share; four do not.
- **C barely notices.** Per word, it touches one 16-byte slot and the word's bytes in the file.
  Python also creates and frees a word object, reads a dict entry and a key object, and replaces an
  int: more cache lines per word, so more lines to lose to the other processes (an interpretation).
- **The sampling is coarse.** It reads the clock every 100 ms, so the spin's −5% shows the error of
  these figures.

**Together:** the clock falls about 1.5× from one busy core to four (4.3–4.6 GHz against 2.9–3.0 GHz),
and L3 contention adds 1.38×. So four workers should give 4 ÷ (1.5 × 1.38) ≈ **1.9×** (an estimate).
The benchmark measured 1.85–1.96×. The C ideal itself gains only 717.6 ÷ 297.0 = 2.4× from four
cores, so this laptop caps a long CPU-bound job at about 2.4–2.8× on four cores, whatever the code.

## Bytecode

`dis.dis(count_range, adaptive=True)` after three uses, CPython 3.14.4
(`work/dis-wordcount-c7cb421.txt`):

```
 13   LOAD_GLOBAL_MODULE (read_blocks + NULL); LOAD_FAST_BORROW_LOAD_FAST_BORROW (path, start)
      LOAD_FAST_BORROW (end); CALL_PY_EXACT_ARGS 3; GET_ITER
  L1: FOR_ITER_GEN (to L2); STORE_FAST (block)
 14   LOAD_FAST_BORROW (counts); LOAD_ATTR_METHOD_WITH_VALUES (update + NULL|self)
      LOAD_FAST_BORROW (block); LOAD_ATTR_METHOD_NO_DICT (split + NULL|self)
      CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS 0; CALL_PY_GENERAL 1; POP_TOP; JUMP_BACKWARD_NO_JIT (to L1)
```

- **Line 13:** `FOR_ITER_GEN` resumes the `read_blocks` generator directly, without a C-level call.
- **Line 14:** each block runs 10 instructions.
  - `LOAD_ATTR_METHOD_WITH_VALUES` finds `update` on the `Counter`'s class through its cached version
    tag.
  - `CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS` calls `bytes.split` in C.
  - `CALL_PY_GENERAL` enters `Counter.update`, a Python function. It runs a few dozen instructions per
    block before calling `_count_elements`.
- **Per word:** no bytecode runs at all. That is why the word count is far from C even though the
  interpreter loop is not the bottleneck: the cost is CPython's objects.
- **`word_count`:** `Pool(...)` specializes to `CALL_ALLOC_AND_ENTER_INIT`, which allocates the
  instance and enters `__init__` directly. The merge is `FOR_ITER_LIST` over the four results and
  `CALL_PY_GENERAL` into `Counter.update` again, whose Python loop runs once per distinct word.

## Next steps

1. **Milestone 2, zero-copy and caps**, is next in DESIGN.md.
2. **Not now: fewer objects per word.** The cost is creating, hashing and counting one `bytes` object
   per word. Pure Python cannot avoid it; only C, outside this project's stdlib-only rule, could.
3. **Benchmarks of parallel work must state how long they ran.** Jobs under about 15 s run at about
   4 GHz on four cores; longer jobs run at 3.0 GHz. Every later scaling result names the clock it ran
   at.

## Résumé impact

The engine now runs a real parallel job, but its speedup is bounded by the laptop, not the code. Four
workers count 41.4 million words 1.85–1.96× faster than one process, within ±1% of free-running
processes. The diagnosis is measured, not guessed: a sustained four-core clock of 3.0 GHz against
4.6 GHz, and four 3.1 MB `Counter`s that overflow the 12 MiB L3 (+38% cycles per word). The C version
is 6.8–8.2× faster per word.
