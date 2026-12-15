# Explanation 071: running a plan's stages on forked workers

**Commit explained:** `4028ff7` "Run each stage's tasks on forked workers" (commit 196).
- **`dagrun/execute.py`** adds `work`, a worker's handler. `run_stages` gains `workers` and `cap`, which
  fork a `Pool` for the job.
- **`tests/test_execute.py`:**
  - every job of `run_both` also runs on 2 workers;
  - one test checks which processes run the tasks;
  - another checks that a failed task, or one past its cap, stops the job and leaves no worker behind.

## Why it exists

**Until now `run_stages` ran every task in the coordinator, one at a time.** The engine exists to run them
in parallel on forked workers, each with a memory cap.

**The pool from milestone 1 already does that for any handler:** `Pool(handler, n, cap)` (explanation
009). This commit makes a stage's task something a worker can run.

## A concrete input, traced

**Explanation 069's six-row job on 2 workers, with 2 tasks and 2 partitions.** It filters the errors, maps
them to `(path, ms)`, groups by path and folds with `operator.sub`.

**The trace wraps three functions** (`work/pool-trace-4028ff7.txt`):
- the scheduler's `send`, to print each message the coordinator sends and its pickled size;
- `execute.run_task`, wrapped before the pool forks, so the workers print their pids;
- `Pool.map`, to print each stage's results.

```
coordinator pid 2605954
  send (0, (0, (0, 57), 's0t0', 1048576, 2)): 138 bytes pickled
  send (1, (0, (57, 114), 's0t1', 1048576, 2)): 138 bytes pickled
    pid 2605958 runs s0t0
    pid 2605957 runs s0t1
  results: [([(0, 's0t0-0', 35)], []), ([(0, 's0t1-0', 32), (1, 's0t1-1', 35)], [])]
  send (0, (1, ['s0t0-0', 's0t1-0'], 's1t0', 1048576, 2)): 348 bytes pickled
  send (1, (1, ['s0t1-1'], 's1t1', 1048576, 2)): 241 bytes pickled
    pid 2605958 runs s1t0
    pid 2605957 runs s1t1
  results: [[('/a', 0)], [('/d', 5)]]
run_stages -> [('/a', 0), ('/d', 5)]
run_local  -> [('/a', 0), ('/d', 5)]
  send (0, (0, (0, 57), 's0t0', 1048576, 2)): 138 bytes pickled
  send (1, (0, (57, 114), 's0t1', 1048576, 2)): 138 bytes pickled
    pid 2605960 runs s0t0
    pid 2605959 runs s0t1
TaskFailed: task 1 failed: ... ZeroDivisionError: division by zero
waitpid: ChildProcessError, no child left
```

**Reading it:**
1. **One pool serves the whole job.** The coordinator forks workers 2605957 and 2605958 once, and both
   stages use them.
2. **A message is `(task id, task)`,** and a task is `(stage number, input, prefix, budget, partitions)`.
   - A map task's input is its byte range; a reduce task's is its partition's run paths.
   - Paths are printed as file names, but the message carries them in full, which is why one with two
     paths pickles to 348 bytes.
3. **Task 0 goes to the worker forked last.** `Pool.map` hands out idle workers with `idle.pop()`, which
   takes the end of the list.
4. **Results come back in task order** whichever worker finishes first, so they equal the in-process
   run's.
5. **The second job fails.**
   - Its map divides by `ms - 9`, and the row with `ms` 9 is in task 1.
   - Task 1's worker sends back the traceback, and `Pool.map` raises `TaskFailed`.
   - `run_stages` closes the pool before the exception leaves it, so no child is left to wait for.

**The trace's messages are its own text, cut short:** `str(failed)` holds the worker's whole traceback.

## The code, line by line

### `work`

```python
def work(plan, task):
    number, given, prefix, budget, partitions = task
    return run_task(plan[number], given, prefix, budget, partitions)
```

