# Host ceilings

Every perf record derives its ideal time from these limits of this machine. They were measured on
2026-12-14 with the commands below; measure again if the hardware, kernel or Python changes.

## Machine

| Part | Value |
| --- | --- |
| CPU | Intel Core i7-10750H: 6 cores, 12 threads, 2.6 GHz base, 5.0 GHz turbo, governor `performance` |
| Caches | 32 KiB L1d and 256 KiB L2 per core, 12 MiB shared L3 |
| Memory | 8 GiB (MemTotal 7,988,384 kB); 44 GiB swap, about 17 GiB of it in use while measuring |
| Storage | WDC PC SN730 256 GB NVMe on PCIe 3.0 x4, ext4 root; `/tmp` and `/dev/shm` are 3.9 GiB tmpfs |
| Kernel | Linux 7.0.0-48-generic, PREEMPT_DYNAMIC; mitigations include Enhanced IBRS and clearing CPU buffers on every return from the kernel |
| Python | CPython 3.14.4 built with GCC 15.2.0; GIL enabled, JIT off, `io.DEFAULT_BUFFER_SIZE` 128 KiB |

## Measured limits

Medians, with the range over all runs in brackets. Single-core rows ran under `taskset -c 2`, on the
256 MiB seeded log `work/access-256MiB-seed7.csv` (268,842,039 bytes) or a slice of it.

| Limit | Value | Method |
| --- | --- | --- |
| Page-cache read, one reader | 8.4 GB/s [7.9–9.0] | `dd if=work/access-256MiB-seed7.csv of=/dev/null bs=128K`, 5 runs, warm cache |
| Page-cache read, 1 MiB blocks | 9.0 GB/s [8.4–9.0] | the same with `bs=1M`, 3 runs |
| NVMe sequential read | 2.0 GB/s [1.3–2.0] | the same with `bs=4M iflag=direct` (O_DIRECT skips the page cache), 3 runs |
| memcpy, one core | 7.74 GB/s [7.3–7.9] | copy 256 MiB through a `memoryview`, 7 runs |
| memchr from DRAM, one core | 14.2 GB/s [13.1–14.4] | `data.find(b"\xff")` over 256 MiB that holds no 0xff byte, 7 runs |
| memchr from L2, one core | 63.8 GB/s [41–67] | the same over a 128 KiB slice, 2,000 scans × 7 runs |
| `bytes.count(b"\n")`, one core | 2.39 GB/s [1.4–2.6] | 7 runs; it counts byte by byte, without memchr |
| DRAM read, all cores | 13.3, 18.1, 18.1, 18.8, 17.3 GB/s with 1, 2, 4, 6, 12 processes | forked processes, each scanning a private 128 MiB copy 5 times (below) |
| Empty system call from Python | 0.26 µs | `os.getppid()` 10⁶ times, 7 runs |
| `os.pread` of 1 B, 4 KiB, 128 KiB | 0.61 µs, 1.4 µs, 10.1 µs | `timeit` on a cached file, 7 runs |
| Interpreter loop | 16.7 ns per `range` step, 12.1 ns per list item, 33.4 ns per generator item | `for _ in ...: pass` over 10⁶ ints and 5.58 M lines |
| First touch of new memory, one core | 1.88 GB/s [1.41–2.04], 2.18 µs per 4 KiB page | `bytearray(64 MiB)`, 7 times: glibc maps it fresh, so every page faults and is zeroed. Copying into pages already present ran at 7.89 GB/s |
| AF_UNIX round trip, two cores | 10.0 µs [8.2–11.3] | `bench/unix_limits.c` (C, `gcc -O2`): 64 bytes each way between CPU 2 and CPU 4, 28 batches of 100,000 round trips over 4 runs |
| AF_UNIX one-way transfer, two cores | 3.81 GB/s: 17.6 ms [17.2–19.4] for 64 MiB | the same program, 256 KiB per system call, 14 transfers with default buffers. Buffers of 1 MiB and 4 MiB gave 17.6 and 18.2 ms, no gain. A later session measured 16.1–16.7 ms, for 256 KiB and 64 MiB calls alike: the limit drifts about 10% with load |
| Fork, exit and reap, one core | 146 µs with nothing resident, 402 µs with 8 MiB, 644 µs with 16 MiB: about 0.12 µs per resident 4 KiB page | `bench/fork_limits.c` (C, `gcc -O2`) under `taskset -c 2`: 7 × 1,000 forks of a child that calls `_exit(0)` at once. The child takes 11 faults (37.5 at 16 MiB, unexplained), the parent 2 |

