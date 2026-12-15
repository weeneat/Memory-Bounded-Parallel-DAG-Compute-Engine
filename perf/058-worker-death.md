# Perf record 058: what a worker's death costs

| | |
| --- | --- |
| Measured code | `dagrun/scheduler.py` `Pool.answers`, `Pool.replace` and `Pool.start` at `107d069` "Reap and replace a dead worker and report its death", loaded from `work/code-107d069`; the normal path against `fb65d11` from `work/code-fb65d11` |
| Command | From the repository root, twice each: `CODE=work/code-107d069 taskset -c 2-5 python3 -u work/death_probe_107d069.py` (`work/death-probe-107d069.txt`) and `CODE=work/code-107d069 taskset -c 2-5 python3 -u work/death_parts_107d069.py` (`work/death-parts-107d069.txt`, two runs and a third after fixing its cleanup). Then `CODE=… python3 -u work/answers_probe_fb65d11.py`, alternately with `fb65d11` and `107d069`, twice each (`work/answers-probe-107d069.txt`) |
| Ideal | Record 000's fork, exit and reap in C on one core, at the coordinator's resident size (an estimate) |
| Practical baseline | The same kill, `os.waitpid` and a fork of an equivalent child (a socket pair, closing its copies, blocking in `recv`), in plain CPython, interleaved with ours |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPUs 2–5, four distinct cores. The A/B pins the coordinator to CPU 2 and the workers to CPUs 4, 3, 5 and 1, as record 057 did |
| State | 2026-12-15 07:55:12: load 0.23, 836 tasks, MemAvailable 2,142 MiB, package 54 °C. `top` showed nothing busy. The A/B heated the package to 92 °C |
| Workload | **A pool of 4 workers whose handler returns its task, idle.** Each run SIGKILLs 100 workers one at a time, the oldest first, and times each from `os.kill` until `answers()` returns the death. 7 runs with `gc.collect()` before each, interleaved with the practical. The coordinator's VmRSS is 16.7–16.9 MiB. **The normal path** repeats record 057's workloads: 10,000 tiny tasks in one map, 2,000 maps of one task per worker, and the reference job on 4 workers |

## Results

| Case | Run 1 | Run 2 |
| --- | --- | --- |
| Ours: kill until the death is reported, the worker reaped and replaced | 717.0 µs [713.2–728.0] | 698.5 µs [689.1–707.1] |
| Practical: kill, `waitpid`, socket pair and fork | 437.4 µs [434.6–445.2] | 429.4 µs [413.8–434.3] |

Ours takes 1.63–1.64× the practical (717.0 / 437.4 = 1.64, 698.5 / 429.4 = 1.63).

One more pass of 100 deaths splits ours into three parts (medians):

| Part | Run 1 | Run 2 |
| --- | --- | --- |
| Kill until `select()` returns | 255.9 µs | 258.7 µs |
| `Pool.start`: socket pair, fork, `Receiver`, register | 376.9 µs | 372.3 µs |
| The rest: reap, unregister, close, `answers()` itself | 60.1 µs | 57.3 µs |
| Whole | 711.6 µs | 704.6 µs |

- **Detection** is mostly the victim tearing down its memory. `do_exit` unmaps the address space
  (`exit_mm`) before it closes the files (`exit_files`), and only that close gives the coordinator its end
  of file. The practical's `waitpid` waits for the same exit.
- **`Pool.start` holds the gap.** Wrapped part by part, with `ru_minflt` counting the coordinator's minor
  page faults, copy-on-write copies included (three runs):

| Part | Time, median [min–max] | Faults |
| --- | --- | --- |
| `start_worker`: socket pair, fork, close the child's end | 211.4–217.6 µs [180.2–333.4] | 52–53 |
| `Receiver(sock)`, just after the fork | 111.0–114.9 µs [84.0–259.8] | 78 |
| Store in `workers`, register with the selector | 32.1–33.4 µs [27.7–164.0] | 30–31 |
| Practical: socket pair, fork, close | 187.3–195.6 µs [173.1–328.0] | 55–56 |
| `Receiver(sock)` with no fork before it | 5.1–5.5 µs [5.0–154.8] | 0 |

