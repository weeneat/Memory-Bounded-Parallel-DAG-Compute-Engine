# Perf record 027: milestone 3's sort check, 2 GiB

| | |
| --- | --- |
| Measured code | `dagrun/` at `1cf9f59`, run by `bench/sort.py` at `f657291` "Benchmark milestone 3's sort against GNU sort" |
| Commands | From the repository root: `taskset -c 2-5 python3 -u -m bench.sort` (`work/sort-bench-f657291.txt`, with `/proc/meminfo` every 2 s in `work/sort-bench-f657291-meminfo.txt`), then `taskset -c 2-5 python3 -u work/milestone_probe_f657291.py` (`work/milestone-probe-f657291.txt`) |
| Ideal | Record 025's per-stage ideals scaled to this input, with the merge's larger fan-in, and a measured deletion (estimates) |
| Practical baseline | The same tasks on `multiprocessing.get_context("fork").Pool(4)`, capped the same way |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, GNU coreutils 9.7; CPUs 2–5, four separate cores; files under `work/` on ext4; `vm.dirty_ratio` 20, `vm.dirty_background_ratio` 10 |
| State | `bench.sort` at 21:07:15: load 0.57, package 68 °C, MemAvailable 5,420 MiB, 1,741 MiB of other programs' memory in swap. `top` showed only the terminal, at 10%. The package was at 86 °C when the run ended. The probe at 21:11:10: load 1.14, package 79 °C |
| Workload | `work/access-2048MiB-seed7.csv`: 2,147,839,961 bytes, 44,580,000 lines. `make_log` wrote it in 83 s, and the 256 MiB log is its first 268,842,039 bytes. `external_sort(path, out, 4, budget=64 MiB, cap=128 MiB)` |

## The check

**DESIGN.md's milestone 3 check:** "Sort a 1–2 GiB file with four workers capped at 128 MiB. The output
equals `LC_ALL=C gnusort` byte for byte. Record peak RSS per worker, run count and spilled bytes, with
and without the combiner."

**For the sort, it passes.** `bench.sort` ran three rounds. Each round sorted the log with GNU sort,
with a 256 MiB buffer, four threads and temporary files under `work/`, then with `external_sort`. It
then compared the outputs' SHA-256:

| Round | GNU sort | `external_sort` | Runs | Spilled | Peak RSS of each worker | Same bytes |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 22.72 s, 257.9 MiB | **25.27 s** | 352 | 459,531,546 bytes | 66.0, 66.3, 66.4, 66.6 MiB | yes |
| 2 | 24.50 s, 257.9 MiB | **25.42 s** | 352 | 459,531,546 bytes | 66.0, 66.1, 66.3, 66.5 MiB | yes |
| 3 | 26.46 s, 257.9 MiB | **25.26 s** | 352 | 459,531,546 bytes | 66.1, 66.2, 66.3, 66.6 MiB | yes |

**The workers' memory does not grow with the input.** At 2 GiB they peak at 66.0–66.6 MiB RSS, as at
256 MiB in record 025, 64.6–65.9 MiB. The budget bounds the map side.
- **The reduce side holds one block of each run,** about 120 KiB each.
- **A reduce task here merges 88 runs,** so about 10 MiB, which stays below the map side's peak.
- **The runs and spilled bytes grow with the input:** 352 runs here against 48, 459.5 MB against
  57.8 MB.

**The combiner is not built yet,** so the check's "with and without the combiner" half remains. The
milestone stays open.

**GNU sort slowed from round to round,** 22.72 to 26.46 s, as the package heated to 86 °C. The job held
at 25.26–25.42 s. They ran alternately, so they met the same heat.

## Results by stage

**The probe ran each variant twice, alternately, each in a fresh interpreter, after `sync` and 10 s of
rest.** All four outputs had the same SHA-256.

| Variant | Round 1 | Round 2 |
| --- | --- | --- |
| **The job** | **23,473.6 ms** | **24,447.7 ms** |
| The same tasks on `multiprocessing`'s pool (practical) | 24,481.1 ms | 24,393.4 ms |

| The job's stage | Round 1 | Round 2 | Share |
| --- | --- | --- | --- |
| `sample_bounds` | 17.1 ms | 103.8 ms | 0.1–0.4% |
| **Map stage** | **13,135.9 ms** | **13,845.4 ms** | 56–57% |
| **Reduce stage** | **8,100.2 ms** | **8,319.3 ms** | 34–35% |
| `sendfile` the four parts into the output | 2,155.7 ms | 2,112.3 ms | 9% |
| Delete the spill directory | 58.9 ms | 59.4 ms | 0.2% |
| The rest | 5.9 ms | 7.4 ms | 0.0% |

**The workers peaked at 69,308,416–70,144,000 bytes, 66.1–66.9 MiB.**

**Dirty pages peaked at 959 MiB during the bench run,** with at most 71 MiB under writeback. MemAvailable
never fell below 5,109 MiB.

## Ideal on this host

All of these are estimates. The scale factor is 2,147,839,961 ÷ 268,842,039 = **7.989**.

