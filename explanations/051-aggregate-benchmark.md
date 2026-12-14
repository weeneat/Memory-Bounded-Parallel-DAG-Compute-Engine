# Explanation 051: benchmarking the aggregate job

**Commit explained:** `dccd537` "Benchmark the aggregate job against awk, sort and uniq" (commit 131).
- **`bench/aggregate.py`:** a `pipeline` function and a three-round benchmark.
- **`tests/test_bench_aggregate.py`:** one test of `pipeline`.

## Why it exists

**Milestone 3's check:** "Record peak RSS per worker, run count and spilled bytes, with and without the
combiner." `bench/sort.py` (explanation 042) did this for the sort. This bench does it for the combiner's
job, `aggregate` (explanations 048 and 050).

**The reference answer comes from tools this project did not write:** `awk` cuts out the path,
`gnusort` groups equal paths, and `uniq -c` counts each group. If `aggregate` ever counts wrongly, the
bench stops.

## A concrete input, traced

**Six rows through the pipeline** (`work/pipeline-trace-dccd537.txt`):

```
t1,GET,/api/users/7,200,12        awk -F, '{print $3}'    | gnusort         | uniq -c
t2,GET,/api/items/3,200,40        /api/users/7              /api/items/3          2 /api/items/3
t3,POST,/api/users/7,201,9        /api/items/3              /api/items/3          1 /api/orders/1
t4,GET,/api/items/3,404,3         /api/users/7              /api/orders/1         3 /api/users/7
t5,GET,/api/orders/1,200,25       /api/items/3              /api/users/7
t6,GET,/api/users/7,200,8         /api/orders/1             /api/users/7
                                  /api/users/7              /api/users/7
```

**What each stage does:**
- **`awk -F,`** splits each line at commas. `$3` is the third field, so awk's fields count from 1 where
  `aggregate`'s count from 0.
- **`gnusort`** puts equal lines next to each other. `LC_ALL=C` makes it compare bytes, as Python
  does.
- **`uniq -c`** counts each run of equal adjacent lines. It prints the count right-aligned in seven
  columns, a space, then the line.

**`pipeline` turns those three lines into**
`{b'/api/items/3': 2, b'/api/orders/1': 1, b'/api/users/7': 3}`. It took 2.9 ms and reported a peak of
21.9 MiB. That peak is not any of the three tools' own (see "Where the peak comes from").

**The bench on the 64 MiB log** (`work/aggregate-bench-trace-dccd537.txt`; 1,400,000 rows, CPUs 2–5,
MemAvailable 1,670 MiB):

```
awk | gnusort | uniq -c    0.51 s; peak RSS 148.9 MiB
combiner on     0.14 s; 16 runs, 7,064 bytes spilled; peak RSS per worker 15.5, 15.8, 16.0, 16.2 MiB; same: True
combiner off    0.69 s; 32 runs, 377,737 bytes spilled; peak RSS per worker 53.4, 53.6, 54.0, 54.3 MiB; same: True
```

The two later rounds differed by at most 0.01 s and 0.6 MiB.

**On 64 MiB:**
- **With its combiner, the job is 3.6× as fast as the pipeline:** 0.51 ÷ 0.14.
- **Without it, the job is 1.35× slower:** 0.69 ÷ 0.51.

**Memory:**
- **gnusort's 149 MiB** holds every path it has read: 21 MB of text, a 32-byte line record each
  (45 MB), and its sort's work space.
- **A combining worker holds 300 entries.**

## The code, line by line

```python
from bench.sort import GNU
```

**The same GNU sort command as the sort bench:** `gnusort -S 256M -T work --parallel=4`.
- `-S 256M` lets it buffer about as much as the four workers' budgets.
- `-T work` puts any temporary files on the ext4 disk, not on `/tmp`'s tmpfs, which is RAM.

**On this host, `sort` is uutils, a Rust rewrite, and `gnusort` is GNU coreutils 9.7.** `uniq` is
uutils 0.10.0.

```python
def pipeline(path):
    t, env, peaks = time.perf_counter(), dict(os.environ, LC_ALL="C"), []
```

**`dict(os.environ, LC_ALL="C")` copies the environment with one variable set.** All three tools get
the C locale.

```python
    with (subprocess.Popen(["awk", "-F,", "{print $3}", path], stdout=subprocess.PIPE, env=env) as awk,
          subprocess.Popen(GNU, stdin=awk.stdout, stdout=subprocess.PIPE, env=env) as sort,
          subprocess.Popen(["uniq", "-c"], stdin=sort.stdout, stdout=subprocess.PIPE, env=env) as uniq):
```

