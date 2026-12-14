# Perf record 007: the earlier records on a quiet host

| | |
| --- | --- |
| What | Re-measures this host's ceilings and the main results of records 001–005 after removing a background load that all of them ran under |
| The load | Seven `ssh-add` processes, started by the desktop's `gcr-ssh-agent` with no terminal to ask for a passphrase, each spun at 72–99% of a CPU. The oldest had run for four days. None was pinned, so they could run on any CPU. They were stopped with SIGTERM at 07:01 on 2026-12-14, and the load average fell from about 7 to below 1 |
| Commands | `taskset -c 2 python3 -m work.ceilings_quiet`, the `dd` runs and both C programs (`work/ceilings-quiet.txt`); `bench.splits` at `9661607` and `3802b90` and `bench.ipc` at `2b9419b` and `6946f85`, each twice, from scratch worktrees of those commits with today's `bench/` (`work/remeasure-quiet-host.txt`); `bench.workers` twice and the life breakdown of record 005 (`work/bench-workers-quiet.txt`) |
| State at start | MemAvailable 3,904–4,171 MiB; swap in use 17,531–17,561 MiB; load average 0.4–0.8 |

## Why the load mattered

Seven spinners on six physical cores kept almost every core busy. A benchmark pinned to CPU 2 most
likely shared its core with a spinner on its hyperthread sibling, CPU 8, or took turns with one on CPU 2
itself. This is an inference: where the spinners ran during each measurement was not recorded. Work
that keeps one core busy slowed the most: an interpreter loop step took 16.7 ns instead of 9.7 ns, and
an empty system call 0.26 µs instead of 0.11 µs. Copying, which waits on memory rather than on the core,
barely changed: 7.74 against 7.98 GB/s.

## Host ceilings, before and after

| Limit | Under load | Quiet |
| --- | --- | --- |
| Page-cache read, 128 KiB blocks | 8.4 GB/s | 9.71 GB/s [8.90–10.06] |
| NVMe sequential read | 2.0 GB/s | 2.17 GB/s [1.92–2.17] |
| memcpy, one core | 7.74 GB/s | 7.98 GB/s [7.35–8.11] |
| memchr from DRAM, one core | 14.2 GB/s | 17.78 GB/s [17.32–17.95] |
| memchr from L2, one core | 63.8 GB/s | 109.6 GB/s [102.9–113.9] |
| DRAM read with 1, 2, 4, 6 processes | 13.3, 18.1, 18.1, 18.8 GB/s | 17.3, 17.7, 17.7, 18.9 GB/s |
| Empty system call from Python | 0.26 µs | 0.110 µs |
| `os.pread` of 1 B, 4 KiB, 128 KiB | 0.61, 1.4, 10.1 µs | 0.344, 0.433, 4.09 µs |
| Interpreter loop: `range` step, list item | 16.7, 12.1 ns | 9.7, 5.1 ns |
| First touch of new memory | 1.88 GB/s, 2.18 µs a page | 2.83 GB/s, 1.45 µs a page |
| AF_UNIX round trip in C | 9.09–10.0 µs | 3.88 µs [3.87–4.16] |
| AF_UNIX 64 MiB one way in C | 16.1–18.0 ms | 13.66 ms [13.51–15.56], 4.91 GB/s |
| Fork, exit and reap in C: 0, 8, 16 MiB resident | 146, 402, 644 µs | 68, 195, 320 µs |

[Record 000](000-host-ceilings.md) now lists the quiet values, which later records use.

## The earlier results on the quiet host

Each line is a median over 7 timed calls, two runs, with the same benchmark code as before.

| Record | Workload | Under load | Quiet |
| --- | --- | --- | --- |
| 001 (`9661607`) | Read 256 MiB as 4 ranges | 1,282–1,306 ms, 230–234 ns a line | 589.3–591.4 ms, 105.6–106.0 ns a line |
| 002 (`3802b90`) | The same | 369–386 ms, 66–69 ns a line | 161.3–175.7 ms, 28.9–31.5 ns a line |
| 001–002 | CPython floor, `for line in f` | 324–366 ms | 160.4–174.5 ms |
| 003 (`2b9419b`) | Round trip of a 68-byte task frame | 52.3–52.9 µs | 26.5–26.6 µs |
| 004 (`6946f85`) | The same | 31.1–31.7 µs | 15.2–15.3 µs |
| 003–004 | Raw floor for that round trip | 22.5–23.6 µs | 10.1–10.5 µs |
| 003–004 | One 64 MiB message | 181.8–184.9 ms | 107.8–108.7 ms |
| 003–004 | 64 MiB raw, reused and new buffer | 15.7–17.9 and 65.5–68.6 ms | 13.6–15.4 and 37.2–37.9 ms |
| 005 (`7f4a4c7`) | A worker's life | 1,734–1,761 µs | 826–831 µs |
| 005 | Raw life (practical) | 1,192–1,360 µs | 590–591 µs |
| 005 | Bare `os.fork()` and reap | 986–990 µs | 511–515 µs |
| 005 | Round trip through `serve` | 30.8–31.3 µs | 15.15 µs (one run, record 006's session) |

## Which conclusions hold

The comparisons that the records drew still hold, because each compared measurements from one session:

- **Block reads (002):** 3.4–3.7× faster than commit 3 (591.4 ÷ 161.3 = 3.67 and 589.3 ÷ 175.7 = 3.35),
  against 3.3–3.7× under load. Against the CPython floor they now run at 0.97–1.01×
  (161.3 ÷ 166.4 and 175.7 ÷ 174.5), not 1.01–1.12×. The ideal, recomputed as in record 001 from the
  quiet ceilings, is 268,842,039 B ÷ 9.71 GB/s + 268,842,039 B ÷ 109.6 GB/s = 27.7 + 2.5 = **30.1 ms**,
  5.4 ns a line. Block reads are 5.4–5.8× from it, not 10.2–10.7×.
- **Reused receive buffer (004):** 1.7× faster than commit 8 (26.50 ÷ 15.33 = 1.73 and
  26.60 ÷ 15.24 = 1.75), as under load. Against the raw floor it costs 1.46–1.51× (15.33 ÷ 10.14 and
  15.24 ÷ 10.46). Against the C round trip it costs 3.9–4.0× (15.33 ÷ 3.88 and 15.24 ÷ 3.88).
- **64 MiB message (003–004):** 107.8–108.7 ms, 7.9–8.0× the C transfer (107.8 ÷ 13.66 and 108.7 ÷ 13.66)
  and 2.8–2.9× a raw receive into a new buffer. Under load it was 2.7–2.8×.
- **Worker life (005):** 1.40–1.41× the raw life (826 ÷ 590 and 831 ÷ 591), against 1.29–1.45× under
  load, and 4.2× the ideal of a C fork at 8 MiB plus a C round trip (194.6 + 3.88 = 198.5 µs; 826 ÷
  198.5 = 4.16 and 831 ÷ 198.5 = 4.19). A bare Python fork costs 2.6× a C fork (511 ÷ 194.6 = 2.63 and
  515 ÷ 194.6 = 2.65). The page-fault counts did not change. 4 KiB receive buffers cut a life by
  115–121 µs, which is about 0.9 µs per avoided fault.

What changed is the scale: the earlier absolute times were about twice what this host does when
quiet. Every later record compares results from one session again, so a load that comes back would
show up as a drift in its baselines.

## Résumé impact

The résumé bullets now cite quiet-host numbers: line input 106 → 29–32 ns a line, level with CPython's
fastest loop, and round trips 26.5 → 15.3 µs. The ledger bullet now cites the quiet ceilings and the
re-measurement.