- **Forking costs about what the practical's does.** Ours is 211–218 µs against 187–196 µs, with the
  same fault count and overlapping ranges.
- **The `Receiver` costs 22× more just after a fork.**
  - It allocates a 256 KiB receive buffer with `bytearray(RECV_SIZE)`, and CPython zeroes all 64 pages.
  - After a fork every private page of the coordinator is shared copy-on-write with the new child. Each of
    those pages, written for the first time, is copied: 78 faults, about 1.4 µs each.
  - With no fork before it, the same allocation reuses the freed buffer and costs 5 µs with no fault.
- **Storing the worker and registering it** writes to dicts and makes a `SelectorKey`. That is 30 more
  copied pages, for 32 µs.
- **So 108 copy-on-write faults** (Receiver and register) cost about 145 µs of the 270–280 µs between ours
  and the practical. The rest is reaping, unregistering, closing and the waits in `select()`.

**The normal path** is unchanged. Medians in time order, before (`fb65d11`) and after (`107d069`)
alternating:

| Workload | Before | After | Before | After |
| --- | --- | --- | --- | --- |
| Per task, one map of 10,000, 1 worker | 15.30 µs | 15.42 µs | 15.84 µs | 16.06 µs |
| Per map of 1, 1 worker | 17.10 µs | 16.97 µs | 17.36 µs | 17.34 µs |
| Per task, one map of 10,000, 4 workers | 5.73 µs | 5.96 µs | 6.08 µs | 5.98 µs |
| Per map of 4, 4 workers | 28.16 µs | 28.79 µs | 28.75 µs | 27.60 µs |
| Reference job, 4 workers | 356.74 ms | 359.30 ms | 360.64 ms | 362.28 ms |

- **Every row rises with time** as the package heated from 70 to 92 °C. The reference job went up 2.56,
  1.34 and 1.64 ms, before and after alike, and kept SHA-256 `68f1b525eebe0e6c…`.
- **What the new code adds per answer is too small to see.** Since 3.11 a `try` costs nothing until it
  raises, since exceptions are found from a table. The list built and added per ready socket is an
  estimated 50 ns.

## Gap

**Ideal (an estimate):**
- **The kernel's own work for a death** is the victim's exit, its reap and one fork. Record 000 measured
  that cycle in C on one core: 68 µs, plus 0.062 µs per resident 4 KiB page of the parent.
- **The coordinator** holds 16.8 MiB, which is 4,301 pages. So the cycle costs 68 + 0.062 × 4,301 =
  335 µs. Record 000 measured 320 µs at 16 MiB.
- **That makes about 330 µs.** It leaves out the victim's own pages beyond what it shares with the
  coordinator, and the signal's delivery.

**Practical:** 429.4–437.4 µs, measured.

| | Time | ÷ ideal (330 µs) | ÷ practical |
| --- | --- | --- | --- |
| Ours | 698.5–717.0 µs | 2.1–2.2× | 1.63–1.64× |
| Practical | 429.4–437.4 µs | 1.30–1.33× | — |

- **The practical's distance from the ideal** is CPython's own work around the same calls: the
  `/proc/self/stat` read after each fork (explanation 074), objects and the `waitpid` wrapper.
- **Ours adds the copy-on-write faults above,** detecting the death through the selector, and reaping
  after the end of file rather than blocking in `waitpid` at once.

## Decision

Keep it as it is. The milestone's check kills two workers during the reference job. At 0.7 ms each that
adds about 1.4 ms to a job of 360 ms (an estimate, 0.4%), before any rerun.

Recorded for later:
- **Reuse the dead worker's `Receiver`** for its replacement, with the new socket and an empty `pending`.
  That would skip the zeroing, and with it most of the 78 faults: about 100 µs per death (an estimate).
- **One buffer for all workers.** The coordinator receives on one socket at a time, so one receive buffer
  could serve every worker, saving 256 KiB per worker. Each `Receiver` would then copy what it keeps into
  `pending`, as it already does.

The probes had a cleanup bug of their own: the practical's children inherited the pool's sockets, so
`pool.close()` waited on workers that never saw end of file until `timeout` ended the process. The
timings had already been printed. The probes now SIGKILL every child before reaping, and the third
`death_parts` run, which finished in 0.16 s, repeats the first two.
