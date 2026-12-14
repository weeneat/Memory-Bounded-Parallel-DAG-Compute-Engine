# Perf record 021: the end marker

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` at `85c2fda` "End each run with a zero length", against `7fc65ac` in the same process |
| Commands | From the repository root, each twice: `taskset -c 3 python3 work/end_marker_7fc65ac_vs_85c2fda.py` (`work/end-marker-85c2fda.txt`) and `taskset -c 3 python3 work/end_check_cost_85c2fda.py` (`work/end-check-cost-85c2fda.txt`) |
| Ideal | Record 020's, which the marker changes by 4 bytes: 502.2–506.1 ms to write and 203.0–203.3 ms to read (estimates) |
| Practical baseline | `write_run` and `read_run` themselves, as in record 020. `7fc65ac` shows what the marker costs |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4 with zlib 1.3.1; CPU 3; runs under `work/` on ext4, in the page cache |
| State | 17:18:00: load 0.47, package 69 °C, MemAvailable 6,000 MiB, nothing busy in `top` |
| Workload | Record 020's 2,176,388 log rows, sorted, 102,681,169 bytes. Each version writes a new run, reads it back and deletes it, seven times interleaved per run. The old version is loaded from `work/shuffle_7fc65ac.py`, which is `git show 7fc65ac:dagrun/shuffle.py` |

## What changed

- **`write_run` writes `END`, four zero bytes, after the last block.**
- **`read_run`'s loop now asks two things of each 4-byte header:**
  - whether it differs from `END`;
  - whether it is shorter than 4 bytes, which means the file ended first.

  The old loop only asked whether the header was empty.

## Results

**The runs, in ms.** Medians, with the range of seven in brackets:

| Version | Size | Write, run 1 | Write, run 2 | Read, run 1 | Read, run 2 |
| --- | --- | --- | --- | --- | --- |
| `7fc65ac` | 20,079,194 | 660.0 [654.7–684.2] | 666.8 [661.8–695.2] | 261.6 [260.9–262.7] | 262.2 [260.5–263.8] |
| `85c2fda` | 20,079,198 | 655.1 [653.0–691.1] | 670.7 [662.0–694.3] | 262.2 [261.3–265.5] | 262.2 [261.1–264.1] |
| new ÷ old | 4 bytes more | 0.993 | 1.006 | 1.002 | 1.000 |

**No change is measurable.**
- Each new median lies inside the old range of the same run.
- Write medians moved down in run 1 and up in run 2.

**A first try put the drain loop at module level, where its loop variable is a global.** Its output
is transcribed in `work/end-marker-85c2fda-module-level.txt`.
- Both versions read in 286.7–289.5 ms there, 25–27 ms slower than here.
- That is about 12 ns for each of the 2,176,388 rows. Storing `_` into the module's dictionary,
  instead of a local slot, would explain it (an interpretation, not measured alone).
- The script now drains inside a function, as record 020's did, and the reads match record 020's
  261.9–263.7 ms.
- The write medians, 654.1–656.5 ms, and the old-to-new ratios, 0.998–1.004, agree with the runs
  above.

**The check alone, run hot in a loop of 100,000.** Fifteen interleaved repetitions each:

| Loop | Run 1 | Run 2 |
| --- | --- | --- |
| old: `if header:` | 14.0 ns [14.0–15.0] | 14.6 ns [14.6–17.0] |
| new: `if header != END:` and `if len(header) < LENGTH.size:` | 46.6 ns [46.5–49.0] | 48.2 ns [48.2–51.9] |
| added | 32.5 ns a block | 33.6 ns a block |

**For 1,734 blocks that is 0.056–0.058 ms a run:** 0.02% of a 262 ms read.
- The run-to-run spread of the read medians is 0.6 ms, ten times more.
- The check costs:
  - `LOAD_GLOBAL END` and a `COMPARE_OP`, in place of `TO_BOOL`;
  - a call to `len`;
  - `LENGTH.size` and a second compare.

  In all, nine more instructions a block (`work/dis-read-run-85c2fda.txt`).
- **Writing gains one 4-byte `f.write` per run,** into the buffer.

## Gap

| | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- |
| write | **1.00×**, by definition; 0.993–1.006× `7fc65ac` | 655.1 ÷ 506.1 to 670.7 ÷ 502.2 = **1.29–1.34×** (est.) |
| read | **1.00×**, by definition; 1.000–1.002× `7fc65ac` | 262.2 ÷ 203.3 to 262.2 ÷ 203.0 = **1.29×** (est.) |

The ideal is record 020's: zlib's own measured time plus C framing, parsing and page-cache copies.

## Résumé impact

None. The marker buys a check, not speed.
