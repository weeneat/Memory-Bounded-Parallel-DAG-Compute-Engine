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

Measured on a quiet host at 07:25 on 2026-12-14. Earlier that day, seven stuck `ssh-add` processes
kept about six CPUs busy, and records 001–005 used limits measured under that load; [record
007](007-quiet-host.md) lists both sets. Medians, with the range over all runs in brackets. Single-core rows ran under `taskset -c 2`, on the
256 MiB seeded log `work/access-256MiB-seed7.csv` (268,842,039 bytes) or a slice of it.

| Limit | Value | Method |
| --- | --- | --- |
| Page-cache read, one reader | 9.71 GB/s [8.90–10.06] | `dd if=work/access-256MiB-seed7.csv of=/dev/null bs=128K`, 5 runs, warm cache |
| Page-cache read, 1 MiB blocks | 10.07 GB/s [9.87–10.10] | the same with `bs=1M`, 3 runs |
| NVMe sequential read | 2.17 GB/s [1.92–2.17] | the same with `bs=4M iflag=direct` (O_DIRECT skips the page cache), 3 runs |
| memcpy, one core | 7.98 GB/s [7.35–8.11] | copy 256 MiB through a `memoryview`, 7 runs |
| memchr from DRAM, one core | 17.78 GB/s [17.32–17.95] | `data.find(b"\xff")` over 256 MiB that holds no 0xff byte, 7 runs |
| memchr from L2, one core | 109.6 GB/s [102.9–113.9] | the same over a 128 KiB slice, 2,000 scans × 7 runs |
| `bytes.count(b"\n")`, one core | 4.27 GB/s [4.12–4.31] | 7 runs; it counts byte by byte, without memchr |
| DRAM read, all cores | 17.3, 17.7, 17.7, 18.9 GB/s with 1, 2, 4, 6 processes | forked processes, each scanning a private 128 MiB copy 5 times (below). 12 processes were not rerun, to stay within free memory |
| Empty system call from Python | 0.110 µs [0.110–0.112] | `os.getppid()` 10⁶ times, 7 runs |
| `os.pread` of 1 B, 4 KiB, 128 KiB | 0.344, 0.433, 4.09 µs | `timeit` on a cached file, 10,000 calls × 7 runs |
| Interpreter loop | 9.7 ns per `range` step, 5.1 ns per list item, 13.8 ns per generator item; 10.5 ns per item of a list of 2,176,388 separate 80-byte `bytes` objects | `for _ in ...: pass` over 10⁶ ints, 7 runs; the generator wraps a list of 10⁶ ints. The `bytes` list is record 009's rows, spanning 174 MB: the reference count of each item misses the caches |
| First touch of new memory, one core | 2.83 GB/s [2.66–2.87], 1.45 µs per 4 KiB page | `bytearray(64 MiB)`, 7 times: glibc maps it fresh, so every page faults and is zeroed |
| AF_UNIX round trip, two cores | 3.88 µs [3.87–4.16]; the parent spends 2.66 µs [2.65–2.88] of CPU on each | `bench/unix_limits.c` (C, `gcc -O2`): 64 bytes each way between CPU 2 and CPU 4, 7 batches of 100,000 round trips |
| AF_UNIX one-way transfer, two cores | 4.91 GB/s: 13.66 ms [13.51–15.56] for 64 MiB | the same program, 256 KiB per system call, 7 transfers with default buffers. Under load, 1 MiB and 4 MiB buffers and 64 MiB calls made no difference |
| Fork, exit and reap, one core | 68 µs with nothing resident, 195 µs with 8 MiB, 320 µs with 16 MiB: 0.062 µs per resident 4 KiB page | `bench/fork_limits.c` (C, `gcc -O2`) under `taskset -c 2`: 7 × 1,000 forks of a child that calls `_exit(0)` at once. The child takes 11 faults (207.5 at 16 MiB, unexplained), the parent 2 |
| Clock under sustained load | 1 busy core: 4.60 GHz, then 4.30 after about 35 s. 2 cores: 4.40, then 3.70–3.80 after about 15 s. 4 cores: 3.90–4.18, then 3.00–3.10 after 15–20 s | `work/sustained_clock.py`: pure-Python spins for 60 s after 30 s of rest, sampling `scaling_cur_freq`, the package temperature and the thermal throttle counters every 5 s. On 4 cores the clock falls while the package cools from 89 to 75 °C, with no throttle event: a power limit |
| Word count in C, one core | 17.3 ns a word: 717.6 ms [704.8–720.5] for 256 MiB of Zipf text, 41,436,000 words, 43,327 distinct | `bench/wordcount.c` (`gcc -O2`) on CPU 3, 7 runs. Four copies at once, a quarter of the words each, take 297.0 ms [283.9–300.8] at 2.9 GHz |
| Write into new `/dev/shm` pages, one core | 5.2 GB/s: 21.4 ms [21.0–23.0] for 1,701 `pwrite`s of 64 KiB, 111.5 MB. Deleting the segment then takes 7.0 ms, 0.26 µs a page | `bench/shm_write.c`, second pass, on CPU 3, 7 runs. Faster than first touch, since a fully written page is neither zeroed nor faulted |
| Pack rows into 64 KiB blocks in C, one core | 23.5 ns a row: 51.2 ms [49.7–54.1] for 2,176,388 log rows of 47.2 bytes, creating and deleting the segment included; about 10.5 ns of it packing | `bench/shm_write.c`, first pass, on CPU 3, 7 runs. Packing is the total less the kernel's 21.4 + 7.0 ms (an estimate) |
| Read 64 KiB `/dev/shm` blocks, one core | 6.8 µs a block with `pread`: 11.5–11.6 ms for 1,701 blocks, 111.4 MB, 9.6 GB/s. 6.9 µs to map one instead, read a byte of each page and unmap it: 11.7 ms | `bench/shm_read.c`, the passes that parse nothing, on CPU 3, 2 runs of 7. Each block's segment is opened and closed too, as `read_block` does |
| Read and parse 64 KiB blocks in C, one core | 8.7–8.8 ns a row: 18.9–19.2 ms to `pread` the 1,701 blocks of 2,176,388 log rows and copy each record out, 3.4–3.5 ns of it parsing from cache. Mapped instead: 24.5–25.0 ms, with 5.9–6.1 ns of parsing, since the parse then reads the block from DRAM | `bench/shm_read.c`, the passes that copy records out, on CPU 3, 2 runs of 7. Parsing is a pass less the same pass without parsing (an estimate) |
| Delete `/dev/shm` files, one core | 1.49–1.85 µs a file to list `/dev/shm` and `unlinkat` an empty one; 5.95–6.20 µs at 64 KiB, so 0.27–0.28 µs a page; listing alone 0.071–0.075 µs a name | `work/segments_ideal.c` (source in [record 013](013-segment-sweep.md)) on CPU 3: 7 passes over 1,000 fresh files, run twice |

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
  23.5 GB/s per channel, or 46.9 GB/s over two. The measured 18.9 GB/s is 80% of one channel and 40% of
  two, which suggests that only one channel is populated, as with a single 8 GB module. This is an inference:
  confirming it needs root for `dmidecode`.