**Three processes joined by two pipes,** as a shell would join them, but with no shell.

**The arguments go as a list,** so `{print $3}` reaches awk unchanged. A shell would have expanded
`$3`.

**Each `stdout=subprocess.PIPE` makes a pipe.**
- The child writes into one end.
- The parent gets the other end as `child.stdout`, a file object.
- Passing that object as the next child's `stdin` makes the next process read it.

**Python 3.10 allows a `with` to list several context managers in parentheses.**
- They are entered in order: awk, sort, uniq.
- They are exited in reverse order.

**`Popen.__exit__` closes the parent's pipe ends and calls `wait()`.** So if anything inside the block
raises, leaving the block still waits for each child. No process is left behind.

```python
        awk.stdout.close(), sort.stdout.close()  # only the next process holds each pipe's read end
```

**The parent still holds a read end of both pipes.**

**If gnusort died, awk's writes should fail at once.**
- A writer gets `SIGPIPE` only when no read end is open anywhere.
- While the parent holds one, awk would instead block as soon as the 64 KiB pipe buffer filled, and
  never finish.

**This is the pattern from the `subprocess` documentation's "Replacing shell pipeline".**

```python
        counts = {key: int(n) for n, key in map(bytes.split, uniq.stdout.read().splitlines())}
```

**`read()` returns at end of file:** when uniq exits, after sort, after awk.

**`bytes.split` with no argument splits on runs of whitespace and drops the padding.** So
`b"      2 /api/items/3"` becomes `[b"2", b"/api/items/3"]`.

**Keys stay `bytes`,** like `aggregate`'s.

```python
        for child in (awk, sort, uniq):  # wait4, unlike wait, reports this child's own usage
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)  # so leaving the with waits no more
            assert child.returncode == 0, f"{child.args[0]} exited with {child.returncode}"
            peaks.append(usage.ru_maxrss * 1024)
    return counts, time.perf_counter() - t, max(peaks)
```

**`os.wait4` reaps one child and returns its `struct rusage`.** `ru_maxrss` is in KiB on Linux.

**Setting `returncode` tells `Popen` the child is reaped,** so `__exit__`'s `wait()` returns at once.
- Otherwise it would call `waitpid` on a process ID that no longer exists.
- If the kernel had already given that ID to another of our children, it could reap the wrong process.

**`waitstatus_to_exitcode` turns the raw status into an exit code, or minus the signal number.** The
assert names the failing tool.

### Where the peak comes from

**The six-row run reported 21.9 MiB, yet run alone on two lines:**
- awk peaks at 4.0 MiB;
- uniq at 7.7 MiB;
- gnusort at 1.8 MiB.

**The 21.9 MiB is the parent's.** `work/maxrss-inherit-probe.txt` shows it:

```
parent at start              : VmRSS   12 MiB, VmHWM   12 MiB; true 11 MiB, uniq 12 MiB, gnusort 12 MiB
parent after holding 300 MiB : VmRSS  312 MiB, VmHWM  312 MiB; true 312 MiB, uniq 312 MiB, gnusort 312 MiB
parent after freeing it      : VmRSS   12 MiB, VmHWM  312 MiB; true 312 MiB, uniq 312 MiB, gnusort 312 MiB
```

**`subprocess` starts a child with `vfork`,** so until `exec` the child runs in the parent's own address
space.

**`exec` then records the high-water RSS of the address space it replaces into the new program's
`maxrss`.** In the kernel this is `setmax_mm_hiwater_rss` in `exec_mmap`.
- Here that high-water mark is the parent's `VmHWM`.
- So even `true` reports 312 MiB after the parent has freed the memory.

**So `pipeline`'s peak is the larger of the tools' own peaks and the calling process's peak.**
- **In the bench, that floor is about 20 MiB,** and gnusort's 149 MiB is far above it.
- **dagrun's worker peaks have no such floor.** A worker is forked, not exec'd, and `fork` resets the
  copy's high-water mark to its current RSS (`dup_mm`). Each worker then reads its own `ru_maxrss`.

```python
if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 2048
    path, out = f"work/access-{size}MiB-seed7.csv", "work/aggregate-bench.out"
    make_log(path, size * MiB)
    print(f"{machine_state()}\ninput {path}: {os.path.getsize(path):,} bytes", flush=True)
```

**The size is in MiB and defaults to milestone 3's 2 GiB.**

