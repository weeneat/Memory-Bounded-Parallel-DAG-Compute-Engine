# Explanation 016: the C block writer, the ideal for perf record 009

**Commit explained:** `ffb8b62` "Record the perf of the block writer" (commit 42). It added
`bench/shm_write.c` and [perf record 009](../perf/009-block-writer.md).

## Why a C program

AGENTS.md asks how far each measured time is from an ideal derived from this host's limits. For the
word count, `bench/wordcount.c` played that part ([013](013-c-word-count.md)). Here it is
`bench/shm_write.c`, which does exactly what `BlockWriter` does
([014](014-block-writer.md)):

- packs each row behind a 4-byte big-endian length;
- starts a new block when the next row would overflow 64 KiB;
- `pwrite`s each block at a multiple of 4,096 into a new `/dev/shm` segment;
- closes the segment and deletes it.

It has no interpreter, no objects and no reference counts. What remains is the kernel's work, which
CPython cannot avoid either, and the bare copying.

It also measures the kernel's share alone: a second pass writes as many full blocks without packing
anything.

## A concrete input, traced

`work/three-rows.csv` holds the log's first three rows, 143 bytes with their newlines (`head -3`).
Run `work/shm_write work/three-rows.csv 143` under `strace -e trace=openat,pwrite64,unlink`:

1. **Map the input.**
   ```c
   int in = open(argv[1], O_RDONLY);
   size_t size = strtoull(argv[2], NULL, 10);
   const char *data = mmap(NULL, size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, in, 0);
   ```
   - `open` returns 3, as strace shows: `openat(AT_FDCWD, "work/three-rows.csv", O_RDONLY) = 3`.
   - `strtoull` turns the text `"143"` into the number 143.
   - `mmap` maps the 143 bytes read-only. `MAP_POPULATE` makes the kernel fill in the page tables now,
     so no page fault lands inside the timed loop. Python's rows are likewise already in memory when
     its timing starts.
2. **Keep whole lines only.** `while (end > data && end[-1] != '\n') end--;` walks back from the end to
   just after the last newline. The file ends with one, so nothing is dropped. With the benchmark's
   100 MiB it drops the same 43-byte partial row as Python's `rpartition`
   ([015](015-writer-benchmark.md)).
3. **Create the segment.** `open(SEGMENT, O_WRONLY | O_CREAT | O_EXCL, 0600)` returns 4. strace
   shows no `O_CLOEXEC` here: C adds no flags of its own, unlike Python's `os.open`.
4. **Pack row 1**, 48 bytes:
   ```c
   const char *newline = memchr(p, '\n', end - p);
   uint32_t length = newline - p, be = htonl(length);
   if (used + 4 + length > BLOCK) { ... }        /* 0 + 4 + 48 > 65,536: false */
   memcpy(block + used, &be, 4);
   memcpy(block + used + 4, p, length);
   used += 4 + length, payload += length, p = newline + 1;
   ```
   - `memchr` finds the newline 48 bytes on.
   - `htonl` ("host to network, long") turns 48 into big-endian byte order: `00 00 00 30`.
   - Two `memcpy`s put the header and the row into `block`.
   - `used` becomes 52.
5. **Rows 2 and 3**, 45 and 47 bytes, follow the same way: `used` becomes 101, then 152.
6. **Write the last block.** The loop ends with `used` at 152.
   `if (used && pwrite(fd, block, used, offset) != (ssize_t)used)` writes it, and strace shows
   `pwrite64(4, "\0\0\00002026-12-07T10:09:25Z,GET,/ap"..., 152, 0) = 152`. strace prints the third
   zero byte as `\000` because a digit follows it. That digit `0` is the header's fourth byte, 0x30,
   which is 48, the row's length, and also the ASCII code of the character `0`.
7. **Close, time and delete.** `close(fd)`, then the timer, then `unlink(SEGMENT)`, then the timer
   again. The program prints
   `3 records, 140 payload bytes, 1 blocks: 0.0 ms, of which unlink 0.0 ms; 9047.0 ns a record`.
   Three rows are far too few to time: opening, writing, closing and deleting cost about 27 µs, so each
   row appears to cost 9 µs. On 2,176,388 rows the same costs vanish into 23.5 ns a row.
8. **The second pass** writes `blocks` full blocks, here one, at offsets `i * BLOCK`, without
   packing. It prints `1 full blocks, no packing: ...; 1.53 GB/s`, which is also too small to mean
   anything.

## The rest of the program