**A task cannot carry its stage.**
- A stage holds the job's functions, here lambdas.
- `pickle` stores a function as a reference: its module and qualified name, which the receiver imports.
- A lambda has no name it can be imported by:

  ```
  >>> pickle.dumps(lambda r: r.path)
  PicklingError: Can't pickle <function <lambda> at 0x…>: it's not found as __main__.<lambda>
  ```

**So the stage travels in the fork instead.**
- `os.fork()` gives the child a copy of the parent's memory, shared copy-on-write until either side writes
  (explanation 007).
- The plan built before the fork is in every worker, at the same index in the same list.
- A task names its stage by its number, an int that pickles in a few bytes.

**Unpacking `task` into five names** checks its shape: a tuple of any other length raises `ValueError`.

### `run_stages`

```python
    plan, results = stages(sink), {}
    handler = functools.partial(work, plan)
    pool = Pool(handler, workers, cap) if workers else None  # forked now, so each worker has the plan
```

**`functools.partial(work, plan)` is a callable that remembers `plan`:** `handler(task)` calls
`work(plan, task)`.
- The pool calls its handler with one argument, the task (explanation 009).
- The in-process path calls the same handler, so both run the same code. The pool adds only pickling and
  the sockets.

**The pool forks here, once, before the first stage runs.**
- The plan is complete by then, since `stages(sink)` built it on the line above.
- One pool serves every stage. A pool per stage would fork again for nothing, about 1.5 ms each time for
  4 workers (record 054).

**`workers=0` keeps the old behaviour:** no pool, and every task runs here.

```python
    try:
        for number, stage in enumerate(plan):
            inputs = task_inputs(stage, results, tasks, partitions)
            given = [(number, task, f"{where}/s{number}t{t}", budget, partitions)
                     for t, task in enumerate(inputs)]
            results[stage] = pool.map(given) if pool else list(map(handler, given))
    finally:
        if pool:  # a failed task too: each worker sees its socket close, exits and is reaped
            pool.close()
    return [record for records in results[stage] for record in records]
```

**`given` lists the stage's task messages.**

**`pool.map(given)` runs them on the workers and blocks until all have answered.** That is the barrier
DESIGN.md asks for: a stage starts only after its parents have finished.
- `Pool.map` returns the results in task order.
- On the first failure it raises `TaskFailed` with the worker's traceback.

**The in-process branch** maps the same handler over the same messages.

**`finally` runs however the `try` block ends:** normally, with `TaskFailed`, or with a
`KeyboardInterrupt` from Ctrl-C.

**`pool.close()` closes the coordinator's end of every socket pair, then reaps each worker with
`waitpid`.**
- **An idle worker** is blocked in `recv`. It gets end of file and returns from `serve`, which ends in
  `os._exit(0)`.
- **A busy worker** finishes its task, then its `send` fails with `BrokenPipeError`, since nobody holds the
  other end. `serve`'s handler tries to report that and fails the same way, so the worker leaves through
  `os._exit(1)`.
- **CPython ignores SIGPIPE,** so the write fails with an error instead of killing the process.
- **Either way `waitpid` collects its exit status,** so no zombie is left.

**`if pool:` is false only for `None`.** `Pool` defines neither `__bool__` nor `__len__`, so a pool is
always true.

### `cap`

**`cap` is the pool's own `cap`: each worker calls `setrlimit(RLIMIT_AS, (cap, cap))` after the fork**
(explanation 021).
- The limit counts the address space a worker inherits, so a useful cap is the coordinator's `vm_size()`
  plus what a task may add.
- An allocation past it raises `MemoryError` in the worker, which comes back as `TaskFailed`.

## What must pickle now

**With workers, each task's message and each task's result cross a socket as a pickle** (explanation 004):
- **Messages** are ints, byte ranges, path strings and a sort's bounds, which are keys.
- **A shuffled stage's result** is `(runs, sample)`: tuples of ints and strings, and keys.
- **The last stage's result** is the job's records.

**So the last stage's records must pickle,** as records crossing a shuffle must marshal.
- A plain tuple does.
- A `Row` does not: it is a namedtuple class made inside `read_csv`, so `pickle` cannot find it by name
  either. A job that ends in raw `Row`s runs in this process but fails on workers.

