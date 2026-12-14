# Explanation 039: the external sort's tasks

**Commit explained:** `ef75910` "Add the external sort's tasks" (commit 101). It adds `dagrun/sort.py`,
50 lines, and `tests/test_sort.py`, two tests.

## What it is for

**Milestone 3's check is a sort.** "Sort a 1–2 GiB file with four workers capped at 128 MiB. The
output equals `LC_ALL=C gnusort` byte for byte."

**DESIGN.md's steps 5 and 6 describe how a range shuffle does it:**
- sample the sort keys;
- pick range boundaries from the sample;
- give each sort task one key range;
- concatenate the parts in order.

**This commit adds the pieces that run inside workers, and the sampling:**

| Function | What it does |
| --- | --- |
| `sample_bounds` | picks the range bounds from a seeded sample of the input's lines |
| `map_task` | reads one byte range, splits it into lines and spills them with `SpillBuffer` (explanation 037) |
| `reduce_task` | merges one partition's runs into a part file with `merge_runs` and `write_lines` (explanation 038) |
| `run` | the handler a worker will call: it runs a `(function, args)` task and reports the worker's pid and peak RSS |

The next commit adds the job that forks the workers and hands them these tasks.

## A concrete input, traced

`work/sort_tasks_trace_ef75910.py` writes eight lines, one of them empty and the last without a newline
(`work/sort-tasks-trace-ef75910.txt`):

```
input: 39 bytes, b'pear\napple\nfig\n\nkiwi\nbanana\ncherry\ndate'
  offset 20: chunk b'\nbanana\ncherry\ndate' -> start 1, end 7: b'banana'
  offset  9: chunk b'e\nfig\n\nkiwi\nbanana\ncherry\ndate' -> start 2, end 5: b'fig'
  offset 25: chunk b'na\ncherry\ndate' -> start 3, end 9: b'cherry'
  offset  3: chunk b'r\napple\nfig\n\nkiwi\nbanana\ncherry\ndate' -> start 2, end 7: b'apple'
sample_bounds(path, 2): [b'cherry'] | (path, 3): [b'banana', b'cherry']
ranges: [(0, 21), (21, 39)] [b'pear\napple\nfig\n\nkiwi\n', b'banana\ncherry\ndate']
map task 0: blocks [b'pear\napple\nfig\n\nkiwi\n']
  -> runs [(0, 'm0-0', [b'', b'apple']), (1, 'm0-1', [b'fig', b'kiwi', b'pear'])]; pid is this process: True; peak RSS 14,684,160 bytes
map task 1: blocks [b'banana\ncherry\ndate']
  -> runs [(0, 'm1-0', [b'banana']), (1, 'm1-1', [b'cherry', b'date'])]; pid is this process: True; peak RSS 14,684,160 bytes
reduce task 0: 14 bytes, b'\napple\nbanana\n'
reduce task 1: 26 bytes, b'cherry\ndate\nfig\nkiwi\npear\n'
parts joined: b'\napple\nbanana\ncherry\ndate\nfig\nkiwi\npear\n'
```

### Sampling

1. **`random.Random(7)` draws offsets 20, 9, 25 and 3 first.** The trace repeats `sample_bounds`' steps
   by hand for those four.
2. **At offset 20, the 4 KiB read returns the file's last 19 bytes.**
   - The first newline is at index 0, so the first whole line starts at index 1.
   - It ends at the next newline, index 7: `banana`.
3. **At offset 3, the read starts inside `pear`,** and the first whole line after it is `apple`.
4. **`sample_bounds(path, 2)` takes 10,000 such samples, sorts them and returns the median, `cherry`.**
   With three partitions it returns the two tertiles, `banana` and `cherry`.

**Two lines can never be sampled:**
- `pear`, since no newline comes before it;
- `date`, since no newline ends it.

**Every other line is sampled about in proportion to the length of the line before it,** because that
is how many offsets lead to it. For choosing bounds this bias does not matter; the bounds only have
to cut the lines into similar shares.

### The map tasks

**`split_ranges(path, 2)` cuts the file at the first line start at or after its middle**
(explanation 001). The middle is byte 19, inside `kiwi`, so the cut is at byte 21.