**`make_log` writes the seeded log unless a file at least that long exists.** The 2 GiB log from the
sort bench is reused.

**`machine_state()` names the commit, the interpreter, the usable CPUs and the memory,** so every
printed result carries them.
- Under `taskset -c 2-5`, `os.sched_getaffinity` counts 4 CPUs.

```python
    for _ in range(3):
        reference, seconds, rss = pipeline(path)
        ...
        for combine in (True, False):
            t = time.perf_counter()
            stats = aggregate(path, out, 4, 2, "count", combine=combine, budget=64 * MiB, cap=128 * MiB)
            seconds = time.perf_counter() - t
```

**Three rounds, each running all three contenders in turn.** Heat and other programs then affect all
three alike, as in the sort bench.

**`aggregate`'s arguments:**
- 4 workers;
- field 2, the path;
- `"count"`;
- a 64 MiB budget per task;
- each worker's address space capped at 128 MiB by `RLIMIT_AS`, counting what it inherits.

```python
            with open(out, "rb") as f:
                same = {key: int(n) for key, n in (line.rsplit(b",", 1) for line in f)} == reference
            os.unlink(out)
```

**`rsplit(b",", 1)` splits at the last comma only,** so a key that held a comma would survive.

**`int(b"4665\n")` accepts the trailing newline,** since `int` strips surrounding whitespace.

**The output is deleted before the next job:** `run_job` creates `out` with `O_EXCL` and would refuse
an existing file.

```python
            peaks = ", ".join(f"{peak / MiB:.1f}" for peak in sorted(stats["peaks"].values()))
            print(f"combiner {'on ' if combine else 'off'}  {seconds:6.2f} s; ...", flush=True)
            assert same, "aggregate's counts differ from uniq -c's"
```

**The line is printed before the assert,** so a mismatch still shows its numbers.

**`flush=True` makes each line appear as it happens,** even when the output goes to a file through
`tee`.

## The test

**`test_awk_sort_and_uniq_count_the_third_field_as_a_counter_does`:**
- **999 rows whose third field cycles through 13 item paths and `/api/users`.**
- **`pipeline`'s counts must equal `collections.Counter`'s.**

**It then runs again with `GNU` replaced by `HOG`.**
- **`HOG` is a Python sort that first fills 64 MiB.** The peak must then exceed 64 MiB, which only the
  largest of the three peaks does.
- **`mock.patch("bench.aggregate.GNU", ...)` patches the name where `pipeline` reads it.**
  `from bench.sort import GNU` copied the reference into `bench.aggregate`. Patching `bench.sort.GNU`
  would change nothing.

**Five seeded bugs, all caught:**
- printing field 2 instead of 3;
- KiB taken as bytes;
- every count set to 1;
- `cat` instead of `uniq -c`;
- the smallest peak instead of the largest.

**The last survived until `HOG` was added.** On 999 rows, all three tools sit at the parent's floor.

**A caution about `HOG`:** the floor means the test tells `max` from `min` only while the test process's
own peak stays under 64 MiB. In the full suite it does: the mutant is caught there.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_aggregate -v
taskset -c 2-5 python3 -u -m bench.aggregate 64     # three rounds on the 64 MiB log
taskset -c 2-5 python3 -u -m bench.aggregate        # milestone 3's run, 2 GiB
```

## How it fits the project

**The 2 GiB run is milestone 3's last measurement.**
- It needs the page cache to hold the 2 GiB log, beside gnusort's 256 MiB and the four workers.
- At this commit, other programs kept MemAvailable at 1.7 GB, so the run waits for a host with room,
  as record 027's sort did (5.4 GB free).

**A rough expectation from the 64 MiB rounds, scaled by 32:**
- **with the combiner:** about 4.5 s;
- **without it:** about 22 s. Each map task's 11,145,000 pairs fill the 53,687,091-byte limit every
  310,000 pairs or so (13.2-byte keys plus `PAIR`), so 36 spills: 36 × 4 partitions × 4 tasks = 576 runs;
- **the pipeline:** at least 16 s, since its sort must spill to `work/` beyond 256 MiB.

## Questions to reason through

1. Why must the parent close `awk.stdout` but not keep or close any write end?
2. If the bench process had first read the whole 2 GiB log into memory, what peak would `pipeline`
   report, and why?
3. The sort bench compares its outputs byte for byte, but this one compares dicts. Name two ways
   `aggregate`'s output file differs from `uniq -c`'s that make a byte comparison fail.
