# Explanation 072: `collect` and `write` on forked workers

**Commit explained:** `45b62f0` "Run collect and write on forked workers" (commit 199). It completes
milestone 4.
- **`dagrun/dag.py`:**
  - `Dataset.collect` and `write` run the plan with `run_stages` on workers, in a temporary spill
    directory;
  - `read_csv` keeps one `Row` class per tuple of columns, in `ROWS`, and gives it a way to pickle.
- **`tests/test_dag.py`:**
  - the API tests now run on 4 workers;
  - a new test checks where spills go, that nothing is left behind, and that `write` runs on the
    workers.

## Why it exists

**Until this commit the API ran `run_local`,** the single-process reference.
- **What DESIGN.md says:** "a pipeline stays lazy until `.collect()` or `.write()`, then compiles into a
  DAG of stages. Workers run" them.
- **What the engine has done since explanation 071:** run a plan on workers.
- **What was left:** connecting the API to the engine.

## A concrete input, traced

**Explanation 069's six-row file** (`work/api-trace-45b62f0.txt`):

```
ROWS: [('ts', 'method', 'path', 'status', 'ms')]; the same class for a second read_csv: True
errors.collect():
  run_stages(where=dagrun-spill-8yxluriv, budget=67,108,864, tasks=2, partitions=2, workers=2, cap=None)
  -> [Row(ts='10:00', method='GET', path='/a', status='500', ms='7'), Row(ts='10:02', …), …]
  type dagrun.dag.Row, is ROWS[columns]: True; left in the directory: ['log.csv']
pickle of Row(ts='10:00', method='GET', path='/a', status='500', ms='7'): 108 bytes
    0: \x80 PROTO      5
    2: \x95 FRAME      80
   11: \x8c SHORT_BINUNICODE 'dagrun.dag'
   23: \x8c SHORT_BINUNICODE '_row'
   29: \x93 STACK_GLOBAL
   30: (    MARK
   31: \x8c     SHORT_BINUNICODE 'ts'
   …                                          'method', 'path', 'status'
   57: \x8c     SHORT_BINUNICODE 'ms'
   61: t        TUPLE      (MARK at 30)
   62: (    MARK
   63: \x8c     SHORT_BINUNICODE '10:00'
   …                                          'GET', '/a', '500'
   84: \x8c     SHORT_BINUNICODE '7'
   87: t        TUPLE      (MARK at 62)
   88: \x86 TUPLE2
   89: R    REDUCE
   90: .    STOP
pickle.loads(...) is a Row: True
reference job .write(out):
  run_stages(where=dagrun-spill-qp2q7a9q, budget=67,108,864, tasks=2, partitions=2, workers=2, cap=None)
  errors_by_path.csv: b'/a,3\n/d,2\n'; left: ['errors_by_path.csv', 'log.csv']
```

**Reading it:**
1. **One `Row` class per tuple of columns.** A second `read_csv` with the same columns, even given as a
   list, gets the same class.
2. **`collect`** makes a directory named `dagrun-spill-` and 8 random characters beside `log.csv`. It runs
   `run_stages` there with 2 tasks and 2 partitions on 2 workers, then removes the directory.
3. **The workers send `Row`s back,** and each arrives as the coordinator's own class, `ROWS[columns]`.
4. **The pickle of one `Row`** is a recipe: import `_row` from `dagrun.dag`, build the columns tuple and
   the fields tuple, and call `_row(columns, fields)`.
   - **`REDUCE` is the call.**
   - **The listing is shortened:** `pickletools.optimize` drops the memo operations, so the raw pickle
     is 108 bytes but the listing's frame is 80.
5. **`write`** spills beside its output, writes the two counts as CSV lines, and leaves only the input
   and the output.

## The code, line by line

### `ROWS` and `_row`

```python
ROWS = {}  # read_csv's Row class for each tuple of columns, made once, so workers rebuild rows as this one


def _row(columns, fields):
    """How pickle rebuilds a Row sent by a worker: by its columns, since no module holds its class."""
    return ROWS[columns]._make(fields)
```

**Why a `Row` could not pickle before.**
- `pickle` saves a class by reference, as its module and qualified name: `dagrun.dag.Row`.
- `collections.namedtuple("Row", columns)` makes a new class at run time and sets its `__module__` to
  `dagrun.dag`, but no variable in that module is named `Row`.
- So `pickle` fails: "Can't pickle <class 'dagrun.dag.Row'>: it's not found as dagrun.dag.Row".

**`_row` is a module-level function, so `pickle` can find it by name.**
- Given the columns, it finds the class in `ROWS` and makes the row with `_make`.
- `_make` is namedtuple's constructor from any iterable.

**`ROWS` is filled in the coordinator before the pool forks,** so every worker has the same classes. The
coordinator looks up its own `ROWS` when it unpickles.

### `read_csv`

```python
        columns = tuple(columns)
        if columns not in ROWS:
            ROWS[columns] = collections.namedtuple("Row", columns)
            ROWS[columns].__reduce__ = lambda row: (_row, (row._fields, tuple(row)))
        return cls(Node("read_csv", path=path, row=ROWS[columns]))
```

**`tuple(columns)` makes the key hashable and canonical.** A list of the same names finds the same class.

**`__reduce__` is how an object tells `pickle` to rebuild it.**
- It returns `(callable, args)`, and the unpickler calls `callable(*args)`.
- **Here that is `_row(row._fields, tuple(row))`:** the columns, then the fields as a plain tuple, which
  `pickle` handles natively.
- **Assigning a function to a class attribute makes it a method,** so `row.__reduce__()` passes the row
  as the lambda's `row`.
