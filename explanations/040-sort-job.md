# Explanation 040: the external sort as a job

**Commit explained:** `2485125` "Run the external sort as a job" (commit 104). It adds `external_sort` to
`dagrun/sort.py`, 41 changed lines, and two tests to `tests/test_sort.py`.

## What it is for

**Explanation 039's tasks only run when something hands them to workers.** `external_sort` is that
something: the coordinator's side of the sort.
1. It samples the bounds.
2. It forks the workers.
3. It runs the map stage, then the reduce stage.
4. It joins the parts into the output.
5. It removes everything it made, whether the job succeeds or fails.

**With it, `dagrun` sorts a file in one call:**

```python
external_sort("work/access-256MiB-seed7.csv", "work/sorted", 4, budget=64 << 20, cap=128 << 20)
```

Record 025 timed that call at 2.41 s. Its output was byte-identical to `LC_ALL=C gnusort`'s.

## A concrete input, traced

`work/job_trace_2485125.py` sorts explanation 039's eight lines with two workers. It wraps `Pool.map`
and `os.sendfile` to print what passes through them (`work/job-trace-2485125.txt`; paths shortened):

```
bounds for 2 ranges: [b'cherry'] | split_ranges: [(0, 21), (21, 39)]
  send map_task('input', 0, 21, 'dagrun-spill-ffdd2cg0/m0', 1048576, [b'cherry'])
  send map_task('input', 21, 39, 'dagrun-spill-ffdd2cg0/m1', 1048576, [b'cherry'])
  got [(0, 'dagrun-spill-ffdd2cg0/m0-0', 33), (1, 'dagrun-spill-ffdd2cg0/m0-1', 40)] from a worker, peak 14,393,344 bytes
  got [(0, 'dagrun-spill-ffdd2cg0/m1-0', 29), (1, 'dagrun-spill-ffdd2cg0/m1-1', 38)] from a worker, peak 14,123,008 bytes
  send reduce_task(['dagrun-spill-ffdd2cg0/m0-0', 'dagrun-spill-ffdd2cg0/m1-0'], 'dagrun-spill-ffdd2cg0/part0')
  send reduce_task(['dagrun-spill-ffdd2cg0/m0-1', 'dagrun-spill-ffdd2cg0/m1-1'], 'dagrun-spill-ffdd2cg0/part1')
  got 14 from a worker, peak 14,393,344 bytes
  got 26 from a worker, peak 14,123,008 bytes
  sendfile(out, dagrun-spill-ffdd2cg0/part0, None, 1,073,741,824) = 14
  sendfile(out, dagrun-spill-ffdd2cg0/part0, None, 1,073,741,824) = 0
  sendfile(out, dagrun-spill-ffdd2cg0/part1, None, 1,073,741,824) = 26
  sendfile(out, dagrun-spill-ffdd2cg0/part1, None, 1,073,741,824) = 0
stats: {'runs': 4, 'spilled': 140, 'peaks': '2 pids'}
out: b'\napple\nbanana\ncherry\ndate\nfig\nkiwi\npear\n'
directory afterwards: ['input', 'out']
```

**Step by step:**
1. **`sample_bounds(path, 2)` gives the one bound, `cherry`,** as explanation 039 traced.
2. **`split_ranges(path, 2)` gives two byte ranges.** Each becomes a map task. The tasks differ only in
   their range and their run prefix, `m0` or `m1`, inside a fresh spill directory.
3. **Each map task returns two runs:** `(partition, path, size)`. The partitions are 0 for lines below
   `cherry` and 1 for the rest.
4. **The coordinator flattens the four runs in map-task order,** then gives each reduce task one
   partition's runs. Partition 0's are `m0-0` then `m1-0`.
5. **The reduce tasks return their parts' sizes:** 14 and 26 bytes.
6. **`sendfile` appends each part to `out`.** The first call copies the whole part. The second returns 0,
   the end of the part, which ends the loop.