- **PCIe 3.0 x4.** 8 GT/s × 4 lanes × 128/130 encoding ÷ 8 bits = 3.94 GB/s, the bus limit for the drive.
  dd reached 2.17 GB/s with one request in flight; deeper queues would get closer to the bus limit.

## What they mean for the engine

- One copy costs about 0.13 ns per byte on one core (memcpy at 7.98 GB/s), so copying a 64 KiB block
  takes about 8 µs.
- One core already scans DRAM at 17.3 GB/s and six reach only 18.9 GB/s, so scanning gains at most
  about 1.1× from more workers. Copying, at 8 GB/s per core, could gain up to about 2.4× (18.9 ÷ 7.98).
  Python-bound phases, at a few hundred MB/s per worker, scale with cores.
- A system call costs at least 0.11 µs from Python, even when it does nothing, so batch them.
- New memory costs 2.8× a copy: the first write to each 4 KiB page takes a 1.45 µs fault. Reuse
  buffers on hot paths; every new 64 MiB object costs about 24 ms before any data moves.
- A message between two processes costs at least 1.9 µs each way (half a round trip), and the sender
  spends about 1.3 µs of CPU on it. A socket moves at most 4.91 GB/s, 62% of one core's memcpy rate:
  each byte is copied twice, into the kernel by the sender and out by the receiver, on two cores at
  once (an interpretation).
- A fork costs about 68 µs plus 16 µs per resident MiB of the parent before the child writes
  anything. A Python child then copies each shared page it writes, about 170 pages even when it
  only exits. Fork workers early, while the coordinator is small.
- CPU-bound work gains 3.6–3.8× from four cores in bursts shorter than about 15 s (record 006, at
  4.27–4.30 GHz), but only about 2.4–2.8× when it runs longer, once the clock falls to 3.0 GHz.
  Every scaling result must say how long it ran.
- Each interpreter loop iteration costs 5–14 ns before doing any work, so per-record Python code
  dominates. Batching records into blocks is the main lever. Over millions of separate objects
  the bare loop costs about 10 ns, since touching each object's reference count misses the caches.
- `/dev/shm` takes 64 KiB blocks at 5.2 GB/s and frees them at 0.26 µs a page, so moving records
  through it costs the kernel about 13 ns per 47-byte row: the Python around it decides the speed.
- Reading a 64 KiB block back costs the kernel about 7 µs, mapped or copied. A copy leaves the block in
  L2 for the parse, while a mapped block is first read from DRAM by the parse, so copying with `pread`
  wins in C. It wins in CPython too, where an mmap object's buffer calls also cost more (record 011).
- Deleting a `/dev/shm` file costs the kernel 1.5–1.9 µs plus 0.27 µs a page, so cleaning up after a
  run costs little beside writing its segments: 1,000 segments of 64 KiB take about 6 ms.

## Pitfall met while measuring

`bytearray[:] = some_bytes` first measured memcpy at 1.31 GB/s. CPython converts any source that is not
a bytearray into a temporary bytearray before copying (`bytearray_ass_subscript` in
`Objects/bytearrayobject.c`), so that number paid for a fresh 256 MiB allocation, its page faults and a
second copy. Copying through a `memoryview` measures the copy alone: 7.74 GB/s.
