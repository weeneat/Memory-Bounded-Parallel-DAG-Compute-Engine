# Perf record 020: compressed runs

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` at `7fc65ac` "Write and read sorted runs" |
| Commands | Each twice, from the repository root: `taskset -c 3 python3 work/runs_probe_7fc65ac.py` (`work/runs-probe-7fc65ac.txt`), `taskset -c 3 python3 work/zlib_parts_7fc65ac.py` (`work/zlib-parts-7fc65ac.txt`) and `taskset -c 3 python3 work/layout_probe_7fc65ac.py` (`work/layout-probe-7fc65ac.txt`) |
| Ideal | zlib's own C speed on the same blocks, measured here, plus perf/000's C framing and parsing and its page-cache rates (estimates) |
| Practical baseline | The cheapest CPython found for the same encoding: `write_run` and `read_run` themselves. One `marshal` and one `zlib` call over the whole list is slower |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4 with zlib 1.3.1; CPU 3; runs written to `work/` on the ext4 root, where they stay in the page cache |
| State | 17:03:02: load 0.18, package 66 °C, MemAvailable 6,030 MiB, nothing busy in `top`. The parts followed at once. The layout probe ran at 17:08:24, load 0.03. Two old zombies (not ours) used no CPU |
| Workload | The 2,176,388 log rows of records 009–019, 102,681,169 bytes, sorted, as a spilling worker holds them. Each run is written to a new file, read back with its rows dropped as they come, then deleted. Each run of a script has seven interleaved repetitions |

## What it does

- **`write_run(path, records)` cuts the sorted list with `cuts`.** For each block it:
  - marshals the block;
  - compresses it with zlib at level 1;
  - writes its 4-byte length, then the compressed bytes.
- **`read_run(path)` yields the records back,** one decompressed block at a time.

## Results

**Run files, one process, CPU 3.** Medians, with the range of seven in brackets:

| Encoding | Size | Write, run 1 | Write, run 2 | Read, run 1 | Read, run 2 |
| --- | --- | --- | --- | --- | --- |
| **`write_run`, zlib 1** | 20,079,194 (5.1×) | **669.9** [658.7–675.1] | **665.4** [664.1–699.1] | **261.9** [261.7–265.1] | **263.7** [260.4–269.7] |
| zlib 6 | 16,155,739 (6.4×) | 1,867.1 [1,842.1–1,903.4] | 1,771.5 [1,765.5–1,830.9] | 222.1 [221.9–225.0] | 223.5 [221.3–236.1] |
| zlib 0, stored | 113,598,624 | 252.7 [247.5–290.6] | 251.7 [248.9–259.9] | 98.3 [97.5–101.0] | 98.1 [96.9–99.5] |
| no compression | 113,578,715 | 206.6 [203.6–210.7] | 205.2 [203.3–222.0] | 60.1 [59.7–61.7] | 61.2 [59.3–63.3] |
| zstd 1, Python 3.14+ only | 17,686,112 (5.8×) | 388.2 [383.0–402.1] | 387.3 [383.4–403.2] | 135.6 [134.3–145.7] | 136.5 [135.1–143.0] |
| one call, zlib 1 | 19,871,905 (5.2×) | 779.1 [777.5–798.0] | 765.1 [763.8–795.1] | 352.6 [349.0–354.6] | 358.7 [349.3–396.3] |

- Times are in ms. Sizes are in bytes, with each ratio taken against the rows' 102,681,169 bytes.
- `write_run` writes 153–154 MB of rows a second and `read_run` reads 389–392 MB a second.

**The parts: zlib alone, and the rest without it:**

| Part | Run 1 | Run 2 |
| --- | --- | --- |
| `zlib.compress` of the 1,734 marshalled blocks, level 1 | 475.4 ms [473.6–477.3] | 479.3 ms [477.0–480.8] |
| `zlib.decompress` of them | 193.6 ms [192.9–194.3] | 193.3 ms [192.9–194.8] |
| `cuts` and `marshal.dumps` | 182.8 ms [180.4–185.1] | 179.5 ms [178.5–182.5] |
| `marshal.loads`, rows dropped | 50.9 ms [50.8–51.1] | 51.1 ms [50.7–52.3] |

zlib compresses 237–239 MB of marshalled blocks a second (113,571,779 bytes) and decompresses 587 MB a
second.

**Row layout.** The same rows three ways:

| Rows | Bare loop, run 1 | Bare loop, run 2 | `cuts` and `marshal.dumps`, run 1 | Run 2 |
| --- | --- | --- | --- | --- |
| file order | 23.2 ms [22.9–24.6] | 23.1 ms [23.0–26.9] | 79.7 ms [77.8–81.1] | 80.4 ms [78.3–82.5] |
| sorted | 69.7 ms [66.8–70.5] | 68.9 ms [66.7–72.2] | 178.6 ms [175.6–181.9] | 177.2 ms [175.0–182.4] |
| sorted, then copied into new objects in order | 23.1 ms [22.5–23.6] | 22.7 ms [22.6–23.1] | 81.2 ms [77.6–82.8] | 80.6 ms [78.2–80.8] |

## Ideal on this host

**zlib is already C.** Its time on these blocks, measured above, is what a C writer using the same codec
would spend too. Only the work around it can shrink.

**Writing: 502.2–506.1 ms (an estimate).**

| Part | Time | Source |
| --- | --- | --- |
| zlib level 1 | 475.4–479.3 ms | measured |
| Framing the rows in C | 22.9 ms | 2,176,388 rows × perf/000's 10.5 ns a row of packing |
| Copying 20.1 MB into the page cache | 3.9 ms | 20,079,194 B ÷ perf/000's 5.2 GB/s into new `/dev/shm` pages, taken for ext4's page cache too (an estimate) |

**Reading: 203.0–203.3 ms (an estimate).**

| Part | Time | Source |
| --- | --- | --- |
| zlib decompression | 193.3–193.6 ms | measured |
| Parsing in C | 7.6 ms | 2,176,388 rows × perf/000's 3.5 ns a row |
| Reading 20.1 MB from the page cache | 2.1 ms | at perf/000's 9.71 GB/s |

## Practical in CPython

**`write_run` and `read_run` are the cheapest CPython found for this encoding.** Doing the same work with
one `marshal` call and one `zlib` call over the whole list is slower:
- writing, 1.15–1.16× (779.1 ÷ 669.9 and 765.1 ÷ 665.4);
- reading, 1.35–1.36× (352.6 ÷ 261.9 and 358.7 ÷ 263.7).

A likely reason, not measured: the whole-list buffers are 114 MB, past every cache.
- Each page of them is new, so the kernel must fault it in.
- zlib then reads them back from DRAM.

Block by block, the 64 KiB buffers stay in L2.

## Gap

| | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| write, run 1 | **1.00×** | 669.9 ÷ 502.2 = **1.33×** (est.) |
| write, run 2 | **1.00×** | 665.4 ÷ 506.1 = **1.31×** (est.) |
| read, run 1 | **1.00×** | 261.9 ÷ 203.3 = **1.29×** (est.) |
| read, run 2 | **1.00×** | 263.7 ÷ 203.0 = **1.30×** (est.) |

Each run of the probe is paired with the same run of the parts.

## Where the time goes

**Writing, 665.4–669.9 ms:**

| Part | Time | Share |
| --- | --- | --- |
| zlib | 475.4–479.3 ms | 71–72% |
| `cuts` and `marshal.dumps` | 179.5–182.8 ms | 27% |
| The file's writes and the rest, by subtraction | 7–12 ms | the remainder |

**Reading, 261.9–263.7 ms:**

| Part | Time | Share |
| --- | --- | --- |
| zlib | 193.3–193.6 ms | 73–74% |
| `marshal.loads` | 50.9–51.1 ms | 19% |
| The file's reads and each row's trip through the generator's `yield from`, by subtraction | 17–19 ms | the remainder |

**Sorting the rows makes them 2.2× costlier to frame.**
- In file order, framing takes 79.7–80.4 ms; this matches record 018's 80.5–80.9 ms. Sorted, it takes
  177.2–178.6 ms.
- **The values are not the cause. Where the objects lie is.**
  - `list.sort` reorders the list's pointers and leaves each row's object where `split` made it.
  - Walking the sorted list jumps across the 174 MB that the objects span.
  - The same rows, copied into new objects in sorted order, frame in 80.6–81.2 ms again.
- **The bare loop shows it alone.** It only writes each object's reference count, and it slows from
  10.6–10.7 to 31.7–32.0 ns a row. Its file-order speed matches perf/000's 10.5 ns.
- **Copying the rows in order first would not help a run.** The copy walks the sorted list once too,
  and `write_run` walks it only once.
- **The merge does not pay this cost.** `marshal.loads` builds each block's rows anew, one after
  another.

## The encoding decision

| Encoding | Size, against zlib 1 | Write, against zlib 1 | Read, against zlib 1 | Verdict |
| --- | --- | --- | --- | --- |
| zlib 1 | 1 | 1 | 1 | **kept** |
| zlib 6 | 1.24× smaller | 2.7–2.8× slower | 1.18× faster | rejected |
| No compression | 5.7× larger | 3.2× faster | 4.3–4.4× faster | rejected |
| zstd 1 | 12% smaller | 1.7× faster | 1.9× faster | rejected: Python 3.14+ only |

- **zlib 6 does not pay.** It saves 3.9 MB per 100 MiB of rows, and costs 1.1–1.2 s more CPU to write.
- **No compression would be faster on this host.**
  - perf/000 measured the drive reading 2.17 GB/s. At that rate, 113.6 MB would take about 52 ms.
    That is an estimate: writes were not measured, and the page cache absorbs them first anyway.
  - The brief asks for compressed runs. Compression also keeps 5.1× fewer bytes in the page cache and
    on disk, which matters once runs outgrow free memory.
- **zstd 1 would be the better codec,** but `compression.zstd` exists only from Python 3.14, and
  AGENTS.md requires 3.10+.

## What it means for milestone 3

These are estimates, for an unchanged codec and row mix.
- **Writing every row of a 2 GiB input as runs would take about 13.9 s of CPU:** 2,147,483,648 B ÷
  154 MB/s. Over four workers, that is 3.5 s each.
- **Reading them back once for the merge would take about 5.5 s,** at 390 MB/s: 1.4 s per worker,
  before `heapq.merge`'s own cost.

## Next steps

1. **The spill buffer:** buffer records up to 80% of a budget, sort them, write a run. Its perf record
   will include the sort, whose comparisons also pay for the layout.
2. **The k-way merge of runs with `heapq.merge`,** measured against a merge of in-memory lists.

## Résumé impact

None yet. The runs are a part of the external sort, whose end-to-end result will carry a bullet.
