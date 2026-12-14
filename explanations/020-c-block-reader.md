# Explanation 020: the C block reader

**Commit explained:** `4bee29e` "Record the perf of the block reader" (commit 51). It added
`bench/shm_read.c`, the program that perf record 011 uses as its ideal. The record, the perf/000 rows
and the corrections to walkthrough 019 are documents, explained by PROGRESS entry 51.

## What it is for

A perf record compares the engine with two references:
- the fastest CPython that does the same work: for reading blocks, that is `pread_block`
  ([019](019-reader-benchmark.md));
- the fastest this host can do it at all: that is what this program measures.

It builds the same segment that `BlockWriter` builds from the 100 MiB log. Then it reads every block
back in four ways, 7 times each:

| Way | Block reached by | Records |
| --- | --- | --- |
| 0 | `mmap`, as `read_block` does ([018](018-block-reader.md)) | each copied out, as slicing copies it into a new `bytes` |
| 1 | `pread` into a buffer, as `pread_block` does | each copied out |
| 2 | `mmap` | none parsed: one byte of each page is read |
| 3 | `pread` into a buffer | none parsed |

Ways 2 and 3 leave only the system calls and the memory traffic. Subtracting them from ways 0 and 1
estimates what parsing costs. That is how record 011 found two things: the kernel charges about 7 µs a
block either way, and a mapped block is slower to parse because the parse itself must read it from
DRAM.

## A concrete input, traced

`work/three-rows.csv` holds three log lines, 143 bytes:

```
2026-12-07T10:09:25Z,GET,/api/orders/37,503,1098
2026-12-07T03:23:37Z,GET,/api/items/59,200,77
2026-12-07T02:27:26Z,GET,/api/users/23,200,1129
```

Run `work/shm_read work/three-rows.csv 143` under
`strace -e trace=openat,mmap,munmap,pread64,pwrite64,close,unlink`.

### Building the segment

1. **`main` maps the input.** It uses `MAP_POPULATE`, so the kernel reads it in at once. The last
   byte is a newline, so `end` stays at `data + 143`.
2. **It creates the segment.** `O_EXCL` refuses a name that already exists:

   ```
   openat(AT_FDCWD, "/dev/shm/dagrun-c-shm-read", O_WRONLY|O_CREAT|O_EXCL, 0600) = 4
   ```
3. **The packing loop adds each line behind its 4-byte length.** The lines are 48, 45 and 47 bytes,
   so `used` goes 52, 101, 152. No line overflows the 64 KiB block, so `put` is not called inside the
   loop.
4. **After the loop, `put(fd, 152, 0)` writes the one block:**

   ```
   pwrite64(4, "\0\0\00002026-12-07T10:09:25Z,GET,/ap"..., 152, 0) = 152
   ```

   - **The record's length looks odd.** The first length is 48, which is `00 00 00 30` in big-endian
     order. Byte `0x30` is the character `0`.
   - **So `strace` writes `\0`, `\0`, then `\000`, then `0`.** It spells the third zero byte with
     three digits because a digit follows it.
   - **`put` records where the block lies:** `offsets[0] = 0`, `lengths[0] = 152`, `blocks = 1`.

### Reading it back

The first pass of each way:

```
openat(AT_FDCWD, "/dev/shm/dagrun-c-shm-read", O_RDONLY) = 4      way 0: mapped, records copied out
mmap(NULL, 152, PROT_READ, MAP_SHARED, 4, 0) = 0x7d1dcea63000
close(4)                                = 0
munmap(0x7d1dcea63000, 152)             = 0
openat(AT_FDCWD, "/dev/shm/dagrun-c-shm-read", O_RDONLY) = 4      way 1: pread, records copied out
pread64(4, "\0\0\00002026-12-07T10:09:25Z,GET,/ap"..., 152, 0) = 152
close(4)                                = 0
```

Ways 2 and 3 make the same calls as ways 0 and 1.

- **Way 0 parses between `close` and `munmap`, with no system call.**
  - At `pos = 0` it reads the length 48 and copies 48 bytes to `out`; `pos` becomes 52.
  - Then 45 bytes, and `pos` becomes 101; then 47 bytes, and `pos` reaches 152, the block's length.
  - The pass returns 3 records.
- **A mapped read is four system calls here, against seven from Python.** CPython's `mmap` adds an
  `fstat`, a duplicate descriptor and its `close` ([018](018-block-reader.md)).