**Map task 0's one block is `pear\napple\nfig\n\nkiwi\n`.**
1. `split(b"\n")` gives `[pear, apple, fig, b"", kiwi, b""]`.
2. The last item is empty because the block ends with a newline, so it is dropped. The empty line in
   the middle stays: it is a real line.
3. `finish` sorts `[b"", apple, fig, kiwi, pear]` and cuts it at `cherry`.
4. Partition 0 gets `[b"", apple]`; partition 1 gets `[fig, kiwi, pear]`.

**Map task 1's block ends with `date`, which has no newline.** The split's last item is `date`, not
empty, so it stays. The task writes `[banana]` for partition 0 and `[cherry, date]` for partition 1.

### The reduce tasks

**Reduce task 0 merges `[b"", apple]` with `[banana]`:** 14 bytes. **Reduce task 1 merges the other
two runs:** 26 bytes.

**Joined, the parts are every line in byte order, each followed by a newline.** `LC_ALL=C gnusort`
gives the same bytes for this input, including a newline after `date`:

```sh
$ printf 'pear\napple\nfig\n\nkiwi\nbanana\ncherry\ndate' | LC_ALL=C gnusort | python3 -c "import sys; print(repr(sys.stdin.buffer.read()))"
b'\napple\nbanana\ncherry\ndate\nfig\nkiwi\npear\n'
```

## The module, line by line

```python
SAMPLE = 4096  # bytes read at each sampled offset, enough to hold the line that starts after it
```

**4 KiB is one page.** A sampled line must start and end inside it.
- **Log lines are about 48 bytes,** so nearly every sample finds one.
- **A line longer than about 4 KiB is never sampled.** That only makes the bounds a little less even.

```python
def sample_bounds(path, partitions, samples=10_000, seed=7):
    """Return partitions - 1 sampled lines that cut path's lines into ranges of about equal count."""
    rng, lines = random.Random(seed), []
```

**`random.Random(seed)` is a generator object of its own,** a Mersenne Twister seeded with 7.
- It draws the same offsets in every run.
- The module-level functions such as `random.randrange` share one hidden generator that any other
  code may also draw from.

**Fixed offsets give fixed bounds, so the same input always goes to the same partitions.** That is
DESIGN.md's "Partition deterministically" for range shuffles. A rerun attempt then writes runs with
the same records.

```python
    fd = os.open(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        for _ in range(samples if size else 0):
            chunk = os.pread(fd, SAMPLE, rng.randrange(size))
```

**`os.pread(fd, n, offset)` reads at an offset without moving the descriptor's position,** and without
Python's buffering.
- A buffered file would read 128 KiB to return 4 KiB.
- `seek` and `read` would take two calls.

**perf/000 measured a 4 KiB `pread` of a cached file at 0.433 µs.**

**`range(samples if size else 0)`: an empty file is sampled zero times.** `rng.randrange(0)` would
raise `ValueError`.

```python
            start = chunk.find(b"\n") + 1  # the first line that starts inside the chunk
            end = chunk.find(b"\n", start)
            if end >= 0:  # that line ends inside the chunk too; with no newline at all, both finds fail
                lines.append(chunk[start:end])
```

**`find` returns -1 when there is no newline.**
- **With no newline in the chunk,** `start` is 0 and the second `find` fails too. The test `end >= 0`
  covers both cases.
- **An earlier version also tested `start`.** A seeded bug that removed that test survived: it could
  never change the result. So the test was deleted before the commit.

```python
    finally:
        os.close(fd)
    lines.sort()
    return [lines[len(lines) * p // partitions] for p in range(1, partitions)] if lines else []
```

**The bounds are the sorted sample's quantiles.** For 4 partitions and 10,000 samples, they are the
lines at indices 2,500, 5,000 and 7,500.
- Record 024 found that bounds sampled from the 256 MiB log cut 100 MiB of it into parts within 3.5% of
  their mean.
- **The test checks that each bound is within 2.5% of the true quartile, and is a whole input line.**

**With no lines sampled, there are no bounds,** and `SpillBuffer` writes everything to partition 0.

