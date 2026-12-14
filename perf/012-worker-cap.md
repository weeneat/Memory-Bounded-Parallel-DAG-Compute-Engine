# Perf record 012: the worker memory cap

| | |
| --- | --- |
| Measured code | `dagrun/workers.py` and `dagrun/scheduler.py` at `f8256be` "Cap each worker's address space" |
| Commands | `taskset -c 2 python3 -m bench.workers`, run twice at `f8256be` (`work/bench-workers-f8256be.txt`): the default path, with no cap. `taskset -c 2 python3 work/worker_cap_f8256be.py` (`work/worker-cap-f8256be.txt`) and `taskset -c 2 python3 work/worker_cap_faults_f8256be.py` (`work/worker-cap-faults-f8256be.txt`): capped against uncapped in one process |
| Same-session ideals | `taskset -c 2 work/fork_limits 8` (`work/fork-limits-f8256be.txt`) and `work/unix_limits` (`work/unix-limits-f8256be.txt`) |
| Diagnostics | `traceback.format_exc()` timed alone (`work/format_exc_f8256be.py`, `.txt`); `strace` of setting the cap and of one refused allocation (`work/overcap_trace_f8256be.py`, `work/overcap-trace-f8256be.txt`); bytecode of the new lines (`work/dis-cap-f8256be.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 2, and CPU 4 for the worker in round trips |
| State at start | Load average 0.05–0.20; MemAvailable 3,745–3,759 MiB; swap in use 17,523 MiB. `top` showed nothing busy before each run, and no `ssh-add` |
| Workloads | (A) A worker's whole life: fork, one task, close, reap. Each timing covers 200 lives: 7 timings per variant in the benchmark, 7 and 15 interleaved rounds in the scripts. (B) Round trips of one task from a coordinator on CPU 2 to a capped worker on CPU 4: 7 interleaved rounds of 1,000 |

## What changed

`start_worker(handler, inherited, cap)` makes the forked child call
`resource.setrlimit(resource.RLIMIT_AS, (cap, cap))` before it serves. `Pool(handler, n, cap)` gives
every worker the cap. With `cap=None`, the default, the child skips the call.

## Results

### A worker's life

`bench.workers`, uncapped. Each figure is the median of 7 timings of 200 lives:

| Run | `fork_only` | `life_raw` | `life_ours` |
| --- | --- | --- | --- |
| 1 | 507 µs, 173 faults per child | 576 µs, 173 faults | **813 µs**, 305 faults |
| 2 | 513 µs, 173 faults | 587 µs, 174 faults | **814 µs**, 302 faults |

Record 007 measured `life_ours` at 826–831 µs, so the default path did not get slower.

Capped against uncapped, interleaved in one process:

| Script | Uncapped | Capped | Faults per child |
| --- | --- | --- | --- |
| `worker_cap_f8256be.py`, 7 rounds | 848.5 µs [838.8–869.1] | 860.9 µs [847.3–867.0] | not counted |
| `worker_cap_faults_f8256be.py`, 15 rounds | 841.0 µs [811.2–883.0] | 854.3 µs [821.1–869.8] | 308.0 against **313.0** |

Round by round, the capped life was slower in 12 of 15 rounds, by a median of **9.9 µs, 1.2%**. The
absolute times differ from the benchmark's by 3–4% between processes, as record 010 found, so
only the difference within one process is used.

### Round trips through a capped worker

The cap is 283 MiB: this process's address space plus 256 MiB.

| Task | Median per round trip [range] |
| --- | --- |
| Succeeds: allocates 10 bytes | 14.65 µs [14.32–16.05] |
| Raises `ZeroDivisionError` | 181.29 µs [178.33–184.55] |
| Allocates 512 MiB, past the cap | **181.23 µs** [179.61–185.35] |
| Raw socket pair, past the cap, replying with the exception's name only | 7.64 µs [6.99–8.20] |

The over-cap reply carries a 456-character traceback that ends in `MemoryError`.

## Ideal on this host

- **A life (estimate).** A C fork at 8 MiB, 187.2 µs [185.8–188.7], plus a C round trip, 3.69 µs
  [3.67–3.74]: 187.2 + 3.69 = **190.9 µs**. This is a sum of two measurements, as in records 005 and
  007.
  - The cap adds one `prlimit64` system call, under 0.2 µs (0.19 µs even from Python).
  - So the ideal for a capped life is still 191 µs.
- **An over-cap report (estimate).** A C round trip, 3.69 µs, plus the kernel's three refusals traced
  below, each a system call that fails before touching memory: **about 4–5 µs**.

## Practical in CPython

- **A life:** `life_raw`, **576 and 587 µs**. Capping it would add the same 0.19 µs call.
- **An over-cap report:** the raw pair, **7.64 µs**. It sends the failing size as bytes, and its
  capped child replies `b"MemoryError"`.

## Gap

| A life | Ours ÷ practical | Ours ÷ ideal (estimate) |
| --- | --- | --- |
| Run 1 | 813 ÷ 576 = **1.41×** | 813 ÷ 190.9 = **4.26×** |
| Run 2 | 814 ÷ 587 = **1.39×** | 814 ÷ 190.9 = **4.26×** |

A capped life adds 1.2% to both ratios: 9.9 µs, the round-by-round median.

An over-cap report takes 181.23 ÷ 7.64 = **23.7×** the practical, and about 181.23 ÷ 4.5 = **40×** the
ideal (an estimate).

## Where the time goes

### The cap at a worker's start

- **The kernel's share is one system call:**

  ```
  prlimit64(0, RLIMIT_AS, {rlim_cur=87116*1024, rlim_max=87116*1024}, NULL) = 0
  ```

  glibc implements `setrlimit` with `prlimit64` on pid 0, the calling process. Timed from Python, the
  call costs 0.19 µs.
- **That cannot explain 9.9 µs; five page faults can.** A capped child takes 5 more minor faults
  than an uncapped one (313 against 308).
  - Its new line writes to memory that the child still shares copy-on-write with the coordinator.
    It changes the reference counts of the `resource` module, of `setrlimit` and of `cap`, and builds
    a new tuple.
  - The first write to each such page makes the kernel copy it for the child. At about 2 µs a page,
    five copies make about 10 µs (an interpretation, consistent with the counts).
- **The two lines' bytecode runs once per worker:**

  ```
  27  LOAD_FAST_BORROW (cap); POP_JUMP_IF_NONE (to L3); NOT_TAKEN
  28  LOAD_GLOBAL (resource); LOAD_ATTR (setrlimit); PUSH_NULL; LOAD_GLOBAL (resource); LOAD_ATTR (RLIMIT_AS)
      LOAD_FAST_BORROW_LOAD_FAST_BORROW (cap, cap); BUILD_TUPLE 2; CALL 2; POP_TOP
  ```

  `resource` is an imported name, so `setrlimit` is loaded without the method-call form (record 009).
  At once per worker, binding it would save nothing worth a line.

### An over-cap allocation

`strace` of `bytearray(512 MiB)` under a cap 64 MiB above the process's address space:

```
mmap(NULL, 536875008, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = -1 ENOMEM (Cannot allocate memory)
brk(0x421f1000)                         = 0x22211000
mmap(NULL, 537006080, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0) = -1 ENOMEM (Cannot allocate memory)
```

- **glibc tries three ways.** Its `malloc` first asks for the block with `mmap`. Refused, it tries to
  grow the heap with `brk`, which returns the old break unchanged. Then it makes a last `mmap`
  attempt, and returns `NULL`, which CPython turns into `MemoryError`.
- **No page is touched,** so the refusal costs microseconds. Faulting in 512 MiB would cost 131,072
  pages × 1.45 µs = 190 ms (perf/000's first touch).

### Reporting a failure

- **The cap adds nothing to a failure.** The over-cap task and the `ZeroDivisionError` task cost the
  same: 181.23 and 181.29 µs.
- **A failure costs 166.6 µs more than a success** (181.29 − 14.65), almost all of it
  `traceback.format_exc()`. Timed alone on the same kind of two-frame `ZeroDivisionError`
  (`work/format-exc-f8256be.txt`):
  - with its source lines found: **146.2 µs**;
  - compiled under a filename with no file behind it: 79.1 µs;
  - raising and catching alone: 0.3 µs.
- **Why source lines cost 67 µs.** Python 3.14's `traceback.py` checks each file with
  `linecache.checkcache`. For each frame whose line it finds, it runs `ast.parse` twice: in
  `_should_show_carets`, to decide whether to mark the failing expression, and in
  `_extract_caret_anchors_from_line_segment`, to place the `~~~^^` markers that the output shows.
- **The other 79 µs** build the summary of the stack and format it.
- **The remaining ~20 µs** pickle and send the 456-character traceback, the larger reply, and raise
  the exception (an estimate by subtraction).

## Decisions and next steps

1. **Keep the cap as it is.** It costs 1.2% of a worker's start and nothing per task.
2. **Fork workers before the coordinator grows.** The cap counts what a worker inherits at the fork,
   so a large coordinator leaves every worker less room, and each inherited page it writes is copied.
   perf/000 already gives the same advice for fork's own cost.
3. **Leave failure reports as they are while failures are rare.** At 167 µs each, mostly formatting a
   traceback with its source, they are cheap next to any task worth running. If milestone 5's retries
   make them frequent, format without source lines or send the exception's type and message first.
4. **Next in milestone 2: a capped reader that cannot map a segment.** It must leave the segment
   intact. Under `RLIMIT_AS`, a shared map past the cap fails with `OSError` `ENOMEM`
   (`work/rlimit-kinds-53.txt`), which `read_block` lets through without deleting anything.

## Résumé impact

None. The pool bullet already names the cap (`f8256be`); this record adds no number worth a bullet.