- **Way 2 reads `p[0]` only.** The next page would start at `pos = 4096`, past the block's end.
- **Finally `unlink("/dev/shm/dagrun-c-shm-read") = 0` deletes the segment.**

The program prints one line per way:

```
mmap, records copied out  1 blocks, 3 records: median 0.0 ms [0.0-0.0], 4.25 us a block
pread, records copied out 1 blocks, 3 records: median 0.0 ms [0.0-0.0], 1.07 us a block
mmap, a byte a page read  1 blocks, 0 records: median 0.0 ms [0.0-0.0], 3.83 us a block
pread, nothing parsed     1 blocks, 0 records: median 0.0 ms [0.0-0.0], 1.08 us a block
```

## The code, part by part

### The headers

| Header | What it provides here |
| --- | --- |
| `arpa/inet.h` | `htonl` and `ntohl`: host order to big-endian and back, the `!` in Python's `"!I"` |
| `fcntl.h` | `open` and its flags |
| `stdint.h` | `uint32_t`, an unsigned integer of exactly 4 bytes |
| `stdio.h` | `printf`, `fprintf`, `perror` |
| `stdlib.h` | `exit`, `strtoull` |
| `string.h` | `memcpy`, `memchr` |
| `sys/mman.h` | `mmap`, `munmap` and their flags |
| `time.h` | `clock_gettime` |
| `unistd.h` | `pread`, `pwrite`, `close`, `unlink` |

### The macros and the state

```c
#define BLOCK (64 * 1024)
#define SEGMENT "/dev/shm/dagrun-c-shm-read"
#define CHECK(ok, what) do { if (!(ok)) perror(what), unlink(SEGMENT), exit(1); } while (0)
```

- **`CHECK` stops the program when a call fails, deleting the segment first.**
  - `perror(what)` prints `what` and the message for `errno`, the error the failed call left.
  - Without `unlink(SEGMENT)`, a failed run would leave the segment in RAM, and every later run would
    stop at `O_EXCL`.
- **The commas are C's comma operator.** It evaluates left to right, so the whole reaction fits in
  one statement.
- **`do { ... } while (0)`** makes the macro a single statement that still wants its semicolon.
  `if (x) CHECK(...); else ...` then parses the way it reads.

```c
static size_t offsets[1 << 16], lengths[1 << 16], blocks;
static char block[BLOCK], out[BLOCK];
static volatile char sink;
```

- **`offsets` and `lengths` remember where `put` wrote each block,** so the passes can read them back.
  This is the C form of the descriptors `(name, offset, length)` that `BlockWriter.close()` returns.
- **Why 65,536 entries are enough.** With rows as short as the log's, every block but the last is
  nearly full, so 65,536 blocks would need almost 4 GiB. `/dev/shm` holds 3.9 GiB, so `pwrite` would
  fail first, and `CHECK` would stop the program.
- **`block` is the 64 KiB buffer that packing fills and `pread` reads into; `out` receives each
  record.** Both are static, so they live in the program's zeroed data, not on the stack.
- **`sink` is `volatile`, so the compiler must perform every store to it.**
  - Each store needs its value: `out[0]` after a record's copy, or `p[pos]` from a mapped page.
  - So the copies and reads that feed `sink` cannot be optimized away.
  - Without it, the parse's result would go unused and `gcc -O2` could delete the whole loop.
  - `objdump -d work/shm_read` shows the copy is real. It holds one call to `__memcpy_chk` whose
    destination is `out`, between the `pread` and the `munmap` of the reading loop.

### `now()` and `put()`

```c
static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
```

`CLOCK_MONOTONIC` never jumps when the wall clock is set; it is the clock Python's
`time.perf_counter()` reads on Linux. The function is the same as in [016](016-c-block-writer.md).

```c
static size_t put(int fd, size_t used, size_t offset) { /* write one block; return the next offset */
    CHECK(pwrite(fd, block, used, offset) == (ssize_t)used, "pwrite");
    offsets[blocks] = offset, lengths[blocks++] = used;
    return offset + ((used + 4095) & ~(size_t)4095);
}
```

- **It does what `BlockWriter.flush()` does.** It writes the pending bytes at `offset`, records the
  block, and moves the next offset up to a multiple of 4096 ([016](016-c-block-writer.md) explains
  the mask).
- **`pwrite` returns how many bytes it wrote.** Anything but `used` counts as a failure.
- **The rounding is essential here.** `mmap`'s offset must be a multiple of the page size, or it
  fails with `EINVAL`. The writer rounds so that a reader can map each block.

### `pass()`: one read of every block