```python
def map_task(path, start, end, prefix, budget, bounds):
    """Spill the lines of bytes [start, end) of path as sorted runs, and return the runs."""
    buffer = SpillBuffer(prefix, budget, bounds)
    for block in read_blocks(path, start, end):
        lines = block.split(b"\n")
        if not lines[-1]:  # the block's last newline ends its last line rather than starting another
            lines.pop()
        buffer.extend(lines)
    return buffer.finish()
```

**`read_blocks` yields blocks of about 128 KiB that end with a newline,** except possibly the file's
last (explanation 003).

**`block.split(b"\n")` makes the lines in C, without their newlines.** Each line becomes a new `bytes`
object, which is why the buffer charges `OVERHEAD` for it.

**Sorting lines without their newlines matches `LC_ALL=C sort`.**
- **`sort` compares the lines themselves:** bytes first, then the shorter line first.
- **Keeping the newlines would put `b"abc\t\n"` before `b"abc\n"`,** because a tab, 0x09, is less than a
  newline, 0x0A. `sort` puts `abc` first.

**The `if` drops only the empty item that follows a final newline.** A block's own empty lines stay,
and so does a last line without a newline.

**Each block becomes one `extend`.**
- So the buffer can spill only between blocks, every 128 KiB of input at most.
- The first version of the test assumed more: it used 120 KB of input, one block per task, and expected
  several spills per task. It failed, and the test now uses 1.4 MB, about four blocks per task.

```python
def reduce_task(paths, out):
    """Merge the sorted runs at paths into a new part file out, and return its size."""
    return write_lines(out, merge_runs(paths))
```

**One partition's runs, from every map task, merged into one part.**

**The coordinator will pass the paths in map-task order, then spill order.** Equal lines then come out
in that order (explanation 038). For whole lines that cannot be seen, since equal lines are the same
bytes.

```python
def run(task):
    """Call a (function, args) task, returning its result with this worker's pid and peak RSS in bytes."""
    function, args = task
    return function(*args), os.getpid(), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
```

**One handler serves both stages.** The pool's workers all run one handler (explanation 009), and a task
carries its own function.

**Functions pickle by reference.** `dagrun/ipc.py`'s `send` pickles the tuple (explanation 004), and
pickle stores
`map_task` as its module and name, `dagrun.sort.map_task`. The worker's unpickling looks that name up,
so only module-level functions can be tasks.

**`resource.getrusage(resource.RUSAGE_SELF).ru_maxrss`** is the process's peak resident set size. On
Linux it is in KiB, hence `* 1024`; the test checks for more than 10 MiB, which a KiB value would miss.

**A forked worker's peak starts from its own pages, not its parent's.** `work/maxrss-fork-check.txt`:

```
parent: ru_maxrss 214,808 KiB, VmHWM 214,808 KiB, VmRSS 10,340 KiB
child:  ru_maxrss 5,712 KiB, VmHWM 7,560 KiB, VmRSS 7,924 KiB
```

- **The parent touched 200 MiB and freed it before forking.** The child reports its own 5.6 MiB.
- **The kernel updates the high-water mark lazily,** so it can trail the current RSS, as here by
  364 KiB.

**The pid says which worker ran the task,** so the job can report the peak of each worker: the largest
value among its tasks.

## The tests, line by line

```python
    def setUp(self):
        ...
        self.lines = [b"%06d" % (i * 7919 % 200_000) for i in range(200_000)] + [b"", b"", b"zz"]
        ...
            f.write(b"\n".join(self.lines))  # the last line, b"zz", has no newline
```

**The input:**
- 200,000 distinct six-digit lines, shuffled. 7919 is prime and shares no factor with 200,000, so
  `i * 7919 % 200_000` takes every value once.
- Two empty lines.
- A last line, `zz`, without a newline.

It is 1,400,004 bytes, in a temporary directory removed even if the test fails.

```python
    def test_sampled_bounds_cut_the_lines_into_ranges_of_about_equal_count(self):
        bounds = sample_bounds(self.path, 4)
        self.assertEqual(bounds, sorted(bounds))
        self.assertLessEqual(set(bounds), set(self.lines))  # whole lines, never pieces of one
        for bound, expected in zip(bounds, (b"050000", b"100000", b"150000")):
            self.assertLess(abs(int(bound) - int(expected)), 5_000)  # within 2.5% of the 200,000 lines
```

