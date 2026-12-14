# Perf record 023: the merge

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` at `17ce72a` "Merge runs and write lines" |
| Commands | From the repository root, each twice: `taskset -c 3 python3 work/merge_probe_17ce72a.py` (`work/merge-probe-17ce72a.txt`) and `taskset -c 3 python3 work/merge_parts_17ce72a.py` (`work/merge-parts-17ce72a.txt`). For C: `python3 work/merge_text_17ce72a.py` writes the runs as text, `gcc -O2 -o work/merge_rows work/merge_rows.c`, then `taskset -c 3 work/merge_rows OUT RUN...` for each partition, five times (`work/merge-rows-c-17ce72a.txt`) |
| Ideal | zlib's own decompression time on the same blocks and a C merge of the same runs, both measured, plus perf/000's C parsing (an estimate) |
| Practical baseline | A block-wise merge in CPython, which writes the same bytes in each round: every held record up to the smallest last record of the blocks held, cut with `bisect_right` and merged by `list.sort` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, zlib 1.3.1, GNU sort 9.7, gcc 15.2.0 `-O2`; CPU 3; files under `work/` on ext4, in the page cache |
| State | 17:33:44: load 0.09, package 68 °C, MemAvailable 5,033 MiB. Calibre, started by the user meanwhile, held about 1 GB; `top` showed no busy process. Swap held 1,741 MiB from before |
| Workload | The 20 runs that record 022's spills write from the 2,176,388 log rows, 22,492,121 bytes: four range partitions of five runs each. Four reduce tasks run one after another in one process. Each merges one partition's five runs and writes its part file, and the four parts make the 104,857,557 sorted bytes. Five interleaved repetitions per run. On the first, every method's parts, concatenated, are checked to equal the rows sorted in memory |

## What it does

For each partition, `write_lines(out, merge_runs(paths))` runs these steps.
1. **`merge_runs` opens one `read_run` stream per run.** `heapq.merge` takes the first record of each.
2. **For each record out, `heapq.merge`:**
   - yields the smallest;
   - pulls the next record from that run's stream;
   - restores the heap with `heapreplace`.
3. **`write_lines` joins 4,096 records at a time and writes them.**

## Results

**Interleaved methods, one process, CPU 3.** Medians, with the range of five in brackets:

| Method | Run 1 | Run 2 |
| --- | --- | --- |
| **`merge_runs` and `write_lines`** | **732.1 ms** [728.8–741.1] | **741.9 ms** [735.7–759.3] |
| block-wise merge, the practical | 427.5 ms [427.2–434.0] | 432.7 ms [428.9–433.6] |
| GNU `sort -m` on the runs as text, for reference | 261.9 ms [219.1–266.3] | 252.2 ms [239.5–293.8] |
| the runs read and drained, no merge | 282.3 ms [279.7–283.9] | 279.7 ms [277.6–282.4] |
| `zlib.decompress` alone on the runs' 1,742 blocks | 208.2 ms [207.6–208.9] | 208.4 ms [207.6–210.1] |

**The parts, from a second script, five repetitions:**

| Part | Run 1 | Run 2 |
| --- | --- | --- |
| the runs drained | 277.2 ms [275.7–279.6] | 278.1 ms [273.2–280.3] |
| the merge drained | 666.9 ms [661.8–668.9] | 666.3 ms [662.4–668.0] |
| the merge and `write_lines` | 742.2 ms [741.3–776.1] | 737.8 ms [733.5–773.7] |

**C, `work/merge_rows`:**
- **The method:** each partition's runs are loaded as text first. The timer then covers only the merge
  and the write.
- **The merge** takes the smallest of the five current lines by a linear scan and copies it out with
  `fwrite`.
- **Times:** 179.9, 229.5, 219.1, 181.4 and 198.6 ms. The median is 198.6 ms.
- **Check:** its four parts equal `LC_ALL=C gnusort` of the rows, byte for byte.

## Ideal on this host

| Part | Time | Source |
| --- | --- | --- |
| zlib decompression of the 1,742 blocks | 208.2–208.4 ms | measured |
| Parsing the blocks in C | 7.6 ms | 2,176,388 rows × perf/000's 3.5 ns a row (an estimate) |
| Merging the five runs of each partition and writing 104,857,557 bytes in C | 198.6 ms [179.9–229.5] | measured, `work/merge_rows` |
| **Sum** | **414.4–414.6 ms** (an estimate) | |

**This is an upper bound on C's time.**
- `merge_rows` finds each current line's length again with `memchr` at every comparison.
- It reads its runs from DRAM. A pipelined C merge would find each block it had just decompressed
  still in cache.

## Practical in CPython

**The cheapest CPython found merges a block at a time, not a record at a time.** It holds the current
block of each run. In each round:
1. `bound` is the smallest of the blocks' last records. Every held record up to it can go out now.
2. `bisect_right` finds, in each block, where those records end.
3. Each block contributes its slice of them to one list.
4. `list.sort` merges the sorted slices in C, since Timsort finds them as runs.
5. One `join` and one `write` send them out.
6. A block that is used up is replaced by the run's next block.

**Each round uses up at least one whole block,** the one whose last record is the bound. So there are
at most as many rounds as blocks: 1,742.
- Python's own work is a few operations per block.
- The records are handled only inside C calls.
- It holds one block of each run, plus one round's output, so its memory is bounded too.

**It wrote the same 104,857,557 bytes.** The script checks this on the first repetition.

## Gap

| | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| run 1 | 732.1 ÷ 427.5 = **1.71×** | 732.1 ÷ 414.4 = **1.77×** (est.) |
| run 2 | 741.9 ÷ 432.7 = **1.71×** | 741.9 ÷ 414.6 = **1.79×** (est.) |

The block-wise merge is 1.03–1.04× the ideal (est.): 427.5 ÷ 414.4 and 432.7 ÷ 414.6.

## Where the time goes

| Part | Time | Share | A row |
| --- | --- | --- | --- |
| Reading the runs: zlib, `marshal.loads` and `read_run`'s `yield from` | 277.2–278.1 ms | 37–38% | 127–128 ns |
| `heapq.merge` | 388.2–389.7 ms, by subtraction | 52–53% | 178–179 ns |
| `write_lines` | 71.5–75.3 ms, by subtraction | 10% | 33–35 ns |

**`heapq.merge` is pure Python, in `Lib/heapq.py`.** For each record, it:
- unpacks its three-element entry, `[value, order, next]`;
- yields the value;
- calls `next()`, which resumes `read_run`'s generator through its `yield from`;
- stores the new value into the entry;
- calls the C function `_heapreplace`.

**That call compares entries, which are lists.** Each list comparison compares the two `bytes` values
first, and the run's index when they are equal. With five runs, each `heapreplace` makes a few such
comparisons.

**GNU `sort -m` is not a lower bound here.** It merged the text in 252.2–261.9 ms, but it neither
decompresses nor parses blocks. With zlib's 208 ms added, it would take 460–470 ms, slower than the
block-wise merge.

## What it means for milestone 3

These are estimates for the same rows.
- **A reduce task merges 100 MiB of rows in about 0.74 s of CPU.**
- **A 2 GiB sort's reduce side would take about 15 s of CPU, about 3.8 s per worker over four.**
- **The block-wise merge would save about 40% of that.**

The worker cap does not change this. The merge holds one block of each run, about 0.36 MB at most
(explanation 035), so 20 runs need about 7 MB.

## Decision

**`merge_runs` stays `heapq.merge`, as the brief names it.** The brief says: "Merge dozens of sorted
spill files on disk using Python's heapq.merge with streaming buffered file readers".

**The block-wise merge does the same job in 0.58× the time**, with the same bounded memory and the
same bytes out. Whether to replace `heapq.merge` with it is a change to the brief's design, so it is
left for the user to decide.

## Next steps

1. **The sort job:**
   - sample bounds;
   - map tasks that feed `SpillBuffer`;
   - reduce tasks that call `merge_runs` and `write_lines`;
   - four workers capped at 128 MiB, checked against `LC_ALL=C gnusort`.
2. **Possibly, the block-wise merge in place of `heapq.merge`,** if the user agrees.

## Résumé impact

None yet. The merge is a part of the external sort, whose end-to-end result will carry a bullet.