7. **`runs` is 4 and `spilled` is 33 + 40 + 29 + 38 = 140 bytes.** Each run here is one tiny block
   plus the 4-byte end marker.

**The same script then makes every reduce task fail:**

```
  send fail(['dagrun-spill-e2tsex6p/m0-0', 'dagrun-spill-e2tsex6p/m1-0'], 'dagrun-spill-e2tsex6p/part0')
  send fail(['dagrun-spill-e2tsex6p/m0-1', 'dagrun-spill-e2tsex6p/m1-1'], 'dagrun-spill-e2tsex6p/part1')
TaskFailed: 'OSError: no space left for dagrun-spill-e2tsex6p/part1'
directory after the failure: ['input']
```

`Pool.map` raised `TaskFailed` with the first failure it received. Nothing the job made survived:
neither `out`, nor the spill directory with its four runs.

## What the kernel sees

**`strace -f` of the same job, with a 1 GiB cap** (`work/job-strace-2485125.txt`, trimmed). Pid 2537131
is the coordinator; 2537132 and 2537133 are the workers.

```
2537131 openat(AT_FDCWD, "work/job-strace/out", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666) = 3
2537131 mkdir("work/job-strace/dagrun-spill-8h3bzqeb", 0700) = 0
2537131 openat(AT_FDCWD, "work/job-strace/input", O_RDONLY|O_CLOEXEC) = 4
2537131 clone(child_stack=NULL, flags=CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD, ...) = 2537132
2537132 prlimit64(0, RLIMIT_AS, {rlim_cur=1048576*1024, rlim_max=1048576*1024}, NULL) = 0
2537131 clone(child_stack=NULL, flags=CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD, ...) = 2537133
2537133 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/m0-0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666 ...
2537132 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/m1-0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666 ...
...
2537133 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/part0", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666 ...
2537132 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/part1", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666 ...
...
2537131 wait4(2537133, [{WIFEXITED(s) && WEXITSTATUS(s) == 0}], 0, NULL) = 2537133
2537131 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/part0", O_RDONLY|O_CLOEXEC) = 4
2537131 sendfile(3, 4, NULL, 1073741824) = 14
2537131 sendfile(3, 4, NULL, 1073741824) = 0
2537131 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb/part1", O_RDONLY|O_CLOEXEC) = 4
2537131 sendfile(3, 4, NULL, 1073741824) = 26
2537131 sendfile(3, 4, NULL, 1073741824) = 0
2537131 openat(AT_FDCWD, "work/job-strace/dagrun-spill-8h3bzqeb", O_RDONLY|O_NONBLOCK|O_CLOEXEC) = 4
2537131 unlinkat(4, "part1", 0)         = 0
...
2537131 unlinkat(4, "part0", 0)         = 0
2537131 rmdir("work/job-strace/dagrun-spill-8h3bzqeb") = 0
```

**What each part shows:**
- **The output is created before anything else, exclusively.** `O_EXCL` makes the kernel refuse an
  existing name, and `O_CLOEXEC` is Python's default (PEP 446).
- **The spill directory is created with mode `0700`, readable by its owner only,** and given a random
  name.
- **`fork` is a `clone` without sharing flags.** There is no `CLONE_VM`, so the child gets a
  copy-on-write copy of the memory. `SIGCHLD` means the parent is signalled when the child exits. The
  two `CHILD_*TID` flags are glibc's record of the child's thread id.
- **Each worker caps itself after the fork,** with `prlimit64`, glibc's way of calling `setrlimit`
  (explanation 021).
- **The workers write the runs and parts.** Worker 2537133 ran range 0's map task and partition 0's
  reduce task.
- **The coordinator reaps both workers before it touches the parts.** `wait4` returns each exit status.
- **`sendfile` moves the bytes inside the kernel,** from the part's page cache to the output's. They
  never pass through a Python buffer.
- **`shutil.rmtree` removes the directory through a descriptor to it.** It opens the directory, then
  calls `unlinkat` relative to that descriptor for each entry. This is the version for which
  `shutil.rmtree.avoids_symlink_attacks` is true: a symbolic link swapped in midway cannot redirect its
  deletions.

