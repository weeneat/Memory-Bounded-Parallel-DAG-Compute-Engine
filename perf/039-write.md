# Perf record 039: writing a Dataset to CSV

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `Dataset.write` at `6169beb` "Write a Dataset to a CSV file", loaded from `work/code-6169beb` |
| Commands | From the repository root, each `CODE=work/code-6169beb taskset -c 3 python3 -u <script>`. The main probe is `work/write_probe_6169beb.py` (`work/write-probe-6169beb.txt`). The breakdown is `work/write_parts_6169beb.py` (`work/write-parts-6169beb.txt`). The order check is `work/write_order_6169beb.py` (`work/write-order-6169beb.txt`) |
| Protocol | `run_local` is made to return 99,375 prepared records, so only `write`'s own lines run. Each run writes a new file under `work/write-probe/` (ext4) and removes it after the timer stops. `gc.collect()` runs before each run. 7 runs of each case, interleaved |
| Ideal | Formatting at 10 ns a record in C (estimate), and writing at perf/000's 5.2 GB/s into new page-cache pages |
| Practical baseline | The cheapest CPython code found that writes the same bytes: an f-string per record, `''.join`, one `write` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 02:03:50: load 0.43, package 66 °C, MemAvailable 4,123 MiB, Dirty 468 kB, and `top` showed nothing busy. At 02:03:56: load 0.48, package 81 °C |
| Workload | Record 036's 99,375 `(path, ms)` records, sorted by `(-ms, path)`: 1,856,831 bytes of CSV. Every variant's file has the same SHA-256, `ff278383071ba5e4…`. Then DESIGN's reference job, 300 lines, collected and written |

## Results

| Case | Median [range] | A record | Rate |
| --- | --- | --- | --- |
| **`Dataset.write`'s lines (ours): `csv.writer`** | **45.02 ms [44.24–47.73]** | **453 ns** | **41.2 MB/s** |
| **Practical: `''.join` of f-strings, one write** | **25.52 ms [25.16–27.95]** | **257 ns** | **72.8 MB/s** |
| `writelines` of f-strings | 28.91 ms [28.08–30.96] | 291 ns | 64.2 MB/s |
| `''.join` of `%` formats, one write | 27.83 ms [27.17–29.64] | 280 ns | 66.7 MB/s |

**DESIGN's reference job:** `collect` took 337.96 ms [313.54–345.06], and `write` took 347.56 ms
[334.24–361.20] for its 300 lines. The two ranges overlap; writing 300 lines costs about 0.14 ms at 453 ns
a record.

## Where the practical's time goes

**The cheapest variant, taken apart** (`work/write-parts-6169beb.txt`, medians of 7):

| Part | ext4 `work/` | tmpfs `/dev/shm` |
| --- | --- | --- |
| Formatting 99,375 f-strings | 22.060 ms | 21.695 ms |
| `''.join` | 1.678 ms | 1.711 ms |
| `str.encode` | 0.204 ms | 0.202 ms |
| `open`, creating and truncating | 0.048 ms | 0.035 ms |
| One `write` of 1,856,831 bytes | 0.261 ms | 0.370 ms |
| `close` | 0.004 ms | 0.003 ms |

**The kernel's part is under 0.4 ms.** The write lands in the page cache, at 5–7 GB/s. The file system
hardly matters, since ext4 writes the dirty pages back later, outside the timer.

**Formatting is about 86% of the time,** and about half of that is memory access.

| Order of formatting | Median [range] | A record |
| --- | --- | --- |
| Sorted, as written | 22.02 ms [21.89–24.86] | 221.5 ns |
| File order, as read | 12.54 ms [12.52–12.81] | 126.2 ns |
| Sorted, with fresh copies of the `str`s made in that order | 11.64 ms [11.64–13.40] | 117.2 ns |

**Why sorted order costs nearly twice as much** (`work/write-order-6169beb.txt`):
- Each path `str` was allocated as its row was read, so in file order the next record's `str` sits
  nearby in memory.
- Sorting by `(-ms, path)` visits them out of that order, across the heap the 16 MiB file was read into.
- The ~100 ns a record that copying the strings in sorted order removes is most likely one cache miss
  per record.

## Where `csv.writer` adds to it

**`csv.writer` costs 19.5 ms more than the practical, about 196 ns a record.** For each record, the C
`_csv` module does three things:
1. **It turns each field into a `str`.**
2. **It scans each field for the delimiter, the quote character and line breaks,** to decide whether
   to quote it.
3. **It calls the file's `write` method once for the record's line.**

**That per-line call into `TextIOWrapper.write` is the likely bulk of the difference.**
- `writelines` of the same f-strings also writes line by line, and costs 3.4 ms more than one `write`.
- The rest is `csv.writer`'s scanning and its own buffering. This split is an estimate, not measured.

**The quoting is what `write` is for.** A field holding a comma would corrupt the practical's output
(PROGRESS entry 150), so the practical is a bound, not a drop-in.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Formatting 99,375 records in C from contiguous memory | 0.99 ms | 10 ns a record (estimate) |
| Writing 1,856,831 bytes into new page-cache pages | 0.36 ms | perf/000's 5.2 GB/s into new `/dev/shm` pages; the measured `write` call took 0.26–0.37 ms |
| **Total** | **1.35 ms** | |

## Gap

| | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Writing 99,375 records, 1.86 MB | 45.02 ms | 1.35 ms | 33.3× | 25.52 ms | 1.76× |

**For the parallel writer,** two findings stand:
1. **Write large blocks, not a call per line.**
2. **Avoid visiting records in an order unrelated to where they sit in memory.** A reduce task that
   formats records as its merge yields them pays the same cache misses unless the records are compact.
