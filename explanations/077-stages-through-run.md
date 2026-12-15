# Explanation 077: `run_stages` through `Run`, with a log of attempts

**Commit explained:** `fd34186` "Run pooled plans through Run and log each attempt" (commit 214).
- **`dagrun/execute.py`:** `run_stages` hands a plan with workers to `lineage.Run` and passes on a `log`.
- **`dagrun/lineage.py`:** `Run` appends a row to that log per committed attempt.
- **`tests/test_lineage.py`:** a 10-second watchdog, and a join test of overlap and ordering.
- **`tests/test_execute.py`:** checks the log's worker pids.

## Why it exists

Commit 211 built `Run` beside the executor (explanation 076). This commit puts it behind `run_stages`, so
`collect`, `write` and every test with workers now run through it. What a dead worker costs will
therefore be recovered for every job, not only for tests that call `Run` directly.

DESIGN.md's flow step 8 asks for a task log: "Every attempt appends its stage, partition, worker, start
and end times, outcome…". This commit starts it with committed attempts. The coming commits add the
other outcomes: lost when a worker dies, and lost to a backup.

## A concrete input, traced

`work/log_trace_fd34186.py` runs the new test's join through `run_stages`, with 2 workers and a log:
- **The data:** the 26 rows `k{i % 13},{i}` with `i < 26`.
- **The left side:** maps through `slow_first`, which sleeps 0.3 s on row 0.
- **The right side:** maps each row to `(key, -value)`.
- **The plan:** stage 0 (left), stage 1 (right), stage 2 (the join, 4 partitions).

The log, with times in ms from the first start (`work/log-trace-fd34186.txt`):

```
52 records, as run_local's: True
  stage 0 task 1 attempt  1 on w0:     0.0 ->     0.9 ms committed
  stage 0 task 2 attempt  2 on w0:     0.9 ->     1.5 ms committed
  stage 1 task 0 attempt  3 on w0:     1.6 ->     2.6 ms committed
  stage 1 task 1 attempt  4 on w0:     2.7 ->     3.2 ms committed
  stage 1 task 2 attempt  5 on w0:     3.2 ->     3.6 ms committed
  stage 0 task 0 attempt  0 on w1:     0.0 ->   301.8 ms committed
  stage 2 task 0 attempt  6 on w1:   301.9 ->   302.2 ms committed
  stage 2 task 1 attempt  7 on w0:   301.9 ->   302.3 ms committed
  stage 2 task 2 attempt  8 on w1:   302.2 ->   302.4 ms committed
  stage 2 task 3 attempt  9 on w0:   302.3 ->   302.5 ms committed
```

What happened:
- **At 0 ms** `ready()` yields stage 0's three tasks, then stage 1's (no parents either). The two idle
  workers take tasks 0 and 1 of stage 0.
- **Task 0 reads row 0 and sleeps.** It holds w1 for 301.8 ms.
- **w0 runs everything else that is ready:** stage 0's task 2, then all three of stage 1's tasks, by
  3.6 ms. Under one `map` per stage, stage 1 would have waited for the sleeping task, until 301.8 ms.
- **Stage 2 is not ready until both parents are complete.** Its first two tasks start at 301.9 ms, 0.1 ms
  after the last parent's commit.
- **The rows are in commit order,** not dispatch order. They are appended when an answer is committed, so
  the sleeping attempt 0 appears after attempts 1–5.

## The code, line by line

### `run_stages` (`dagrun/execute.py:82-96`)

```python
if workers:
    from dagrun.lineage import Run  # here, since that module imports this one
    with contextlib.closing(Pool(functools.partial(work, plan, pack=True), workers, cap)) as pool:
        return Run(plan, where, budget, tasks, partitions, pool, log).records()  # closed on failure too
for number, stage in enumerate(plan):
    inputs = task_inputs(stage, results, tasks, partitions)
    results[stage] = [work(plan, (number, task, f"{where}/s{number}t{t}", budget, partitions))
                      for t, task in enumerate(inputs)]
return [record for records in results[stage] for record in records]
```

- **The import is inside the function.**
  - `lineage.py` imports `task_inputs` and `unpack` from `execute.py`. If `execute.py` also imported
    `lineage` at its top, the first of the two modules to be imported would start the other while
    itself only half defined.
  - Importing at call time, when both modules are complete, breaks the cycle. Python caches the module in
    `sys.modules`, so later calls find it with a dictionary lookup.