- **`pickle` uses it because it overrides `object`'s:** `object.__reduce_ex__` checks whether
  `__reduce__` is overridden before doing its own work.

**Two `read_csv`s with the same columns now share a class.** Before, each made its own. Rows of either
compare equal to rows of the other, as before, since namedtuples compare as tuples.

### `collect`

```python
    def collect(self, workers=4, budget=64 << 20, cap=None, spill_dir=None):
        from dagrun.execute import run_stages  # here, since that module imports this one
        if spill_dir is None:
            spill_dir = os.path.dirname(os.path.abspath(
                next(node.args["path"] for node in order(self.node) if node.op == "read_csv")))
        with tempfile.TemporaryDirectory(prefix="dagrun-spill-", dir=spill_dir) as where:
            return run_stages(self.node, where, budget, max(workers, 1), max(workers, 1), workers, cap)
```

**The import is inside the method to break a cycle.**
- `dagrun.execute` imports `fuse` and `stages` from `dagrun.dag` when it is loaded.
- If `dagrun.dag` imported `dagrun.execute` at its top, loading either would find the other half
  initialized, and the `from … import` would fail.
- Inside `collect`, the import runs when `collect` is called, after both modules are loaded. Later calls
  find the module in `sys.modules` and cost a dictionary lookup.

**Spills default to beside the first file the plan reads.**
- `order(self.node)` lists the plan's nodes, parents first (explanation 052).
- `next(...)` takes the first `read_csv`.
- **Why there:** DESIGN.md asks for spills on a real disk. `tempfile`'s default directory, `/tmp`, is a
  RAM-backed tmpfs on this host, and the data's own directory is usually on a disk.
- **Why it is safe:** every plan has a `read_csv`, its only source, so `next` always finds one.

**`tempfile.TemporaryDirectory` makes the directory with `mkdtemp`.**
- `mkdtemp` gives it a random suffix and mode 0700.
- The `with` block removes it with everything in it however the block ends: on return, on an exception,
  or on Ctrl-C.
- The runs inside are removed only after `run_stages` has closed the pool, so no worker is still writing
  them.

**Each stage runs as `workers` tasks over `workers` partitions,** one task per worker per stage, as
DESIGN.md's flow has it.
- `max(workers, 1)` keeps one task and one partition when `workers` is 0.
- `workers=0` runs everything in this process, with no pickling, as explanation 071 described.

### `write`

```python
        records = self.collect(workers, budget, cap, os.path.dirname(os.path.abspath(path)))
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(records)
```

**`write` collects the records into this process, then writes them as before** (explanation 056).
- It spills beside its output, as `sort.py`'s `run_job` does (explanation 047).
- **Next:** DESIGN.md's sort tasks would instead write part files that are joined in order, so the
  records need not pass through the coordinator.

## What it costs

**Record 055, on the 64 MiB file with 4 workers:**
- **`write`** of the reference job takes 361.98–370.54 ms, the same as `run_stages` called directly.
- **Collecting the 399,678 error rows as `Row`s** takes 1,270.33–1,289.82 ms: twice the same rows as
  tuples, and 1.6 times one process.

**Why the `Row`s are slow:**
- The listing above shows the `REDUCE` that each `Row` carries.
- **Pickling:** each row calls the `__reduce__` lambda.
- **Unpickling:** each row calls `_row`, which hashes the columns tuple and calls `_make`.
- **That is 146 ms more in each worker and 435 ms more in the coordinator,** whose unpickling is serial.

**The next commit sends a last stage's `Row`s as columns and plain tuples.**

## The tests

**`test_read_filter_map_and_sort_by_give_what_plain_python_gives` now:**
- **Collects on 4 workers.** The filter appends to `calls` in each worker's copy of the list, so
  `calls` stays empty here.
- **Collects again with `workers=0`,** where the filter runs in this process, so `calls` counts each of
  the 200 rows once.
- **Checks the `Row` a worker sent** is `rows.node.args["row"]`, the coordinator's class, by identity.

**`test_collect_and_write_run_on_workers_and_spill_beside_the_data_leaving_nothing_there`:**
- **Where spills go:** a map run in this process lists the data's directory while the job runs and sees
  a `dagrun-spill-` directory there.
- **That `write` runs on workers:** a job keyed by the pid of the process that ran each map task, grouped
  and written, gives 4 pids, none of them the test's own.
- **That nothing is left:** the group spills runs, and afterwards the directory holds only the input and
  `pids.csv`.

**Eight seeded bugs, all caught:**
- `collect` in this process;
- one task;
- spills in `/tmp`;
- the spill directory left behind;
- `Row`s with no `__reduce__`;
- `_row` making a new class;
- `write` running `run_local`;
- `Row`s rebuilt as plain tuples.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-45b62f0 python3 work/api_trace_45b62f0.py        # the trace above
python3 -c "
import collections, pickle
R = collections.namedtuple('Row', 'a b')                         # no global is named Row
try: pickle.dumps(R(1, 2))
except pickle.PicklingError as e: print(e)"                    # it's not found as __main__.Row
```

## How it fits the project

**Milestone 4 is done.** The lazy API builds a plan, cuts it into stages, runs each stage's tasks on
forked, capped workers after its parents, and matches the single-process reference.

**Next:**
- **The `Row`s fix** above.
- **Milestone 5:** lineage, so that a killed worker's lost partitions rerun.

## Questions to reason through

1. A plan reads two files in different directories and joins them. Where do its spills go, and what
   would make a better default?
2. `ROWS` keys a class by its columns alone. Two files with the same columns but different meanings
   share one `Row` class. Can that ever change a result?
3. Why must the coordinator fill `ROWS` before the pool forks? What would happen if a worker's plan made
   a `Row` class the coordinator had never seen?
