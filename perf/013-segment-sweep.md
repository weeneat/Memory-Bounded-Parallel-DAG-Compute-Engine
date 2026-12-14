# Perf record 013: finding and deleting a coordinator's segments

| | |
| --- | --- |
| Measured code | `dagrun/segments.py` at `45d8f24` "Find and delete each coordinator's segments by name" |
| Commands | `taskset -c 3 python3 work/segments_45d8f24.py`, run twice (`work/segments-45d8f24.txt`). `taskset -c 3 work/segments_ideal`, run twice (`work/segments-ideal-45d8f24.txt`; source below). Parts timed with `timeit` (`work/segments-parts-45d8f24.txt`) |
| Diagnostics | `strace` of a sweep of three segments (`work/segments_trace_45d8f24.py`, `work/segments-trace-45d8f24.txt`); bytecode of `delete` and `sweep` (`work/dis-segments-45d8f24.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3 |
| State at start | 13:04–13:05. Load average 0.10–0.20; MemAvailable 3,793 MiB; swap in use 17,523 MiB. `top` showed nothing busy, and no `ssh-add`. `/dev/shm` held one other entry |
| Workloads | (A) `delete(pid)` of 1,000 segments of one coordinator, named as a run's would be (`dagrun-<pid>-w<i mod 4>-s0p<i>a0`). Two sizes: empty, and 64 KiB (16 pages each, 62.5 MiB in all). (B) `sweep()` of the same 1,000 segments when their coordinator is dead. (C) `sweep()` with nothing to delete: 1,000 segments of a running coordinator. Each timing in (A) and (B) deletes 1,000 fresh segments; 7 timings per variant, variants interleaved |

## Results

Per segment, the median of 7 timings of 1,000, for run 1 / run 2:

| Workload | Ours | Practical | Ideal | Ours ÷ practical | Ours ÷ ideal |
| --- | --- | --- | --- | --- | --- |
| (A) `delete`, 64 KiB segments | **7.006 / 6.998 µs** | 6.419 / 6.305 | 6.198 / 5.949 | **1.09× / 1.11×** | **1.13× / 1.18×** |
| (A) `delete`, empty segments | 2.289 / 2.371 | 1.931 / 1.774 | 1.847 / 1.490 | 1.19× / 1.34× | 1.24× / 1.59× |
| (B) `sweep`, all dead, 64 KiB | **7.460 / 7.367** | 7.044 / 6.978 | 6.198 / 5.949 | **1.06× / 1.06×** | **1.20× / 1.24×** |
| (B) `sweep`, all dead, empty | 2.702 / 2.715 | 2.399 / 2.413 | 1.847 / 1.490 | 1.13× / 1.13× | 1.46× / 1.82× |
| (C) `sweep`, nothing dead | **0.360 / 0.357** | 0.360 / 0.357 (ours) | 0.08 (estimate) | 1.00× | **4.5×** (estimate) |

- **Whole runs.** Deleting 1,000 segments of 64 KiB takes 7.0 ms, and a sweep that finds nothing
  to delete takes 0.36 ms.
- **Spread.** The full ranges are in the output files. Most timings lie within 10% of their median.
  Single slow timings reached 1.23× the median for `delete` of empty segments (run 2), and 1.7–2.0×
  for the sweeps with nothing dead, which take only 0.36–0.52 ms.
- **The empty segments vary most:** C took 1.85 µs a segment in run 1 and 1.49 µs in run 2.

## Ideal on this host

`work/segments_ideal.c` does the least work that `delete(pid)` must do: it lists `/dev/shm` once
with `readdir` and calls `unlinkat` on each name that starts with the prefix. Its timings give a new
row of [000-host-ceilings.md](000-host-ceilings.md):

- **The kernel's unlink of an empty tmpfs file:** 1.49–1.85 µs, less listing.
- **Listing:** 0.071–0.075 µs a name.
- **Freeing a deleted file's pages:**
  - (6.198 − 1.847) ÷ 16 = 0.272 µs a page in run 1, and (5.949 − 1.490) ÷ 16 = 0.279 µs in run 2;
  - perf/000's 7.0 ms for the 111.5 MB segment, about 27,200 pages, gives 0.26 µs a page, which
    agrees.

The ideal for each workload:

- **(A)** The C program's time.
- **(B)** The same, plus one `kill(pid, 0)` for the dead coordinator. That call is under 0.23 µs per
  1,000 segments, so the ideal stays 6.198 / 5.949 and 1.847 / 1.490 µs a segment.
- **(C) (estimate)** Listing 1,000 names, 71–75 µs, plus reading a pid from each name in C, a few ns
  each, plus one `kill`: **about 80 µs**, or 0.08 µs a segment.

## Practical in CPython

The cheapest CPython code for each workload, measured in the same process:

- **(A)** One listing, then `os.unlink` of each name with the prefix.
  - Two forms, within noise of each other: with the path built by concatenation, 1.931 / 2.020 µs a
    segment when empty, 6.582 / 6.515 µs at 64 KiB; relative to an open directory with `dir_fd`,
    1.979 / 1.774 µs and 6.419 / 6.305 µs.
  - The table takes the cheaper form in each run.
- **(B)** One listing for the whole sweep, a dict of each pid's liveness, and `unlinkat` on each
  dead coordinator's name.
- **(C)** That one-pass sweep took 0.425 / 0.521 µs a segment when nothing was dead: slower than
  ours, which builds a set of pids in one comprehension before checking any of them. So ours is the
  practical for (C).

## Where the time goes

### `delete(pid)`: 0.36–0.60 µs a segment above the practical

| Part | Cost a segment | Measured by |
| --- | --- | --- |
| `os.path.join(SHM, name)` instead of `SHM + "/" + name` | 261.3 − 58.1 = **0.20 µs** | `timeit`, 100,000 × 7 |
| The prefix `f"dagrun-{pid}-"` built again for every name | 118.8 − 25.0 = **0.094 µs** | `timeit` of the comprehension, 1,001 names × 1,000 × 7 |
| A second loop over the list, and a call to `unlink()` with its `try` | the remaining 0.07–0.31 µs | subtraction (estimate) |

The bytecode shows the prefix being rebuilt. The f-string sits in the comprehension's condition, so
for every name, loop `L2` runs `LOAD_CONST 'dagrun-'`, `LOAD_FAST_BORROW pid`, `FORMAT_SIMPLE`,
`LOAD_CONST '-'` and `BUILD_STRING 3`. Those five instructions convert the pid to a string and
allocate a new prefix before `startswith` can run.

```
L2:     FOR_ITER                33 (to L5)
        STORE_FAST_LOAD_FAST    17 (name, name)
        LOAD_ATTR                7 (startswith + NULL|self)
        LOAD_CONST               1 ('dagrun-')
        LOAD_FAST_BORROW         0 (pid)
        FORMAT_SIMPLE
        LOAD_CONST               2 ('-')
        BUILD_STRING             3
        CALL                     1
        TO_BOOL
```

### `sweep()`: two listings

`strace` of a sweep with two segments of a dead coordinator and one of this process:

```
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3
getdents64(3, 0x290f2be0 /* 6 entries */, 32768) = 224
getdents64(3, 0x290f2be0 /* 0 entries */, 32768) = 0
close(3)                                = 0
kill(2428952, 0)                        = 0
kill(2428953, 0)                        = -1 ESRCH (No such process)
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3
getdents64(3, 0x290f2be0 /* 6 entries */, 32768) = 224
getdents64(3, 0x290f2be0 /* 0 entries */, 32768) = 0
close(3)                                = 0
unlink("/dev/shm/dagrun-2428953-w1-s0p3a0") = 0
unlink("/dev/shm/dagrun-2428953-w0")    = 0
```

- **The sweep lists the directory itself, and `delete()` lists it again** for each dead coordinator.
  So a sweep that deletes costs a listing (0.11 µs a name from Python) and `delete`'s overhead above
  one pass: 0.30–0.42 µs a segment in all.
- **`kill(pid, 0)` runs once per coordinator, not per segment:** one call for this process, which
  succeeds, and one for the dead pid, which fails with `ESRCH`.
- **With nothing dead, the sweep's 0.36 µs a name is three parts:**
  - the listing, 0.113 µs;
  - `OWNER.match`, 0.139 µs;
  - `int(owner[1])` and adding to the set, about 0.1 µs (by subtraction, an estimate).

  The C listing takes 0.07 µs a name. The rest is the interpreter matching each name.

## Decisions and next steps

1. **Keep `delete` and `sweep` as they are.** The kernel's work dominates once segments hold data.
   - At 64 KiB a segment, the Python above one pass adds 6–11%.
   - At the 1 MiB and larger segments of milestone 3, freeing takes 256 pages × 0.27 µs = 69 µs a
     segment, against under 0.6 µs of Python: under 1% (an estimate).
2. **The startup sweep is cheap enough to run every time.** It takes 0.36 ms per 1,000 entries in
   `/dev/shm` when nothing is dead, less than half of one worker's life: fork, one task and exit
   take 0.81 ms (record 012).
3. **Two savings, for the next change to `delete()`:**
   - build the prefix once, before the comprehension: 0.094 µs a name;
   - unlink relative to the directory, or with a concatenated path: 0.2 µs a segment.

   Neither is worth a commit on its own: together they would save 0.3 ms for 1,000 segments.
4. **Next in milestone 2:** the coordinator deletes its segments on success, on error, and on
   `SIGINT` and `SIGTERM`, using `delete(pid)`, and calls `sweep()` at startup.

## Résumé impact

None yet. Once the check "no `dagrun-*` entries remain after a normal run, a crash or Ctrl-C" passes,
the pool bullet can say so.

## The ideal program

`work/segments_ideal.c`, built with `gcc -O2 -Wall -Wextra -o work/segments_ideal
work/segments_ideal.c`. Each timing makes 1,000 segments, untimed, then times one pass that lists
`/dev/shm` and unlinks every name with the prefix. The last pass only lists.

```c
// The least work delete(pid) must do: list /dev/shm once and unlink each name with the prefix.
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { N = 1000, REPS = 7 };
static char data[64 * 1024];

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void make(const char *prefix, size_t size) {  // N segments named as a run's would be
    char path[256];
    for (int i = 0; i < N; i++) {
        snprintf(path, sizeof path, "/dev/shm/%sw%d-s0p%da0", prefix, i % 4, i);
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
        if (fd < 0 || (size && write(fd, data, size) != (ssize_t)size)) { perror(path); exit(1); }
        close(fd);
    }
}

static int delete(const char *prefix, int unlink_them) {  // returns how many names matched
    DIR *d = opendir("/dev/shm");
    size_t len = strlen(prefix);
    int n = 0;
    for (struct dirent *e; (e = readdir(d)) != NULL;)
        if (strncmp(e->d_name, prefix, len) == 0) {
            n++;
            if (unlink_them && unlinkat(dirfd(d), e->d_name, 0) != 0) { perror(e->d_name); exit(1); }
        }
    closedir(d);
    return n;
}

static int by_time(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static void show(const char *label, double *t) {
    qsort(t, REPS, sizeof *t, by_time);
    printf("%-40s %9.1f µs [%.1f–%.1f]  %6.3f µs a segment\n", label, t[REPS / 2] * 1e6, t[0] * 1e6,
           t[REPS - 1] * 1e6, t[REPS / 2] * 1e6 / N);
}

int main(void) {
    char prefix[64];
    double t[REPS];
    snprintf(prefix, sizeof prefix, "dagrun-%d-", getpid());
    memset(data, 'x', sizeof data);
    for (size_t size = 0; size <= sizeof data; size += sizeof data) {
        for (int r = 0; r < REPS; r++) {
            make(prefix, size);
            double t0 = now();
            if (delete(prefix, 1) != N) { fprintf(stderr, "wrong count\n"); return 1; }
            t[r] = now() - t0;
        }
        char label[64];
        snprintf(label, sizeof label, "list and unlink, %zu-byte segments", size);
        show(label, t);
    }
    make(prefix, 0);
    for (int r = 0; r < REPS; r++) {
        double t0 = now();
        if (delete(prefix, 0) != N) { fprintf(stderr, "wrong count\n"); return 1; }
        t[r] = now() - t0;
    }
    show("list only, 1000 matching names", t);
    delete(prefix, 1);
    return 0;
}
```

- **Deleting while listing.** Unlinking the entry that `readdir` just returned is safe here.
  - glibc reads entries in batches with `getdents64`.
  - tmpfs gives each entry a stable offset that the next batch resumes from, so removing one does not
    move the others.
  - The count check confirms it: each pass must match all 1,000 names.
- **Why `dirfd(d)`.** `unlinkat` resolves each name inside the already open directory, without
  walking `/dev/shm` again. `os.unlink(name, dir_fd=fd)` makes the same system call from Python.
