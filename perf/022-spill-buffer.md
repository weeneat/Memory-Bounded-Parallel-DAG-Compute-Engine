# Perf record 022: the spill buffer

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` at `d0982fb` "Hold records and spill them sorted" |
| Commands | From the repository root: `taskset -c 3 python3 work/spill_probe_d0982fb.py`, twice (`work/spill-probe-d0982fb.txt`). Then `gcc -O2 -o work/sort_rows work/sort_rows.c` and `taskset -c 3 work/sort_rows work/access-256MiB-seed7.csv 104857557 519525 519521 519513 519510 98319`, seven times (`work/sort-rows-c-d0982fb.txt`) |
| Ideal | glibc's `qsort` on the same groups of rows, plus zlib's own time on the same blocks (both measured), plus perf/000's C framing and page-cache rates (estimates) |
| Practical baseline | The same spills written by hand: the same sort, `bisect` cuts and `write_run` calls at the points the buffer chose, without its accounting |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, zlib 1.3.1, glibc 2.43, gcc 15.2.0 `-O2`; CPU 3; runs under `work/` on ext4, in the page cache |
| State | 17:26:26: load 0.17, package 62 °C, MemAvailable 5,999 MiB. `top` showed `gnome-shell` and this session at 10% each |
| Workload | The 2,176,388 log rows of the first 100 MiB, 104,857,557 bytes, without their newlines. They come as a map task will give them: one list per 128 KiB block from `read_blocks`, 801 lists. The budget is 64 MiB, so the limit is 53,687,091 bytes. Three bounds, from every 997th row, cut each spill into four range partitions. Five interleaved repetitions per run; every run's bytes are checked against the first's |

## What it does

- **For each of the 801 lists, `SpillBuffer.extend` charges `len(row) + 56` for each row.**
- **The buffer spills four times at the limit, and `finish` spills a fifth time:**
  - each full spill holds 519,510–519,525 rows;
  - the last holds 98,319.
- **Each spill:**
  - sorts the list;
  - cuts it at the three bounds with `bisect`;
  - writes four runs.

That makes 20 runs and 22,492,121 bytes spilled.

## Results

**One process, CPU 3.** Medians, with the range of five in brackets:

| | Run 1 | Run 2 |
| --- | --- | --- |
| **`SpillBuffer`** | **1,585.1 ms** [1,575.7–1,589.4] | **1,586.8 ms** [1,582.8–1,641.3] |
| by hand, the practical | 1,572.7 ms [1,567.9–1,608.0] | 1,576.6 ms [1,572.1–1,589.1] |
| of which sorting | 757.7 ms [753.7–762.7] | 762.7 ms [756.6–768.0] |
| of which cutting and writing the runs | 755.8 ms [754.9–792.5] | 758.1 ms [754.9–770.5] |
| zlib alone on the runs' 1,742 marshalled blocks | 536.0 ms [534.2–537.8] | 534.9 ms [532.1–536.2] |

**C, `qsort` of the same five groups, sorting only, seven runs:** 578.3 ms [574.3–581.2]. The groups
took 143.2, 144.3, 135.9, 137.2 and 19.4 ms in one of the runs.

## Ideal on this host

perf/000 has no sorting ceiling, so a measured C sort stands in for one.
- It sorts 16-byte (pointer, length) entries with glibc's `qsort`.
- It compares like `LC_ALL=C sort`: `memcmp` over the shorter length, then the shorter line first.
- Faster C sorts exist, such as radix sorts or sorts that cache key prefixes. This ideal is therefore
  an upper bound on C's time.

| Part | Time | Source |
| --- | --- | --- |
| Sorting the five groups | 578.3 ms | measured, C `qsort` |
| zlib level 1 on the runs' blocks | 534.9–536.0 ms | measured |
| Framing the rows into blocks in C | 22.9 ms | 2,176,388 rows × perf/000's 10.5 ns a row (an estimate) |
| Copying 22.5 MB into the page cache | 4.3 ms | 22,492,121 B ÷ perf/000's 5.2 GB/s (an estimate) |
| **Sum** | **1,140.4–1,141.5 ms** (an estimate) | |

## Practical in CPython

**The cheapest CPython found for the same runs is the same work written out by hand.**
- It holds the lists with `+=`.
- At the buffer's own spill points, it sorts, cuts with `bisect` and calls `write_run`.
- Its runs are byte for byte the buffer's.

It drops only the buffer's accounting: one `sum(map(len, chunk))` and one comparison per list.

## Gap

| | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| run 1 | 1,585.1 ÷ 1,572.7 = **1.008×** | 1,585.1 ÷ 1,141.5 = **1.39×** (est.) |
| run 2 | 1,586.8 ÷ 1,576.6 = **1.006×** | 1,586.8 ÷ 1,140.4 = **1.39×** (est.) |

**The accounting costs 10–12 ms of 1.6 s, inside the spread of both.**

## Where the time goes

Measured in the hand-written version, which the buffer matches within 1%:

| Part | Run 1 | Run 2 | Share |
| --- | --- | --- | --- |
| `list.sort` | 757.7 ms | 762.7 ms | 48% |
| zlib, inside the writing | 536.0 ms | 534.9 ms | 34% |
| The rest of writing: slices, `cuts`, `marshal.dumps`, file writes | 219.8 ms | 223.2 ms | 14% |
| The rest, by subtraction | 59.2 ms | 55.8 ms | 4% |

**What the rest of writing and the remainder probably are.** The writing rows are by subtraction.
- **The rest of writing** walks the sorted rows, scattered as record 020 found.
- **The remainder is mostly holding and releasing the lists,** an interpretation, not measured on its
  own. Releasing a sorted list of 519,000 rows touches each row's reference count in sorted order.

**CPython's sort is 1.31–1.32× C's `qsort`** (757.7 ÷ 578.3 and 762.7 ÷ 578.3).
- `list.sort` sees that every key is `bytes` and calls `bytes`' comparison directly. Each call is a
  `memcmp`, as in C.
- Both sorts wait on the same cache misses: every comparison reads two rows scattered over tens of
  megabytes.

**The rows compress less than record 020's: 22.5 MB, against 20.1 MB.**
- Each run is sorted within under a quarter of the rows, so neighbouring rows share less.
- There are 20 runs instead of one.

## What it means for milestone 3

The following are estimates for the same rows and settings.

**A worker spills 100 MiB of rows in about 1.6 s of CPU.** For a 2 GiB input over four workers, each
spills 512 MiB in about 8 s.

**Sorting and zlib are 82% of that.** Neither can get much cheaper in CPython:
- the sort is already within 1.32× of C;
- zlib is C.

## Next steps

1. **Merge a partition's runs with `heapq.merge`,** and write the part file.
2. **The sort job:**
   - sample bounds;
   - map tasks that feed `SpillBuffer`;
   - reduce tasks that merge;
   - capped workers, checked against `LC_ALL=C gnusort`.

## Résumé impact

None yet. The buffer is a part of the external sort, whose end-to-end result will carry a bullet.