The memory rows came from this script, run from the repository root with `taskset -c 2` for the
single-core lines (the forked children set their own CPUs):

```python
import os, statistics, time, timeit

data = open("work/access-256MiB-seed7.csv", "rb").read()
dst = memoryview(bytearray(len(data))); dst[:] = data
for label, fn in (("memcpy", lambda: dst.__setitem__(slice(None), data)),
                  ("memchr", lambda: data.find(b"\xff"))):   # no 0xff byte: scans everything
    t = statistics.median(timeit.repeat(fn, number=1, repeat=7))
    print(f"{label}: {len(data) / t / 1e9:.2f} GB/s")

buf = data[:128 << 20]
for k in (1, 2, 4, 6, 12):   # k processes, each scanning a private 128 MiB copy 5 times
    ready_r, ready_w = os.pipe(); go_r, go_w = os.pipe(); pids = []
    for i in range(k):
        if (pid := os.fork()) == 0:
            os.sched_setaffinity(0, {i % os.cpu_count()})
            local = bytes(bytearray(buf))                 # private, already touched
            os.write(ready_w, b"r"); os.read(go_r, 1)    # start together
            t0 = time.perf_counter()
            for _ in range(5):
                local.find(b"\xff")
            os.write(ready_w, f"{time.perf_counter() - t0:.6f}\n".encode().ljust(16)); os._exit(0)
        pids.append(pid)
    for _ in range(k): os.read(ready_r, 1)
    os.write(go_w, b"g" * k)
    slowest = max(float(os.read(ready_r, 16)) for _ in range(k))
    for pid in pids: os.waitpid(pid, 0)
    for fd in (ready_r, ready_w, go_r, go_w): os.close(fd)
    print(f"{k} processes: {k * 5 * len(buf) / slowest / 1e9:.2f} GB/s")
```

## Limits derived by calculation

- **DRAM peak (estimate).** DDR4-2933, the CPU's rated memory, moves 2,933 M transfers/s × 8 bytes =
  23.5 GB/s per channel, or 46.9 GB/s over two. The measured 18.8 GB/s is 80% of one channel and 40% of
  two, which suggests that only one channel is populated, as with a single 8 GB module. This is an inference:
  confirming it needs root for `dmidecode`.
- **PCIe 3.0 x4.** 8 GT/s × 4 lanes × 128/130 encoding ÷ 8 bits = 3.94 GB/s, the bus limit for the drive.
  dd reached 2.0 GB/s with one request in flight; deeper queues would get closer to the bus limit.

## What they mean for the engine

- One copy costs about 0.12 ns per byte on one core (8.4 GB/s), so copying a 64 KiB block takes about 8 µs.
- Two processes already saturate DRAM. Memory-bound phases such as copying and scanning gain at most
  about 1.4× from more workers, while Python-bound phases, at a few hundred MB/s per worker, can scale with cores.
- A system call costs at least 0.26 µs from Python, even when it does nothing, so batch them.
- New memory costs 4.2× a copy: the first write to each 4 KiB page takes a 2.18 µs fault. Reuse
  buffers on hot paths; every new 64 MiB object costs about 36 ms before any data moves.
- A message between two processes costs at least 5 µs each way (half a round trip), and a socket moves
  at most 3.81 GB/s, half the memcpy rate, probably because the kernel copies each byte twice: into
  its buffer, then out again.
- A fork costs about 146 µs plus 31–32 µs per resident MiB of the parent before the child writes
  anything. A Python child then copies each shared page it writes, about 170 pages even when it
  only exits. Fork workers early, while the coordinator is small.
- Each interpreter loop iteration costs 12–17 ns before doing any work, so per-record Python code
  dominates. Batching records into blocks is the main lever.

## Pitfall met while measuring

`bytearray[:] = some_bytes` first measured memcpy at 1.31 GB/s. CPython converts any source that is not
a bytearray into a temporary bytearray before copying (`bytearray_ass_subscript` in
`Objects/bytearrayobject.c`), so that number paid for a fresh 256 MiB allocation, its page faults and a
second copy. Copying through a `memoryview` measures the copy alone: 7.74 GB/s.