```c
static size_t pass(int mapped, int parse) { /* read every block once; return the records copied out */
    size_t records = 0;
    for (size_t i = 0; i < blocks; i++) {
        int fd = open(SEGMENT, O_RDONLY);
        CHECK(fd >= 0, SEGMENT);
```

**Every block is opened and closed on its own.** A reducer's blocks come from many segments, so
`read_block` opens one per block, and the ideal must pay the same.

```c
        char *p = mapped ? mmap(NULL, lengths[i], PROT_READ, MAP_SHARED, fd, offsets[i]) : block;
        CHECK(p != MAP_FAILED, "mmap");
        CHECK(mapped || pread(fd, block, lengths[i], offsets[i]) == (ssize_t)lengths[i], "pread");
        close(fd);
```

- **`p` points at the block's bytes either way.** For a mapped block that is the segment's own pages,
  with no copy. For a `pread`, it is `block` after the kernel copied the bytes there.
- **`mmap` arguments.** `NULL` lets the kernel choose the address. `PROT_READ` makes the pages
  read-only. `MAP_SHARED` maps the segment's pages themselves, not a private copy.
- **`mapped || pread(...)`** uses `||`'s short-circuit: when `mapped` is true, `pread` is never
  called.
- **`close(fd)` comes right after.** A mapping keeps its pages without the descriptor, as
  `read_block` relies on ([018](018-block-reader.md)).

```c
        for (size_t pos = 0, size; parse && pos < lengths[i]; pos += 4 + size, records++) {
            uint32_t be;
            memcpy(&be, p + pos, 4);
            size = ntohl(be);
            memcpy(out, p + pos + 4, size); /* as slicing copies a record into a new object */
            sink = out[0];
        }
```

- **This is `read_block`'s loop in C.** `ntohl` stands for `UNPACK`, `memcpy` into `out` for
  `window[pos:pos + size]`, and `pos += 4 + size` for its two `pos` updates.
- **The length is read with `memcpy` into `be`, not with `*(uint32_t *)(p + pos)`.** Records start
  at any byte, and C does not define a 4-byte read from an address that is not a multiple of 4. The
  compiler turns the 4-byte `memcpy` into one load, which x86 allows at any address, and `ntohl` into
  one `bswap` instruction: `mov 0x0(%rbp,%r14,1),%r13d` then `bswap %r13d` in `objdump`'s listing.
- **`size` is declared with `pos` but first set in the body.** The step `pos += 4 + size` runs only
  after the body has set it.

```c
        for (size_t pos = 0; mapped && !parse && pos < lengths[i]; pos += 4096) sink = p[pos];
        if (mapped) munmap(p, lengths[i]);
    }
    return records;
}
```

- **Way 2 reads one byte of each page,** so that its pages are really faulted in and reached.
- **Record 011 counted the faults.** From Python, a mapped block took one fault, not 16: on the
  first, the kernel maps the block's other cached pages too (its fault-around).
- **`munmap` removes the mapping.** The kernel clears the page-table entries and must discard any TLB
  entries for them. That is part of the 6.9 µs a block that way 2 costs.

### `main()`

```c
    if (argc != 3) return fprintf(stderr, "usage: %s FILE BYTES\n", argv[0]), 2;
    int in = open(argv[1], O_RDONLY);
    size_t size = strtoull(argv[2], NULL, 10);
    const char *data = mmap(NULL, size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, in, 0);
    if (in < 0 || data == MAP_FAILED) return perror(argv[1]), 1;
    const char *end = data + size;
    while (end > data && end[-1] != '\n') end--; /* whole lines only, as the Python benchmark */
```

These lines are the same as in [016](016-c-block-writer.md):
- They map the first `BYTES` bytes of the input.
- They move `end` back past the last newline, as `f.read(100 * MiB).rpartition(b"\n")[0]` does in
  `bench/shm.py`.

```c
    int fd = open(SEGMENT, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return perror(SEGMENT), 1; /* not CHECK: a segment already there is another run's */
```

- **This is the one failure that must not delete the segment.** If the name exists, another copy of
  the program may be using it, or a crashed run left it.
- **`CHECK` would unlink it and could break the other run.** So this line stops without touching it.

```c
    size_t used = 0, offset = 0;
    for (const char *p = data; p < end; ) {
        const char *newline = memchr(p, '\n', end - p);
        uint32_t length = newline - p, be = htonl(length);
        if (used + 4 + length > BLOCK) offset = put(fd, used, offset), used = 0;
        memcpy(block + used, &be, 4);
        memcpy(block + used + 4, p, length);
        used += 4 + length, p = newline + 1;
    }
    put(fd, used, offset);
    close(fd);
```