| Part | Calculation | Ideal |
| --- | --- | --- |
| Sampling, fork, exit and reap | record 025: 6.6 + 1.4 ms, independent of the input's size | 8.0 ms |
| Map stage | record 025's 775.2–775.9 ms × 7.989 | 6,193–6,199 ms |
| Reduce stage | record 025's 277.6–277.7 ms × 7.989 = 2,218–2,219 ms, by rows alone. Record 023's C merge, 48% of its ideal, scanned 5 runs: 4 comparisons a row. A tree over 88 runs needs log₂ 88 = 6.46. If all of the merge's time scaled with comparisons: 2,218 × (0.52 + 0.48 × 6.46 ÷ 4) | 2,218–2,872 ms |
| Concatenation | 2,147,839,961 bytes at perf/000's 7.98 GB/s memcpy, assuming the page cache absorbs the writes | 269 ms |
| Deleting 2,607,371,507 bytes of runs and parts | measured: 58.9–59.4 ms. perf/000's `/dev/shm` rate of 0.27–0.28 µs a page predicts 172–178 ms, three times what ext4 took here, so the measured time stands in | 59 ms |
| **Sum** | | **8,747–9,407 ms** |

## Gap

| | Ratio |
| --- | --- |
| **Ours ÷ practical** | 23,473.6 ÷ 24,481.1 = **0.96×** and 24,447.7 ÷ 24,393.4 = **1.00×** |
| **Ours ÷ ideal** (est.) | probe: 23,473.6 ÷ 9,407 = **2.5×** to 24,447.7 ÷ 8,747 = **2.8×**; bench rounds: 25.26 ÷ 9.407 = 2.7× to 25.42 ÷ 8.747 = 2.9× |
| Ours ÷ GNU sort, same rounds | 25.27 ÷ 22.72 = 1.11×, 25.42 ÷ 24.50 = 1.04×, 25.26 ÷ 26.46 = 0.95× |

## Where the time goes

**Scaling up from 256 MiB:**

| Stage | At 256 MiB, ×7.989 | At 2 GiB | Ratio |
| --- | --- | --- | --- |
| Map | 1,634.7 ms × 7.989 = 13,060 ms | 13,136–13,845 ms | **1.01–1.06×** |
| Reduce | 632.5 ms × 7.989 = 5,053 ms | 8,100–8,319 ms | **1.60–1.65×** |
| Concatenation | 72.8 ms × 7.989 = 582 ms | 2,112–2,156 ms | **3.6–3.7×** |

**The map stage scales linearly.** Its 2.1–2.2× gap to the ideal is record 025's:
- CPython's sort and objects, 1.52×;
- four cores sharing the L3 cache and DRAM, 1.35×.

**The reduce stage costs 1.6× more per row than at 256 MiB.** Each range merges 88 runs instead of 12.
- `heapq.merge` sifts each record through a heap of 88 entries: about log₂ 88 = 6.5 levels against
  log₂ 12 = 3.6.
- Its pure-Python sift, 178–179 ns a row at five runs in record 023, grows with that depth.
- At the same time, the reduce tasks write 2.15 GB of parts into a page cache whose dirty pages were
  already near their limit.
- Record 023's block-wise merge does one C sort per block, so it does not sift every row through a
  heap.

**The concatenation becomes a disk write.** At 256 MiB, `sendfile` copied at 3.7 GB/s into the page
cache. Here it moves 2.15 GB at 1.0 GB/s.
- The job writes about 4.6 GB in all: runs, parts and output.
- `vm.dirty_background_ratio` is 10 and `vm.dirty_ratio` 20, of about 5.4 GB of reclaimable memory.
  So `balance_dirty_pages` starts making writers wait for writeback between about 0.54 and 1.08 GB of
  dirty pages.
- The monitor saw dirty pages at 500–959 MiB in 30 of its 88 samples.
- GNU sort writes its output once.

## Two improvements for the user to decide

Both depart from DESIGN.md's wording, so neither is made here.

1. **Reduce tasks writing straight into the output at known offsets,** instead of writing parts that
   the coordinator concatenates. DESIGN.md says "Each task merges its range and writes a part file.
   Concatenating the parts in order yields the output."
   - It would save the 2.1 s concatenation, 9% of the job, and halve the bytes the reduce stage
     writes.
   - Each range's byte count must be known before merging. Each map task could report its runs'
     uncompressed sizes.
2. **The block-wise merge from record 023,** 1.71× faster at five runs, in place of `heapq.merge`,
   which DESIGN.md names. At 1.71× it would save about 3.4 s here, 14% of the job. With 88 runs the
   factor is unmeasured.

## Next steps

1. **The combiner, for SUM, COUNT, MIN and MAX,** and an aggregate job: count each path's rows, checked
   against `awk | gnusort | uniq -c`. Then this check's "with and without the combiner" half.
2. **Update the milestone table** once that half passes.

## Résumé impact

**The sort bullet now uses the 2 GiB numbers:**
- 25.3 s, byte-identical to GNU sort, which took 22.7–26.5 s with a 256 MiB buffer;
- no worker above 67 MiB at either size.