## The code, line by line

```python
import contextlib
...
import tempfile

from dagrun.scheduler import Pool
...
from dagrun.splits import read_blocks, split_ranges
```

These are the new imports:
- `contextlib` for `closing`;
- `tempfile` for the spill directory;
- the pool from explanation 009;
- `split_ranges` from explanation 001.

```python
def external_sort(path, out, workers, *, budget=64 << 20, cap=None, spill_dir=None):
```

**The bare `*` makes every parameter after it keyword-only.** `external_sort(p, o, 4, 64 << 20)` raises
`TypeError`; the call must say `budget=64 << 20`. Two byte counts side by side are easy to swap, so
their names must be written out.

**The default budget is 64 MiB,** which record 025 ran under a 128 MiB cap.

```python
    spill_dir = spill_dir or os.path.dirname(os.path.abspath(out))  # a disk, unlike /tmp here
```

**By default, the runs go beside the output.** `tempfile`'s own default, `/tmp`, is tmpfs on this host,
which keeps its files in RAM.
- **Spilling there would move the data from the workers' capped memory into uncapped memory.** That
  would defeat the cap. DESIGN.md says "Spill to real disk".
- **Beside the output, the runs are on a filesystem the caller chose,** with room for the output at
  least.
- **`abspath` first,** because `os.path.dirname("out")` is the empty string.

```python
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)  # fail now, not after sorting
```

**Opening the output first turns a mistake into an instant error.** If `out` exists, `O_EXCL` raises
`FileExistsError` before any work. Without it, a 2 GiB sort would run for half a minute and then fail.

**Why `os.open` and not `open(out, "xb")`?**
- `sendfile` needs a plain file descriptor.
- A Python file object would add a write buffer that is never used.

**The mode must be given.** `os.open`'s default is `0o777`, which would make the output executable.
`0o666`, less the umask, is what `open` uses.

**Opening `out` before the `try` is deliberate.** If the `open` fails, the `except` below must not run,
because it would delete a file that this call did not create.

```python
    try:
        with tempfile.TemporaryDirectory(prefix="dagrun-spill-", dir=spill_dir) as spill:
```

**`TemporaryDirectory` calls `mkdtemp`, which makes the directory and yields its path.** Its exit
deletes the directory and everything in it, however the block ends.

**The prefix names the directory's owner.** A future sweep, like explanation 023's for segments, could
remove the directories that a killed coordinator left.

```python
            bounds = sample_bounds(path, workers)
```

**Sampling happens before any fork.** A missing input then fails before any worker exists. The workers
also start from a coordinator that no longer holds the sample's 10,000 lines.

```python
            with contextlib.closing(Pool(run, workers, cap)) as pool:  # reaped before their runs go
```

**`contextlib.closing(x)` is a context manager whose exit calls `x.close()`.** `Pool` has a `close` but
no `__enter__`/`__exit__`.

**The two `with`s exit innermost first.** So `Pool.close` runs before the directory is deleted. It
closes every socket and waits for every worker (explanation 009).
- **This order matters when a task fails.** `Pool.map` raises at the first failure, while other workers
  may still be writing runs.
- **Reversing it would race the deletion against the writers.** A late run could recreate a file in a
  half-deleted directory, and `rmtree` would fail.

**`run` is the handler from explanation 039.** It calls the task's function and adds the pid and peak
RSS.

```python
                maps = pool.map([(map_task, (path, start, end, f"{spill}/m{i}", budget, bounds))
                                 for i, (start, end) in enumerate(split_ranges(path, workers))])
```

**One map task per worker, over byte ranges of about equal size.**
- **Each task is a tuple that `send` pickles** (explanation 004).
- **`map_task` pickles as its name,** `dagrun.sort.map_task`, and the worker looks it up.
- **The bounds travel inside every task.** That is three lines of about 50 bytes for four workers.

**`Pool.map` returns the results in task order,** whichever worker finished first.

