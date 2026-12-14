# Explanation 047: one job runner for the sort and the aggregate

**Commit explained:** `c0b7bf9` "Share the sort job's scaffolding as run_job" (commit 122).
`dagrun/sort.py` changes 17 lines added and 8 removed. No test changed.

## Why it exists

**`external_sort` (explanation 040) held two kinds of code:**

| Kind | What it did |
| --- | --- |
| What makes it a sort | sample range bounds; map tasks that spill sorted lines by range; reduce tasks that merge lines |
| What makes it a job | check the budget against the cap; make the spill directory; claim the output with `O_EXCL`; fork the pool; run the map stage, then the reduce stage; join the parts with `sendfile`; clean up however it ends; collect each worker's peak |

**The aggregate job needs the second kind, with other tasks.** Copying 35 lines would leave two
copies of every cleanup rule to keep in step. So the job half became `run_job`, and `external_sort`
calls it.

## A concrete input, traced

**30,000 lines of 7 bytes, 210,000 in all, sorted by 2 workers with a 100,000-byte budget**
(`work/runjob-trace-c0b7bf9.txt`):

```
bounds: [b'014883'] ; ranges: [(0, 105000), (105000, 210000)]
task: functools.partial(<function map_task at 0x743ae405eb90>, bounds=[b'014883'])
pickled task: 299 bytes; names in it: ['functools', 'partial', 'dagrun.sort', 'map_task', 'bounds']
stats: {'runs': 4, 'spilled': 74021} ; workers: 2 ; sorted: True
```

1. **`external_sort` samples one bound for two partitions,** `b'014883'`, near the median.
2. **It wraps the bound into the map task:** `functools.partial(map_task, bounds=[b'014883'])`.
3. **It calls `run_job(path, out, 2, task, reduce_task, 2, budget=100_000, cap=None, spill_dir=None)`.**
4. **`run_job` sends each worker `(task, (path, start, end, prefix, budget))`.** The task is pickled
   into 299 bytes. The worker unpickles it and calls
   `task(path, 0, 105000, ".../m0", 100000)`, which is
   `map_task(path, 0, 105000, ".../m0", 100000, bounds=[b'014883'])`.
5. **Each map task spills once,** at its end, into both ranges: 4 runs, 74,021 bytes.
   - Its single 105,000-byte block arrives in one `extend` call.
   - `SpillBuffer` spills only between calls, and only when it already holds records.
6. **`run_job` makes `partitions` = 2 part files,** reduces each one's runs, and joins them into `out`.
   The output equals the sorted input.

## The code, line by line

```python
def external_sort(path, out, workers, *, budget=64 << 20, cap=None, spill_dir=None):
    """Sort path's lines into the new file out on forked workers, as LC_ALL=C sort would: each map task
    spills sorted runs past 80% of budget bytes, and each sampled range of lines is one reduce task."""
    bounds = sample_bounds(path, workers)
    return run_job(path, out, workers, functools.partial(map_task, bounds=bounds), reduce_task,
                   len(bounds) + 1, budget=budget, cap=cap, spill_dir=spill_dir)
```

**`functools.partial(f, bounds=b)` makes a callable that calls `f(*args, bounds=b)`.** It stores `f`
and the fixed arguments as attributes.

**Why not `lambda *args: map_task(*args, bounds=bounds)`?** Tasks travel to workers as pickles
(`dagrun/ipc.py`).
- **Pickle saves a function as a reference,** its module and name. The worker looks it up when it
  unpickles.
- **A lambda has no name to look up,** so pickling one raises `PicklingError`.
- **A `partial` pickles as "call `functools.partial` with `dagrun.sort.map_task` and these keyword
  arguments".** The trace's names are exactly those.
- **The bounds travel inside each task,** as they did before.

**`len(bounds) + 1` partitions:** n bounds cut the lines into n + 1 ranges.

**Sampling now happens before the output file is created.**
- **Before this commit,** the output was claimed with `O_EXCL` first, then sampled inside the spill
  directory.
- **Sampling only reads:** 10,000 `pread`s, 13.7–15.6 ms for 100 MiB (record 024).
- **A name already taken is now refused after that read** instead of before it, and nothing is made
  either way.
- **The Ctrl-C test still passes.** A `KeyboardInterrupt` in `sample_bounds` now comes before there
  is an output to delete.

```python
def run_job(path, out, workers, map_task, reduce_task, partitions, *, budget, cap, spill_dir):
    """Run map_task(path, start, end, prefix, budget) on workers ranges of path's lines, then
    reduce_task(paths, part) on each partition's runs, on forked workers, and join the parts into out.
```

**The docstring states the two contracts:**
- **A map task takes a line range,** a prefix for its run names and the budget. It returns its runs
  as `(partition, path, size)`.
- **A reduce task takes its partition's run paths and a part file to create.**

**Parameters after `*` must be named.** A call cannot pass `cap` where `budget` was meant.

**The parameters `map_task` and `reduce_task` shadow the module's functions of those names.** Inside
`run_job` they are whatever the caller passed.

```python
                maps = pool.map([(map_task, (path, start, end, f"{spill}/m{i}", budget))
...
                parts = [f"{spill}/part{p}" for p in range(partitions)]
```

**Only these two lines inside the old body changed:**
- the map task no longer appends `bounds`;
- the number of parts comes from `partitions`.

Everything else is the body explanation 040 walked through:
- the budget check (explanation 041);
- `O_EXCL`;
- `TemporaryDirectory`;
- `contextlib.closing(Pool(...))`;
- runs in (map task, spill) order;
- `sendfile`;
- unlinking on `BaseException`;
- the peaks.

**`run_job` stays in `dagrun/sort.py`.**
- **The tests patch `dagrun.sort.run` and `dagrun.sort.reduce_task`.** `run_job` looks both up in this
  module when it runs, so the patches still reach it.
- **A new module would have moved all 35 lines,** past the 50-line limit, and changed the tests.

## How it was verified

**All 62 tests pass without a change,** which is the point of a refactor.

**Five seeded bugs in the new paths are caught:**
- one partition short;
- `len(bounds)` partitions instead of `len(bounds) + 1`;
- the bounds dropped from the partial;
- a fixed budget instead of the given one;
- the cap not passed on.

## How to verify it yourself

```sh
python3 -m unittest tests.test_sort -v
python3 -c "
import functools, pickle
from dagrun import sort
print(pickle.loads(pickle.dumps(functools.partial(sort.map_task, bounds=[b'x']))))"
```

## How it fits the project

**Milestone 3's aggregate job is `run_job` with two other tasks:**
- a map task that folds pairs into a `CombineBuffer` (explanations 044 and 045);
- a reduce task that writes `fold_runs`' output (explanation 046).

**Milestone 4's planner will compile a DAG into stages.** It will need the same two-stage runner, with
tasks built from fused operators.

## Questions to reason through

1. A `functools.partial` of a function defined inside another function fails to pickle, though a
   partial of `map_task` works. Why?
2. `external_sort` now samples before `run_job` claims the output. Suppose `out` already exists. What
   happens, and what does it cost?
3. Why does `run_job` call the map stage for every range before any reduce task starts? What would a
   reduce task miss if it started early?