- **The packing loop is [016](016-c-block-writer.md)'s,** with the block write moved into `put`.
- **It is not timed here.** It only builds the segment that the passes read.

```c
    const char *ways[4] = {"mmap, records copied out", "pread, records copied out",
                           "mmap, a byte a page read", "pread, nothing parsed"};
    for (int way = 0; way < 4; way++) {
        double times[7], t;
        size_t records = 0;
        for (int rep = 0; rep < 7; rep++) {
            double start = now();
            records = pass(way % 2 == 0, way < 2);
            times[rep] = now() - start;
        }
```

- **`way % 2 == 0` selects mapping** for ways 0 and 2.
- **`way < 2` selects parsing** for ways 0 and 1.
- **Each way runs 7 times.** Each run reads all blocks once.

```c
        for (int a = 0; a < 7; a++) /* sort the 7 times, for the median */
            for (int b = a + 1; b < 7; b++)
                if (times[b] < times[a]) t = times[a], times[a] = times[b], times[b] = t;
        printf("%-25s %zu blocks, %zu records: median %.1f ms [%.1f-%.1f], %.2f us a block\n", ways[way],
               blocks, records, times[3] * 1e3, times[0] * 1e3, times[6] * 1e3, times[3] * 1e6 / blocks);
    }
    unlink(SEGMENT);
    return 0;
```

- **The sort orders the 7 times.** Seven numbers need no `qsort`: comparing every pair is 21 tests.
- **The printed numbers.** `times[3]` is the median, and `times[0]` and `times[6]` the fastest and
  slowest, the same figures `bench.harness` prints for Python.
- **The last `unlink` deletes the segment.** Its pages go back to the system.

## Its limits

- **Every line must be much shorter than a block, as in [016](016-c-block-writer.md).** The log's rows
  hold at most 156 bytes.
  - With a 70,000-byte line, the copy into `block` would run past its end.
  - Ubuntu's GCC builds with `_FORTIFY_SOURCE=3` (`gcc -O2 -dM -E -x c /dev/null | grep FORTIFY`).
    That turns a `memcpy` into a known-size buffer into `__memcpy_chk`, which checks the size first.
  - So the program stops with `*** buffer overflow detected ***: terminated` and status 134
    (128 + `SIGABRT`), instead of corrupting memory.
  - The abort skips `CHECK`'s `unlink`, so the segment stays. Remove it with
    `rm /dev/shm/dagrun-c-shm-read`.
- **One run at a time.** The segment's name is fixed, so a second copy stops at `O_EXCL`.

## How to verify it yourself

```sh
gcc -O2 -Wall -Wextra -o work/shm_read bench/shm_read.c                 # no warnings
taskset -c 3 work/shm_read work/access-256MiB-seed7.csv 104857600       # record 011's table
strace -e trace=openat,mmap,munmap,pread64,pwrite64,close,unlink work/shm_read work/three-rows.csv 143
objdump -d --no-show-raw-insn work/shm_read | grep -B8 "__memcpy_chk" | grep "<out>"
ls /dev/shm | grep dagrun                                               # nothing left
```

**Check the machine before timing.** `top -b -n 1 -o %CPU` should show nothing busy. In this session,
a spinning `ssh-add` on CPU 3 made the first run 13–39% slower.

## How it fits the project

- **The shared-memory path now has an ideal for each half.** [016](016-c-block-writer.md)'s program
  writes blocks, this one reads them, and record 011 measures [018](018-block-reader.md)'s
  `read_block` against it.
- **The gap is the interpreter's per-record work.** Python spends about 140 ns parsing a record
  that C parses in 3.4–3.5 ns, and that, not the kernel, sets the reader's speed.
- **What remains open:** mapping against `pread`. It waits for the milestone's transfer benchmark, as
  record 011 sets out.

## A question to reason through

For the three-row file's 152-byte block, pinned to CPU 3 in three runs
(`work/shm-read-c-three-rows.txt`):
- a mapped read costs 3.5–5.7 µs and a `pread` 1.1–1.8 µs;
- for full 64 KiB blocks, the two cost 6.9 and 6.8 µs.

Using the system calls each way makes (four against three), what part of a mapped read hardly grows
with the block's size, and what part of a `pread` does? For blocks of 1 MiB, which would you expect to
be cheaper?