```python
                runs = [entry for result, _, _ in maps for entry in result]  # by map task, then by spill
```

**A comprehension with two `for` clauses** reads like two nested loops, outer first. Each `result` is
a map task's list of `(partition, path, size)` runs. The pid and peak are dropped here and used at the
end.

**The order matters to the merge.** `heapq.merge` emits equal records in the order of its inputs
(explanation 038). Runs in map-task order, then spill order, are input order. For whole lines that
cannot be seen, because equal lines are equal bytes. It will matter once records sort by a key.

```python
                parts = [f"{spill}/part{p}" for p in range(len(bounds) + 1)]
                reduces = pool.map([(reduce_task, ([name for q, name, _ in runs if q == p], part))
                                    for p, part in enumerate(parts)])
```

**One reduce task per partition.** n bounds make n + 1 partitions. Each task receives its partition's
run paths in that order.
- A partition can have no runs, for example when every line is equal. Its reduce task then writes an
  empty part.
- The names `entry` and `name` avoid shadowing `run`, the handler, and `path`, the input.

```python
            for part in parts:  # the kernel appends each part to out, with no copy through Python
                with open(part, "rb") as f:
                    while os.sendfile(fd, f.fileno(), None, 1 << 30):  # None: from f's position, moving it
                        pass
```

**This loop runs after the pool's `with` has ended,** so the workers are gone. It is still inside the
spill directory's `with`.

**`os.sendfile(out_fd, in_fd, offset, count)` copies up to `count` bytes and returns how many it
copied, 0 at the end.**
- **`offset=None` tells Linux to read from `in_fd`'s position and advance it,** like `read`.
- **The output descriptor's position advances too.** So the parts land one after another.
- **Linux copies at most 2,147,479,552 bytes a call.** The loop repeats until a call returns 0; 1 GiB is
  just a round request.

**`copy_file_range` was rejected.** It would also copy in the kernel, but it fails across filesystems.
`work/copy-across-filesystems.txt` shows it giving `EXDEV` from tmpfs to ext4 on this kernel, where
`sendfile` copied:

```
tmpfs (/tmp) -> ext4 (work/), copy_file_range: OSError errno 18 (Invalid cross-device link)
tmpfs (/tmp) -> ext4 (work/), sendfile: 100,000 bytes
```

The spill directory can be on any filesystem, so `sendfile` it is.

**Record 025 timed this loop at 72.8 ms for 268.8 MB:** 3.7 GB/s, 3% of the job.

```python
    except BaseException:  # Ctrl-C too: leave no partial output
        os.unlink(out)
        raise
    finally:
        os.close(fd)
```

**`except Exception` would miss Ctrl-C.** `KeyboardInterrupt` and `SystemExit` derive from
`BaseException` directly, not from `Exception`. `segments.terminate` turns SIGTERM into `SystemExit`
(explanation 024).

**A bare `raise` re-raises the exception being handled.** The caller sees the original error, and the
partial output is gone.

**`finally` closes the descriptor on both paths.** On failure, `unlink` runs first. Deleting a name
while a descriptor is open is fine on Linux: the inode lives until its last descriptor closes.

**SIGTERM needs a handler that raises.** Python's default SIGTERM action kills the process without
running any of this. A caller can run the job inside `segments.owned()`, which installs one. SIGKILL
runs nothing, so a killed coordinator leaves its `dagrun-spill-*` directory behind. Milestone 5 deals
with crashes.

```python
    peaks = {}
    for _, pid, peak in maps + reduces:  # a worker's peak is the largest it reported
        peaks[pid] = max(peaks.get(pid, 0), peak)
    return {"runs": len(runs), "spilled": sum(size for _, _, size in runs), "peaks": peaks}
```

**These counters are what milestone 3 asks to record:** peak RSS per worker, run count and spilled
bytes.

**`ru_maxrss` is a high-water mark, so a worker's reports only grow.** Its last report is its largest.
But which result is the last depends on the pool's scheduling, so `max` states the intent rather than
relying on that order.

