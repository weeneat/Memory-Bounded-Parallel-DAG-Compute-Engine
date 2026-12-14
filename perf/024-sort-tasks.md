# Perf record 024: the sort's tasks

| | |
| --- | --- |
| Measured code | `dagrun/sort.py` at `ef75910` "Add the external sort's tasks" |
| Commands | From the repository root, each twice: `taskset -c 3 python3 work/sort_tasks_probe_ef75910.py` (`work/sort-tasks-ef75910.txt`) and `taskset -c 3 python3 work/sample_variants_ef75910.py` (`work/sample-variants-ef75910.txt`) |
| Ideal | Records 022 and 023's ideals for spilling and merging, plus perf/000's page-cache, `memchr` and `pread` rates for reading, splitting and sampling (estimates) |
| Practical baseline | The map task's work written by hand, with record 022's spills; record 023's block-wise merge; `sample_bounds`' sampling through one `mmap` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, zlib 1.3.1; CPU 3; files under `work/` on ext4, in the page cache |
| State | 20:23:51: load 0.27, package 56 °C, MemAvailable 5,409 MiB. `top` showed only the terminal at 9% |
| Workload | The 256 MiB seeded log, 268,842,039 bytes. `sample_bounds(path, 4)` samples all of it. One map task covers its first 104,857,557 bytes, 2,176,388 lines, with a 64 MiB budget and the sampled bounds. The four reduce tasks merge that task's runs. Five repetitions per run, the tasks in turn; seven for the sampling variants |

## What it does

1. **`sample_bounds` reads 4 KiB at each of 10,000 seeded random offsets,** keeps the first whole line
   in each, sorts the lines and returns three quartiles.
2. **`map_task`** reads its range in 128 KiB blocks with `read_blocks` and splits each block into
   lines. It hands each list to `SpillBuffer`, which spills five times into four partitions: 20 runs,
   22,493,913 bytes.
3. **Each `reduce_task` merges its partition's five runs** into a part file with `merge_runs` and
   `write_lines`.

**The sampled bounds balance the parts.** The four parts are 25,912,771, 25,707,687, 27,128,945 and
26,108,154 bytes. The largest is 1.035× the mean, and the smallest 0.981×.

## Results

**The tasks, one process, CPU 3.** Medians, with the range of five in brackets:

| Task | Run 1 | Run 2 |
| --- | --- | --- |
| `sample_bounds` | 15.6 ms [15.2–16.1] | 15.2 ms [14.4–16.3] |
| **`map_task`** | **1,743.3 ms** [1,733.8–1,774.4] | **1,743.0 ms** [1,739.2–1,766.3] |
| by hand: read, split and spill at the same points | 1,729.4 ms [1,720.4–1,756.1] | 1,713.0 ms [1,707.6–1,723.2] |
| reading and splitting only | 114.4 ms [113.4–115.1] | 115.7 ms [113.3–117.8] |
| **four `reduce_task`s** | **734.1 ms** [732.3–736.4] | **736.6 ms** [732.9–775.5] |

The hand-written spills wrote byte-for-byte the same runs as `map_task`, which the script checks on
every repetition.

**Sampling, seven interleaved repetitions:**

| Variant | Run 1 | Run 2 |
| --- | --- | --- |
| `sample_bounds`, a `pread` per sample | 13.98 ms [13.72–17.17] | 13.74 ms [13.60–14.82] |
| the same lines found in one read-only `mmap` | 11.89 ms [11.65–14.19] | 11.81 ms [11.66–13.49] |
| the 10,000 seeded offsets alone | 1.74 ms [1.74–1.95] | 1.74 ms [1.74–1.83] |

Both variants return the same bounds.

## Ideal on this host