## A pitfall the trace met: stdout buffers are copied by `fork`

**The trace's first version printed "coordinator pid" three times.**
- `print` writes into a buffer in the process's memory, flushed when it fills, at a newline on a terminal,
  or at exit.
- **The coordinator's print had not been flushed** when the pool forked, so each worker started with a copy
  of the pending text.
- **A worker's own `print(..., flush=True)` then wrote its copy too.**
- **Workers leave through `os._exit`,** which skips flushing. That is how the pool keeps a worker from
  writing the coordinator's buffers on its way out.
- **The fix is to flush before forking:** the trace flushes every print.

## How fast

**Record 054, on the reference job over the 64 MiB file's 1,400,000 rows:**
- **Four workers:** 368.32–375.85 ms against 1,121.63–1,142.88 ms in this process, 3.0×. That is
  1.60–1.62× hand-written tasks on a `multiprocessing` pool.
- **The engine's own costs:** forking the pool and the 300-record sort stage take about 5 ms.
- **The rest of the shortfall from 4×** is that each task runs 1.2–1.34× slower when four run at once: a
  lower all-core clock and shared caches and memory.
- **Memory:** each worker peaks at 28.0–28.3 MiB RSS, 16.3 MiB of it shared from the fork.

## The tests

**`run_both`** runs every job three ways:
- in this process;
- on 2 workers, which must give the same records in the same order;
- `run_local`, which the in-process records are compared with as before.

**`test_a_stage_s_tasks_run_on_every_forked_worker_and_not_in_this_process`:**
- a job whose records are `os.getpid()` reports which process ran each task;
- with 3 tasks on 2 workers, the first two go out at once, so both workers' pids appear and the test's
  own never does.

**`test_a_task_that_fails_or_passes_its_cap_stops_the_job_and_every_worker_is_reaped`:**
- **A failure:** every 97th row divides by zero, so the job raises `TaskFailed` naming
  `ZeroDivisionError`.
- **The cap:** each record asks for `bytes(128 << 20)` under a cap of `vm_size()` plus 64 MiB, so it
  raises `TaskFailed` naming `MemoryError`.
  - `bytes(n)` gets zeroed memory from `calloc`, and glibc maps that fresh, without touching it.
  - So without a cap each record would cost a quick map and unmap. That kept the seeded bug that drops
    the cap fast to catch.
- **The reaping:** `os.waitpid(-1, os.WNOHANG)` must raise `ChildProcessError`, which Linux gives only when
  the process has no children at all.

**Seven seeded bugs, all caught:**
- closing the pool only on success;
- never using workers;
- always running stage 0;
- dropping the cap;
- reversing a stage's results;
- never closing the pool;
- using one worker.

The last one survived until the pid test was added. One worker gives the same records, only slower.

## How to verify it yourself

```sh
python3 -m unittest tests.test_execute -v
CODE=work/code-4028ff7 python3 work/pool_trace_4028ff7.py       # the trace above
python3 -c "
import os
print('pending', end='')                   # not flushed: stdout is a pipe here
if os.fork() == 0:
    print(' (child)', flush=True); os._exit(0)
os.wait(); print(' (parent)')" | cat     # 'pending' appears twice: the child flushed its copy
```

## How it fits the project

**The engine now runs a whole plan on forked, capped workers.** It splits the input by bytes, shuffles
through compressed runs on disk, merge-joins or ranges them, and returns the last stage's records.

**Next:**
- **The API:** `Dataset.collect` and `write` move from `run_local` onto the engine. That completes
  milestone 4.
- **Map-side fold:** then `reduce(SUM)` folds on the map side.
- **Milestone 5:** lineage and recovery.

## Questions to reason through

1. A job's coordinator holds a 500 MiB list when it calls `run_stages(..., workers=4)`. What does forking
   cost now, and what does the cap of each worker have to allow for?
2. Suppose `work` received the `Stage` itself, pickled with a library that can pickle lambdas. What else
   would each message carry, and what would change if a stage's function closed over a large object?
3. `pool.map` waits for every task of a stage. Which stages of the reference job could start before their
   parents finish, and what would that need?