- **`#include`s.**
  - `<arpa/inet.h>` declares `htonl`.
  - `<fcntl.h>` declares `open` and its flags.
  - `<stdint.h>` provides `uint32_t`.
  - `<sys/mman.h>` declares `mmap`.
  - `<time.h>` declares `clock_gettime`.
  - `<unistd.h>` declares `pwrite`, `close` and `unlink`.
- **`now()`** reads `CLOCK_MONOTONIC`, a clock that never jumps when the wall-clock time is set. It
  returns seconds as a `double`.
- **`static char block[BLOCK]`.** It lives in the program's zero-filled data segment, not on the stack.
  It is reused for every block of every repetition, so the packing loop never allocates.
- **The rounding.** `offset += (used + 4095) & ~(size_t)4095` rounds up to a multiple of 4,096.
  - Adding 4,095 carries into the next multiple unless `used` already is one.
  - `& ~4095` clears the low 12 bits, since 4,096 is 2¹².
  - For `used` = 19 this gives 4,096, and for 65,528 it gives 65,536, as Python's
    `length + -length % 4096` does.
  - `(size_t)` makes the mask 64 bits wide before `~` flips it. Plain `~4095` would happen to work,
    because the int −4,096 sign-extends to 64 bits. But `~4095u`, an unsigned 32-bit mask, would be
    zero-extended and clear the offset's upper 32 bits.
- **`blocks += used > 0`.** In C a comparison is the int 1 or 0, so this counts the last block only if
  it holds something.
- **The second pass** writes the full static buffer `blocks` times at offsets `i * BLOCK`. It gives
  the cost of moving 64 KiB blocks into new tmpfs pages, and of deleting them, with no packing at all.

## What it does not handle

The program is an ideal for this workload, not a general tool:

- **A row longer than 65,532 bytes would overflow `block`.** The fit check writes out the current
  block, but nothing stops one row from being larger than the buffer. Then `memcpy` would write past
  its end and corrupt memory. The comment says so, and the log's rows are under 60 bytes.
  `BlockWriter` handles such records by giving them a block of their own.
- **A size larger than the file** would map past its end, and touching those pages raises `SIGBUS`.
- **A missing input file is reported as a bad descriptor.** If `open` fails, `mmap` is called with
  −1 and fails with `EBADF`. `perror` prints the last error, so the message says
  "Bad file descriptor" rather than "No such file or directory".

## What it measured

From [perf record 009](../perf/009-block-writer.md), on CPU 3:

- **The whole job: 51.2 ms** [49.7–54.1] for 2,176,388 rows, 23.5 ns a row, with the segment
  created and deleted.
- **Its kernel share:** 21.4 ms to `pwrite` 1,701 full blocks into new tmpfs pages, 5.2 GB/s, and
  7.0 ms to delete the segment, 0.26 µs for each of its 27,205 pages.
- **Packing:** what is left, about 22.8 ms or 10.5 ns a row, an estimate by subtraction.
- **Python against it:** `BlockWriter` at 520 ms is 10.2× this ideal; the fastest CPython loop, at
  338 ms, is 6.6×.

So the kernel would allow a 100 MiB shuffle block write in about 30 ms, and everything above that is
the cost of handling each row in Python.

## How to verify it yourself

```sh
gcc -O2 -Wall -Wextra -o work/shm_write bench/shm_write.c
head -3 work/access-256MiB-seed7.csv > work/three-rows.csv
strace -e trace=openat,pwrite64,unlink work/shm_write work/three-rows.csv 143
taskset -c 3 work/shm_write work/access-256MiB-seed7.csv 104857600
ls /dev/shm          # no dagrun-* entries afterwards
```

To check that C and Python write the same bytes, you could comment out the first `unlink`, run on
`three-rows.csv`, and compare `/dev/shm/dagrun-c-shm-write` with a segment written by `BlockWriter`
from the same three rows. The record checks this through the counts: the same 1,701 blocks and
102,681,169 payload bytes.

## How it fits the project

- **It is the third C ideal**, after `bench/unix_limits.c` for sockets ([005](005-round-trip-benchmarks.md))
  and `bench/wordcount.c` for counting ([013](013-c-word-count.md)). Each measures the same work as
  the Python under test, in the same session.
- **Its kernel figures are now perf/000 rows.** Later records can derive ideals from them without
  rerunning it: for example, the reader and the 100 MiB and 500 MiB transfers that milestone 2 still
  has to measure.

## A question to reason through

C rounds with `(used + 4095) & ~(size_t)4095`, and Python with `length + -length % 4096`. Work out
both for `used` = 4,096 and for `used` = 4,097. Why does the C form need 4,096 to be a power of two?
On Windows, `mmap.ALLOCATIONGRANULARITY` is 65,536: which of the two forms would still be right there,
and would `BlockWriter`'s code need any change?
