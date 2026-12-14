# Perf record 028: runs of pairs

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` `cuts` and `dagrun/shuffle.py` `write_run`, which take `size`, at `8efbe2e` "Let runs hold pairs as well as bytes" |
| Commands | From the repository root, each twice: `taskset -c 3 python3 -u work/pairs_probe_8efbe2e.py` (`work/pairs-probe-8efbe2e.txt`) and `taskset -c 3 python3 -u work/pairs_practical_8efbe2e.py` (`work/pairs-practical-8efbe2e.txt`) |
| Ideal | Bytes: record 020's, which this commit does not change. Pairs: zlib's own time on the same blocks, measured, plus perf/000's C framing and page-cache rates (estimates) |
| Practical baseline | Bytes: `write_run` at `1cf9f59`, before the change. Pairs: the cheapest of three CPython ways to cut the same blocks, all writing byte-identical files |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 21:23:51: load 0.22, package 71 °C, MemAvailable 5,707 MiB; `top` showed only the terminal, at 10% of a CPU. 21:25:47: load 0.25, package 74 °C, MemAvailable 5,706 MiB |
| Workload | Bytes: the 2,176,388 log rows of record 020, sorted. Pairs: 1,000,000 sorted `(key, int)` pairs with 18–19-byte keys like the log's paths and values 1–1,999, 509 blocks, 33,335,879 bytes marshalled and 3,517,062 compressed. Each variant 7 times, interleaved |

## Bytes: unchanged

| Run | `write_run` at `8efbe2e` | At `1cf9f59` |
| --- | --- | --- |
| 1 | 675.7 ms [673.7–704.3] | 676.1 ms [672.9–702.6] |
| 2 | 667.1 ms [663.8–669.4] | 667.7 ms [663.6–696.7] |

**The difference is 0.4–0.6 ms, inside the spread.** `dis` shows why:
- **`cuts` used to load `len` with `LOAD_GLOBAL`, a lookup through the builtins.**
- **It now loads `size` with `LOAD_FAST_BORROW`, a local slot.**
- **The default is the same `len`,** so each call runs the same C function as before.

## Pairs: where the time goes

| Part | Run 1 | Run 2 |
| --- | --- | --- |
| **`write_run(path, pairs, lambda pair: len(pair[0]) + 10)`** | **185.2 ms [184.7–185.4]** | **186.0 ms [184.7–213.8]** |
| `cuts` alone | 58.0 ms (31%) | 59.0 ms (32%) |
| `marshal.dumps` of the 509 blocks | 34.1 ms (18%) | 35.7 ms (19%) |
| `zlib.compress` of them, level 1 | 93.8 ms (51%) | 94.9 ms (51%) |

**The parts were timed separately,** so they sum to 186–190 ms rather than exactly the total.

**A pair costs 185 ns, a row 307–311 ns.**
- **A pair marshals to 33.3 bytes, a row to 52.2.**
- **Repeated key prefixes and small values compress 9.5×:** 33,335,879 ÷ 3,517,062. Rows compress
  5.7× from their marshalled 113,578,715 bytes (record 020).

**The lambda's 10 is marshal's framing.**
- A pair marshals to 15 bytes plus its key: a tuple header, a bytes header and a 32-bit int.
- `cuts` counts `PREFIX`, 5 bytes, itself.
- An int outside 32 bits, or a float, marshals longer. The combiner's `size` must allow for that.

## Ideal on this host

**zlib is already C, so its measured time stays.** Only the framing and the copy can shrink.

| Part | Run 1 | Run 2 | Source |
| --- | --- | --- | --- |
| zlib level 1 on the 509 blocks | 93.8 ms | 94.9 ms | measured |
| Framing 1,000,000 pairs in C | 10.5 ms | 10.5 ms | 1,000,000 × perf/000's 10.5 ns a row of packing. A pair has two fields, so this may be low (an estimate) |
| Copying 3.5 MB into the page cache | 0.7 ms | 0.7 ms | 3,517,062 B ÷ perf/000's 5.2 GB/s (an estimate) |
| **Total** | **105.0 ms** | **106.1 ms** | (estimates) |

**Bytes: record 020's 502.2–506.1 ms (an estimate),** zlib's 475.4–479.3 ms plus C framing and the
copy.

## Practical in CPython

| Variant, all writing byte-identical files | Run 1 | Run 2 |
| --- | --- | --- |
| **Ours: `cuts(pairs, lambda)`** | **184.7 ms [182.9–210.7]** | **184.9 ms [183.9–208.8]** |
| **Practical: sizes first, all in C, then `cuts` over indices with `sizes.__getitem__`** | **183.4 ms [181.9–185.8]** | **184.3 ms [182.2–188.1]** |
| Prefix sums with `itertools.accumulate`, each block's end by `bisect` | 196.7 ms [195.6–200.0] | 200.9 ms [200.4–202.4] |

**Bisecting is slower.** Its cut alone takes 59.2–61.3 ms against 57.0–57.9.
- It builds a list of a million new ints.
- That costs more than calling the lambda.

**Precomputing sizes made `cuts` alone 12 ms faster:** 45.4–47.2 ms against 58.0–59.0, in the
first probe. Yet it saved only 0.6–1.3 ms of the whole write.
- **A likely reason, not measured:** the lambda touches each pair just before `marshal` reads the
  same block, while those 64 KiB are still in L2.
- **A pass over all million pairs first leaves them out of cache by the time `marshal` reaches
  them,** so `marshal` pays the misses instead.

**Ours stays.** The faster variant holds 8 bytes more for every pair, about 8 MB here, at the moment a
worker spills because it is short of memory.

## Gap

| | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| Bytes, run 1 | 675.7 ÷ 676.1 = **1.00×** | 675.7 ÷ 502.2–506.1 = **1.34–1.35×** (est.) |
| Bytes, run 2 | 667.1 ÷ 667.7 = **1.00×** | 667.1 ÷ 502.2–506.1 = **1.32–1.33×** (est.) |
| Pairs, run 1 | 184.7 ÷ 183.4 = **1.01×** | 185.2 ÷ 105.0 = **1.76×** (est.) |
| Pairs, run 2 | 184.9 ÷ 184.3 = **1.00×** | 186.0 ÷ 106.1 = **1.75×** (est.) |

**The pairs' gap to the ideal is the 92–96 ms CPython spends outside zlib:**
- `cuts` calls a Python function per pair;
- `marshal` builds each block in memory before zlib reads it.

A C writer would frame each pair straight into zlib's input.