**`maps` and `reduces` are defined here even though they were assigned inside the `with` blocks.**
Python blocks do not make scopes. An exception would have left the function before this point.

## The tests, line by line

```python
def fail(paths, part):  # at module level, so that a task can name it for a worker to look up
    raise OSError(f"no space left for {part}")
```

**A stand-in reduce task that fails as a full disk would.**
- **It must be at module level.** A task pickles its function by name, and pickle refuses a function
  nested in another, or a lambda.
- **The worker finds it by that name.** The worker is a fork of the test process, so the test module is
  already imported there.

```python
    def test_the_job_sorts_every_line_on_workers_and_keeps_no_runs(self):
        out, expected = os.path.join(self.dir, "out"), b"".join(line + b"\n" for line in sorted(self.lines))
        stats = external_sort(self.path, out, 3, budget=100_000)
        self.assertEqual(pathlib.Path(out).read_bytes(), expected)
```

**Three workers sort explanation 039's 200,003 lines.** The output must equal `sorted`'s, with a newline
after every line.

**`Path.read_bytes` opens, reads and closes.** That is also the fix for 039's test, whose
`open(part).read()` left files for the garbage collector to close, with a `ResourceWarning`.

```python
        self.assertEqual(stats["runs"], 3 * 4 * 3)  # per task, a spill for each of its 4 blocks, in 3 ranges
        self.assertGreater(stats["spilled"], len(expected) // 10)  # every line, compressed under tenfold
```

**The run count is exact, because spill points are deterministic.**
- Each task's third of the file is about 467 KB: four 128 KiB blocks.
- A budget of 100,000 bytes spills before every block after the first, and `finish` spills the last.
  That is four spills.
- Each spill sorts lines from all three ranges, so it writes three runs.

**A seeded bug that ran one map task instead of three kept the output right but made 33 runs.** This
assertion caught it.

**The spilled bytes must be at least a tenth of the output.** They were 614,274 of 1,400,004, a ratio of
0.44. Counting runs instead of bytes would give 36.

```python
        self.assertTrue(0 < len(stats["peaks"]) <= 3 and os.getpid() not in stats["peaks"])
        self.assertTrue(all(peak > 10 << 20 for peak in stats["peaks"].values()))
        self.assertRaises(ChildProcessError, os.waitpid, -1, os.WNOHANG)  # every worker was reaped
```

**The peaks come from workers, not from the test process,** and are in bytes.

**`os.waitpid(-1, os.WNOHANG)` asks about any child without waiting.**
- With no children at all, it raises `ChildProcessError` (`ECHILD`).
- A live child would return `(0, 0)` instead.
- An unreaped zombie would be reaped and returned.

So this proves every worker was reaped. A seeded bug that never closed the pool failed here.

```python
        self.assertEqual(sorted(os.listdir(self.dir)), ["input", "out"])  # the spill directory is gone
        self.assertRaises(FileExistsError, external_sort, self.path, out, 3)
        self.assertEqual(pathlib.Path(out).read_bytes(), expected)  # never overwritten
```

**A second job into the same `out` fails at once and leaves the first output intact.**

```python
    def test_a_failed_job_leaves_neither_output_nor_runs(self):
        out, spill = os.path.join(self.dir, "out"), os.path.join(self.dir, "spill")
        os.mkdir(spill)
        for spill_dir, where in ((None, self.dir), (spill, spill)):  # by default, beside out
            with mock.patch("dagrun.sort.reduce_task", fail):  # fails once the map tasks have written runs
                with self.assertRaisesRegex(TaskFailed, re.escape(f"for {where}/dagrun-spill-")):
                    external_sort(self.path, out, 3, budget=100_000, spill_dir=spill_dir)
            self.assertEqual((sorted(os.listdir(self.dir)), os.listdir(spill)), (["input", "spill"], []))
```

**`mock.patch("dagrun.sort.reduce_task", fail)` replaces that module attribute for the `with` block.**