| Task | Parts | Ideal |
| --- | --- | --- |
| `map_task` | record 022's ideal spill, 1,140.4–1,141.5 ms; reading 104,857,557 bytes from the page cache at perf/000's 9.71 GB/s, 10.8 ms; finding the newlines at perf/000's 17.78 GB/s `memchr`, 5.9 ms | **1,157.1–1,158.2 ms** (an estimate) |
| four `reduce_task`s | record 023's ideal: zlib's measured decompression, C parsing and a measured C merge | **414.4–414.6 ms** (an estimate) |
| `sample_bounds` | 10,000 `pread`s of 4 KiB at perf/000's 0.433 µs, 4.3 ms; their 41 MB from DRAM at 17.78 GB/s, 2.3 ms | **6.6 ms** (an estimate) |

## Practical in CPython

- **`map_task`:** the same reading, splitting, sorting, cutting and `write_run` calls written by hand,
  at the buffer's own spill points: 1,713.0–1,729.4 ms.
- **The reduce tasks:** record 023's block-wise merge, 427.5–432.7 ms. It was not run again; the reduce
  tasks call exactly the code record 023 measured, and took the same time: 734.1–736.6 ms against
  732.1–741.9 ms.
- **`sample_bounds`:** the `mmap` variant, 11.81–11.89 ms.

## Gap

| Task | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| `map_task` | 1,743.3 ÷ 1,729.4 = **1.008×**; 1,743.0 ÷ 1,713.0 = **1.018×** | 1,743.3 ÷ 1,157.1 = **1.51×**; 1,743.0 ÷ 1,158.2 = **1.50×** (est.) |
| four `reduce_task`s | 734.1 ÷ 427.5 = **1.72×**; 736.6 ÷ 432.7 = **1.70×** | 734.1 ÷ 414.4 = **1.77×**; 736.6 ÷ 414.6 = **1.78×** (est.) |
| `sample_bounds` | 13.98 ÷ 11.89 = **1.18×**; 13.74 ÷ 11.81 = **1.16×** | 13.98 ÷ 6.6 = **2.1×**; 13.74 ÷ 6.6 = **2.1×** (est.) |

## Where the time goes

**`map_task`, 1,743 ms:**

| Part | Time | Share |
| --- | --- | --- |
| Reading the blocks and splitting them into lines | 114.4–115.7 ms | 7% |
| The spills, as record 022 measured them on lists built beforehand | 1,585.1–1,586.8 ms | 91% |
| The rest, by subtraction, pairing each run with record 022's run of the same number | 40.5–43.8 ms | 2% |

**What the rest probably is.** It most likely comes from building the lists during the task rather than
before it: each list's new rows land in the caches that the spills then evict. That is an
interpretation, not measured on its own.

**`sample_bounds` is mostly Python per sample:** about 1.4 µs each, the final sort of 10,000 lines
included.
- The offsets alone take 1.74 ms.
- A `pread` costs at least 0.43 µs.
- `mmap` saves the system call. Its pages fault in on first touch, but the kernel maps the neighbouring
  pages of the page cache along with each fault.

**`mmap` saves 2 ms per job, so `sample_bounds` keeps `pread`.** It cannot be outgrown by a file larger
than the address space, and the coordinator could sample under a cap too.

## What it means for milestone 3

These are estimates for the same rows.
- **CPU for 100 MiB of rows,** on one core: sampling 0.015 s, the map side 1.74 s and the reduce side
  0.74 s, about 2.5 s in all.
- **A 2 GiB sort would need about 51 s of CPU.** Over four workers that is about 13 s if the stages
  scale perfectly. They will not quite: the four workers share the memory bus and the page cache.

## Next steps

1. **The job:**
   - fork four workers capped at 128 MiB;
   - check the budget against the cap less the coordinator's address space;
   - run the map stage, then the reduce stage;
   - concatenate the parts and delete the spill directory.
2. **Measure the job on a 2 GiB log** against `LC_ALL=C gnusort`, with peak RSS per worker, run count
   and spilled bytes.

## Résumé impact

None yet. The external sort's end-to-end result will carry a bullet.
