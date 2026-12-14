# Perf record 026: checking the budget against the cap

| | |
| --- | --- |
| Measured code | `dagrun/workers.py` `vm_size` and the check in `dagrun/sort.py` `external_sort`, at `1cf9f59` "Check the sort's budget against the worker cap" |
| Commands | From the repository root: `python3 -u work/budget_probe_1cf9f59.py` (`work/budget-probe-1cf9f59.txt`) and `EDGE=1 python3 -u work/budget_probe_1cf9f59.py` (`work/budget-edge-1cf9f59.txt`). The system-call trace and raw reads are in `work/vm-size-strace-1cf9f59.txt` |
| Ideal | Three system calls on the kernel's shortest file that holds the number, `/proc/self/statm` (an estimate) |
| Practical baseline | `os.open`, `os.read` and `os.close` on `/proc/self/statm`, then `int` of the first field times the page size |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4. The timings ran on CPU 3; the jobs on CPUs 2–5 |
| State | 20:57:57: load 0.37, package 65 °C, MemAvailable 5,415 MiB. `top` showed nothing busy |
| Workload | `vm_size()` 10,000 times × 7. The job on the 256 MiB log, four workers, 128 MiB cap, at budgets from 64 MiB to the largest the check allows, twice each, each run in a fresh interpreter |

## What the check costs

**The check runs once per job, before anything is made.**

| Code | Median a call | Range |
| --- | --- | --- |
| **`vm_size()`**: text-mode `open` of `/proc/self/status`, scan lines to `VmSize:` | **15.82 µs** | 15.65–16.46 |
| The same number from `/proc/self/statm`, buffered binary `open` | 6.76 µs | 6.63–6.87 |
| **Practical:** `os.open`, `os.read`, `os.close` on `statm`, then `int` | **2.82 µs** | 2.76–3.00 |
| `os.open`, `os.read`, `os.close` on `status`, no parsing | 5.44 µs | 5.35–5.46 |
| `os.open` and `os.close` of `status` only (fastest of 7) | 1.39 µs | — |
| An empty system call, `os.getppid()` | 0.11 µs | 0.11–0.11 |

**`strace` of one `vm_size()` call shows five system calls:**

```
openat(AT_FDCWD, "/proc/self/status", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0444, st_size=0, ...}) = 0
lseek(3, 0, SEEK_CUR)                   = 0
read(3, "Name:\tpython3\nUmask:\t0002\nState:"..., 8192) = 1552
close(3)                                = 0
```

- **`/proc` files report a size of 0.** The kernel generates their text on each `read`.
- **One `read` returns all 1,552 bytes.** The generator stops at `VmSize:`, the 18th line, without
  asking for more.
- **`fstat` and `lseek` are the buffered text layer's set-up.**

**Where the 15.82 µs goes:**

| Part | Time | How it was found |
| --- | --- | --- |
| Opening and closing the file | 1.39 µs | measured alone |
| The kernel generating and copying 1.5 KB of status | 4.05 µs | 5.44 − 1.39 |
| Python's text layer: wrapper set-up, two more system calls, decoding 1,552 bytes as UTF-8, splitting into lines, scanning 18 lines, `split` and `int` | 10.4 µs | 15.82 − 5.44, by subtraction |

## Ideal on this host

**About 2.5 µs** (an estimate). That is the practical's three system calls on `statm` less Python's
overhead for three calls: 3 × perf/000's 0.11 µs empty system call is an upper bound on that
overhead, so 2.82 − 0.33 ≈ 2.5 µs.

## Gap

| | Ratio |
| --- | --- |
| Ours ÷ practical | 15.82 ÷ 2.82 = **5.6×** |
| Ours ÷ ideal (est.) | 15.82 ÷ 2.5 = **6.3×** |
| **The check's share of a job** | 15.82 µs of record 025's 2,414 ms = **0.0007%** |

**The function stays as it is.** Switching to `statm` would save 13 µs once per job. The status file
reads clearly in a test, too: `tests/test_workers.py` uses the same function.

## Does every allowed budget fit under the cap?

**The check is necessary, not sufficient.** It leaves the whole budget for the buffer, and other memory
could still push a worker past the cap. So the job ran at budgets up to the largest allowed.

**The baseline is per process.** In this probe the coordinator maps 30,154,752–30,228,480 bytes. That
is more than record 025's 25,862,144, because it imports `json`, `subprocess` and `timeit`. So the
largest budget allowed here was 134,217,728 − 30,228,480 = 103,989,248 bytes, 99.2 MiB.

**A first attempt computed that limit in a lighter interpreter, which maps 28,000,256 bytes.** It
offered budgets of 100.3 and 102.3 MiB, which the check rightly refused in this process. The limit was
then computed inside each run. This is the drift a fixed allowance would have missed.

| Budget | Times, two runs | Runs | Spilled | Largest worker `VmPeak` | Room left under the cap |
| --- | --- | --- | --- | --- | --- |
| 64 MiB | 2,452.5, 2,453.6 ms | 48 | 57,764,424 bytes | 85,958,656 bytes, 82.0 MiB | 46.0 MiB |
| 80 MiB | 2,541.4, 2,503.2 ms | 48 | 57,042,503 bytes | 100,364,288 bytes, 95.7 MiB | 32.3 MiB |
| 96 MiB | 2,486.3, 2,546.9 ms | 32 | 56,430,960 bytes | 111,042,560 bytes, 105.9 MiB | 22.1 MiB |
| **99.2 MiB, the largest allowed** | 2,488.6, 2,518.6 ms | 32 | 56,395,711 bytes | 113,524,736–114,573,312 bytes, 108.3–109.3 MiB | **18.7–19.7 MiB** |
| One byte more | refused in under 0.1 ms, before creating anything | — | — | — | — |

**Every budget the check allowed ran under the cap.**

**A worker's peak address space is its baseline plus its spill limit.** Above the address space it
starts with, 28.8 MiB, the peaks are as follows. The baseline is this run's coordinator's: 30,154,752
bytes, or 30,228,480 for the largest budget.

| Budget | Peak above the baseline | Spill limit, 80% of the budget | Ratio |
| --- | --- | --- | --- |
| 64 MiB | 53.2 MiB | 51.2 MiB | 1.04 |
| 80 MiB | 67.0 MiB | 64.0 MiB | 1.05 |
| 96 MiB | 77.1 MiB | 76.8 MiB | 1.00 |
| 99.2 MiB | 79.4–80.4 MiB | 79.3 MiB | 1.00–1.01 |

- **The charge of length plus 56 bytes a row tracks real memory within 5%.**
- **The other 20% of the budget is room the job never fills.** That is why even the largest budget
  left about 19 MiB.

**Larger budgets were not faster.** 64 MiB was the fastest, at 2.45 s. The others took 2.49–2.55 s,
1–4% slower, from two runs each:
- Above about 86 MiB, each task spills twice instead of three times. That makes 32 runs instead of 48.
  The 1,395,000 rows of a task fit in two spills once 80% of the budget holds 697,500 rows of
  103.2 bytes: 71,982,000 bytes.
- But each spill sorts more rows, with more cache misses per comparison (record 025).
- The default of 64 MiB stays.

## Next steps

1. **Milestone 3's check:** sort a 2 GiB log with four workers capped at 128 MiB. Compare it with
   `LC_ALL=C gnusort`, and record peak RSS per worker, run count and spilled bytes.

## Résumé impact

**The external sort bullet gains its safety number:** a startup check refuses any budget that cannot
fit under the cap, and the largest budget it allows peaked 19 MiB under the cap.