- **`contextlib.closing(pool)`** makes a context manager that calls `pool.close()` on leaving the block,
  whether by `return` or by exception.
  - `close()` closes every socket and reaps every worker (explanation 009). A `TaskFailed` from
    `records()` therefore still leaves no worker behind, as the `try`/`finally` did before.
- **The in-process path is the old loop minus the pool.** It calls `work` itself. Its results are never
  packed, since only workers pack, so the return no longer needs `unpack`.

### The log in `Run` (`dagrun/lineage.py:16-19, 32, 47, 53-54`)

- **`log=None` and `[] if log is None else log`.** The caller may pass its own list, and `Run` appends to
  that very object. That is how `run_stages`'s caller sees the rows after `records()` returns.
  - The default is `None` rather than `[]` because a default value is made once, when `def` runs. Every
    `Run` without a log would otherwise share one list.
- **`self.running[sock] = stage, t, attempt, time.monotonic()`.** The start is taken at dispatch, on the
  coordinator's clock.
  - `time.monotonic()` never goes backwards, even when the wall clock is changed, so differences between
    its readings are true intervals.
- **`busy = {(stage, t) for stage, t, *_ in self.running.values()}`.** `running`'s values now have four
  fields, so `ready()` collects the `(stage, task)` pairs once per pass.
  - `*_` takes the rest of each tuple.
  - A set makes each later test a hash lookup.
- **At commit,** `pid, end = self.pool.workers[sock][0], time.monotonic()`, then one row:
  `(stage number, task, attempt, pid, start, end, "committed")`.
  - The pid is read while that worker is still in `pool.workers`, since it has just answered.

## What it costs

Record 060 ran `run_stages` before and after, three processes each, at 94–95 °C. Divided by the practical
measured in the same process and rounds, the reference job is 1.639–1.689 against 1.640–1.691 before, and
the join 2.029–2.069 against 2.017–2.073. So it costs nothing measurable. Each log row is two clock reads,
a tuple and an append.

## The tests

- **`test_a_stage_starts_once_its_parents_have_committed_while_other_stages_run`**
  (`tests/test_lineage.py`) is the traced join.
  - The records must equal `run_local`'s, compared sorted.
  - Some stage-0 attempt and some stage-1 attempt must overlap in time.
  - The earliest stage-2 start must come after the latest end in stages 0 and 1.
  - A seeded bug that handed out only the first incomplete stage's tasks, a barrier between stages, fails
    the overlap.
- **`test_a_stage_s_tasks_run_on_every_forked_worker_and_not_in_this_process`** (`tests/test_execute.py`)
  now passes a log.
  - Its pids must be exactly the pids the tasks returned, with one row for each of tasks 0, 1 and 2.
  - That caught a `run_stages` that dropped `log`, and a `Run` that logged its own pid.
- **The watchdog:** `setUp` arms `signal.setitimer(ITIMER_REAL, 10, 10)` with a handler that raises
  `TimeoutError`.
  - A test whose run hangs in `answers()` is interrupted. The exception unwinds the test, and the cleanup
    closes the pool.
  - Interval timers are not inherited across `fork`, so the workers are never interrupted.

Six bugs were seeded, and all are caught: the dropped log, the barrier, `busy` ignored, a start of 0.0,
the coordinator's pid logged, and no row appended.

## How to verify it yourself

- **Run the tests:** `python3 -m unittest tests.test_lineage tests.test_execute -v`. Then
  `python3 -m unittest discover -s tests` should run 105 tests.
- **Reproduce the log:** `CODE=work/code-fd34186 python3 work/log_trace_fd34186.py`. Change the sleep to
  0 and watch the two parent stages interleave over both workers.

## How it fits the project

- **Explanation 076:** `Run`.
- **Explanation 071:** the pooled `run_stages` it replaces.
- **Explanation 072:** `collect` and `write`, which call `run_stages` and so now run through `Run`.

Next, a death answer stops failing the run:
- `Run` deletes the spill files of every task the dead worker had committed, and drops them from `done`;
- it logs those attempts and the one that was running as lost;
- `ready()` then reruns only the lost tasks whose stage still has an incomplete child.

## Questions to reason through

1. Suppose the slow task had been in stage 1 instead of stage 0. Which attempts would w0 have run during
   the sleep, and when would stage 2 have started?
2. The log's times are the coordinator's dispatch and commit times, not the worker's. How much can they
   differ from the time the worker really spent, and which of the measurements in record 054 tells you?