**The bounds must be sorted, must be whole lines, and must lie near the true quartiles.**
- They came out as 048670, 099406 and 150844.
- `<=` between sets asks whether one is a subset of the other.
- **The tolerance.** With 10,000 samples, a quartile's standard error is about 0.4% of the lines, so
  2.5% is about six standard errors. The seed is fixed anyway, so the result does not vary.

```python
        self.assertEqual(sample_bounds(self.path, 4), bounds)  # the same seed samples the same lines
        self.assertEqual(sample_bounds(self.path, 1), [])
        open(os.path.join(self.dir, "empty"), "wb").close()
        self.assertEqual(sample_bounds(os.path.join(self.dir, "empty"), 4), [])
```

**The remaining checks:**
- a second call gives the same bounds;
- one partition needs no bounds;
- an empty file gives none.

```python
    def test_map_and_reduce_tasks_sort_every_line_by_range(self):
        bounds = [b"050000", b"100000", b"150000"]
        runs = []
        for i, (start, end) in enumerate(split_ranges(self.path, 3)):
            result, pid, peak = run((map_task, (self.path, start, end, f"{self.dir}/m{i}", 100_000, bounds)))
            runs += result
            self.assertEqual(pid, os.getpid())
            self.assertGreater(peak, 10 << 20)  # bytes, though getrusage reports KiB
        self.assertGreater(len(runs), 3 * 4)  # each task reads four 128 KiB blocks, each past the budget
```

**Three map tasks run through `run`, in this process.**
- **The budget is 100,000 bytes, a limit of 80,000.** Every 128 KiB block of six-byte lines costs far
  more: about 18,700 lines × 62 bytes.
- **So every `extend` after the first spills the block before it.** Each task spills four times into
  four partitions, 48 runs in all; the test asks for more than one spill per task.

```python
        parts = [os.path.join(self.dir, f"part{p}") for p in range(4)]
        for p, part in enumerate(parts):
            reduce_task([path for q, path, _ in runs if q == p], part)
        output = b"".join(open(part, "rb").read() for part in parts)
        self.assertEqual(output, b"".join(line + b"\n" for line in sorted(self.lines)))
```

**Four reduce tasks merge each partition's 12 runs.**

**The parts, joined, must equal `sorted` of the lines, each with a newline.**
- The two empty lines come first, and `zz` last.
- So every newline rule above is checked: a block's final newline, empty lines, and a last line without
  a newline.

## Seeded bugs

| Bug | Caught by |
| --- | --- |
| The newline kept at the start of each sample | the bounds test: not whole lines |
| The samples left unsorted | the bounds test |
| An unseeded generator | the bounds test: two calls differ |
| One bound too many, starting at the smallest sample | the bounds test |
| Each block's final empty item kept | the tasks test: an extra empty line per block |
| Every block's last item dropped | the tasks test: `zz` lost |
| The peak reported in KiB | the tasks test |
| The parent's pid reported | the tasks test |
| A reduce task concatenating its runs instead of merging them | the tasks test |

All nine are caught. A tenth removed the `start` test in `sample_bounds` and survived, because that test
could never change the result. It was deleted.

## How to verify it yourself

```sh
python3 -m unittest tests.test_sort -v
python3 work/sort_tasks_trace_ef75910.py
taskset -c 3 python3 work/sort_tasks_probe_ef75910.py
```

## How it fits the project

**Record 024 timed the tasks on the 256 MiB log, in one process:**
- `sample_bounds` takes 14–16 ms;
- one map task spills the first 100 MiB in 1.74 s, 1.008–1.018× the same work written by hand;
- the four reduce tasks merge it in 0.73 s.

**The next commit is the job:**
- fork four workers, capped at 128 MiB;
- run every map task, then every reduce task;
- concatenate the parts;
- delete the spill directory whatever happens.

## A question to reason through

1. Two attempts of map task 3 run on different workers, minutes apart. Why do they write runs with the
   same lines in the same partitions? Name the two seeds of that sameness, one in `sample_bounds` and
   one in `SpillBuffer`.
2. A file's lines are all 10 KiB long. What does `sample_bounds` return for it, and what does the sort
   then do with four reduce tasks?
3. Suppose `map_task` kept each line's newline instead of splitting it off. Find two lines whose order
   would then differ from `LC_ALL=C sort`'s.