**`external_sort` reads `reduce_task` as a global when it builds the tasks,** so it sends `fail`.
- The workers, forked inside the block, inherit the patched module.
- By then the map tasks have written 36 runs. Cleanup has something real to remove.

**The failure message carries the worker's traceback,** which names the part's path. That reveals where
the spill directory was:
- beside `out` when `spill_dir` is `None`;
- inside `spill` when it is given.

**`re.escape` makes the path's characters literal** in the regular expression. Two seeded bugs failed
here: one that always used `/tmp`, and one that ignored `spill_dir`.

```python
        with mock.patch("dagrun.sort.sample_bounds", side_effect=KeyboardInterrupt):  # as Ctrl-C would
            self.assertRaises(KeyboardInterrupt, external_sort, self.path, out, 3)
        self.assertEqual(sorted(os.listdir(self.dir)), ["input", "spill"])
```

**With `side_effect` set to an exception class, calling the mock raises it.** Here that is a
`KeyboardInterrupt` in the coordinator, as Ctrl-C would cause. The job must still remove `out`. A
seeded bug that caught only `Exception` failed here.

## Seeded bugs

18 bugs were seeded, one at a time, with the whole suite run against each.

| Bug | Caught by |
| --- | --- |
| The spill directory in `/tmp` by default | the failure test's path check |
| `spill_dir` ignored | the failure test's path check |
| `out` opened with `O_TRUNC` instead of `O_EXCL` | the job test: the first output overwritten |
| The pool never closed | the job test: `waitpid` finds children |
| The spill directory kept (`mkdtemp` without the cleanup) | both tests |
| A 64 MiB budget in place of `budget` | the job test: each task spills only at `finish`, so 9 runs, not 36 |
| One partition | the job test: 12 runs |
| One map task | the job test: 33 runs |
| A reduce task given its own and lower partitions' runs | the job test: lines repeated |
| The parts concatenated in reverse | the job test |
| One 64 KiB `sendfile` per part | the job test: the output cut short |
| `except Exception` | the Ctrl-C check |
| `out` kept after a failure | the failure test |
| The coordinator's pid recorded as the peak's | the job test |
| `runs` counting tasks | the job test |
| `spilled` counting runs | the job test |
| **Runs listed in reverse map-task order** | **survived:** equal whole lines are equal bytes, so the order of equal records cannot show |
| **`min` for `max` over a worker's peaks** | **survived:** a worker's reports only grow, so `min` gives its first report. That report already passes 10 MiB |

## How to verify it yourself

```sh
python3 -m unittest tests.test_sort -v
python3 work/job_trace_2485125.py
taskset -c 2-5 python3 -u work/job_probe_2485125.py   # record 025: about 4 minutes
```

## How it fits the project

**Milestone 3 now has its whole pipeline.**

| Piece | Where |
| --- | --- |
| Runs | explanations 035 and 036 |
| Spilling | explanation 037 |
| Merging | explanation 038 |
| Tasks | explanation 039 |
| The job | this commit |

**Record 025 put it at 2.41 s for the 256 MiB log.**
- That matches the same tasks on `multiprocessing`'s pool.
- It is 2.86× faster than the same tasks in one process.
- The map stage is two-thirds of the time.
- Four map tasks at once each run 1.41× slower than one alone, mostly from sharing the L3 cache.

**What comes next:**
1. The next commit checks the budget against the cap, as DESIGN.md asks: "check it at startup against
   the cap minus the worker's baseline".
2. Then milestone 3's check: a 2 GiB log against `gnusort`.

## A question to reason through

1. Swap the nesting of the two `with` statements: the pool outside, the spill directory inside. Which
   failure could then leave a file behind or make the cleanup itself raise? Think about a worker still
   running when another task fails.
2. `sendfile` is called with `offset=None`. What would the output hold if the loop passed `0` instead,
   and why would the loop then never end for a non-empty part?
3. The `try` starts after `os.open`. Suppose it started before. What would happen to an existing file
   named `out`, and why?
