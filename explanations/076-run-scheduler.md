# Explanation 076: scheduling a plan's tasks across stages

**Commit explained:** `30035c3` "Schedule a plan's tasks across stages as their parents commit"
(commit 211).
- **`dagrun/lineage.py`** is new. Its `Run` keeps tasks of every stage in flight on a pool, and commits
  each task's result with the worker that holds its outputs.
- **`tests/test_lineage.py`** is new.

`run_stages` does not use `Run` yet; that is the next commit.

## Why it exists

`run_stages` (explanations 069–071) runs a plan one `Pool.map` per stage. A stage starts when the one before
it has returned, and once a stage has returned it is never looked at again.

Milestone 5 breaks both assumptions.
- **When a worker dies,** the map outputs it held are lost. A reduce stage that was half done needs some
  map tasks to run again, so a finished stage must become runnable again for only those tasks.
- **Speculation** runs a second attempt of a slow task while the first still runs, then keeps whichever
  finishes first.

Neither fits "one `map` per stage". Both fit a scheduler that recomputes, on every pass, which tasks may
run now.

That is `Run`:
- **What is committed:** a table of committed results, `done`.
- **What is running:** a table of running tasks, `running`.
- **What is ready:** one rule. A task is ready when it is neither committed nor running and every task of
  its stage's parents has committed.

Losing an output will mean deleting it from `done`, and the rule then makes its task ready again. Nothing
else has to be repaired.

## A concrete input, traced

`work/run_trace_30035c3.py` writes 12 rows `k{i % 3},{i}`, so three keys k0, k1 and k2 sum to 18, 22 and
26.
- **The job** sums values by key and sorts by the sum. That is three stages:
  - stage 0 reads and maps, then hash-shuffles;
  - stage 1 groups and reduces, then range-shuffles for the sort;
  - stage 2 sorts.
- **The run** uses 3 read tasks, 2 partitions and 2 workers, w0 and w1.
- **The trace** wraps `ready()`, `send` and `answers()` to print each pass of the loop in `records()`
  (`work/run-trace-30035c3.txt`):

```
pass: idle ['w0', 'w1'], sizes [3, None, None], ready [(0, 0), (0, 1), (0, 2)]
  w0 <- attempt 0: stage 0, task input (0, 20), prefix 's0t0a0'
  w1 <- attempt 1: stage 0, task input (20, 45), prefix 's0t1a1'
  w0 -> attempt 0 committed: ([(1, 's0t0a0-0', 46)], [])
  w1 -> attempt 1 committed: ([(1, 's0t1a1-0', 50)], [])
pass: idle ['w0', 'w1'], sizes [3, None, None], ready [(0, 2)]
  w0 <- attempt 2: stage 0, task input (45, 62), prefix 's0t2a2'
  w0 -> attempt 2 committed: ([(1, 's0t2a2-0', 43)], [])
pass: idle ['w0', 'w1'], sizes [3, 2, None], ready [(1, 0), (1, 1)]
  w0 <- attempt 3: stage 1, task input [], prefix 's1t0a3'
  w1 <- attempt 4: stage 1, task input ['s0t0a0-0', 's0t1a1-0', 's0t2a2-0'], prefix 's1t1a4'
  w0 -> attempt 3 committed: ([], [])
pass: idle ['w0'], sizes [3, 2, None], ready []
  w1 -> attempt 4 committed: ([(0, 's1t1a4-0', 48)], [18])
pass: idle ['w0', 'w1'], sizes [3, 2, 2], ready [(2, 0), (2, 1)]
  w0 <- attempt 5: stage 2, task input (['s1t1a4-0'], None, 18), prefix 's2t0a5'
  w1 <- attempt 6: stage 2, task input (['s1t1a4-0'], 18, None), prefix 's2t1a6'
  w1 -> attempt 6 committed: [('k0', 18), ('k1', 22), ('k2', 26)]
  w0 -> attempt 5 committed: []
records [('k0', 18), ('k1', 22), ('k2', 26)]; run_local [('k0', 18), ('k1', 22), ('k2', 26)]
spill files ['s0t0a0-0', 's0t1a1-0', 's0t2a2-0', 's1t1a4-0']
```

Pass by pass:

1. **Stage 0 is ready, since it has no parents.** `ready()` sizes it (3 byte ranges of the 62-byte file)
   and yields its three tasks.
   - There are only two idle workers, so `zip` hands out two and stops: attempts 0 and 1.
   - Both answers arrive in one `answers()` call. Each answer is `(runs, sample)`: one run in partition 1
     and no sample, since only a stage before a sort samples.
2. **Task (0, 2) is still neither committed nor running,** so it is ready. It becomes attempt 2.
3. **Stage 0 is complete,** so `ready()` sizes stage 1 with 2 partitions.
   - crc32 put all three keys in partition 1. Reduce task 0 therefore gets an empty list of runs, and
     task 1 gets all three.
   - The attempt numbers keep counting across stages: 3 and 4.
4. **Nothing is ready:** stage 1's task 1 is running, and stage 2's parent is not complete. `records()`
   waits in `answers()`.
   - Attempt 4 commits one keyed run and the sample `[18]`. Its reduce task kept every 256th key, here
     the first.
5. **Stage 1 is complete.** `inputs()` turns the sample into one bound, 18, so stage 2 has 2 tasks: keys
   below 18, and keys from 18 up.
   - The answers come back out of order, attempt 6 first. `done` is keyed by task, so the records still
     come back in task order: `[]`, then the three pairs, as `run_local` gives them.

Every attempt that had records to spill did so under its own name: `s0t0a0-0` … `s1t1a4-0`. Attempt 3
had nothing to spill, and stage 2 returns its records instead of spilling.

## The code, line by line

### State (`dagrun/lineage.py:14-18`)

```python
self.plan, self.where, self.budget, self.pool = plan, where, budget, pool
self.tasks, self.partitions, self.attempts = tasks, partitions, itertools.count()
self.size, self.running = {}, {}  # running: socket -> (stage, task)
self.done = {stage: {} for stage in plan}  # each stage's committed tasks: task -> (socket, result)
```

- **`itertools.count()`** yields 0, 1, 2, … forever. `next(self.attempts)` numbers attempts across the
  whole run, so no two attempts share a spill prefix even when, later, one task runs twice.
- **`size`** maps a stage to its number of tasks. It is filled only when the stage first becomes ready,
  because a stage's tasks depend on its parents' results: a sort's ranges come from their samples.
- **`running`** maps a worker's socket to the task it is running. A worker runs one task at a time
  (explanation 009), so the socket is the natural key.
- **`done`** maps each stage to `{task: (socket, result)}`. The socket says which worker holds the task's
  spill files. The next commits use it: when that worker dies, every entry with its socket is lost.

### `complete` and `inputs` (`dagrun/lineage.py:20-25`)

- **`complete(stage)`** is true when every task has committed. A stage not yet sized has size -1, so it is
  never complete, even with no tasks committed.
  - A seeded bug that used 0 instead made unsized stages complete at once.
- **`inputs(stage)`** gives `task_inputs` (explanation 070) the parents' committed results in task order,
  `[self.done[p][t][1] for t in range(self.size[p])]`. That is the list `run_stages` builds from
  `Pool.map`.
  - `Run` calls it when it sizes a stage and again at each dispatch. A rerun parent task will have spilled
    under a new prefix, so its children's inputs must be read again at the moment they start.
  - Record 059 measured 0.35–1.14 ms of it per run of the reference job and the join.

### `ready` (`dagrun/lineage.py:27-33`)

```python
for stage in filter(lambda stage: all(map(self.complete, stage.parents)), self.plan):
    if stage not in self.size:
        self.size[stage] = len(self.inputs(stage))
    yield from ((stage, t) for t in range(self.size[stage])
                if t not in self.done[stage] and (stage, t) not in self.running.values())
```

- **`filter`** keeps the stages whose parents are all complete. `all` over an empty tuple is true, so a
  stage with no parents (a `read_csv` stage) always passes.
- **It is a generator.** It runs only as far as `zip` pulls it, and stops when the idle workers run out.
- **`yield from` a generator expression** yields that stage's tasks one by one.
- **The two tests** are the rule: not committed, and not running.
  - `self.running.values()` is a view of the running `(stage, task)` pairs. `in` scans it, which for a
    handful of workers costs nothing.
- **Each pass recomputes the rule from the two tables,** so nothing is remembered between passes. A
  committed task deleted from `done` would show up here on the next pass.

### `records` (`dagrun/lineage.py:35-50`)

```python
while not self.complete(self.plan[-1]):
    idle = [sock for sock in self.pool.workers if sock not in self.running]
    for sock, (stage, t) in zip(idle, self.ready()):
        number, attempt = self.plan.index(stage), next(self.attempts)
        prefix = f"{self.where}/s{number}t{t}a{attempt}"
        send(sock, (attempt, (number, self.inputs(stage)[t], prefix, self.budget, self.partitions)))
        self.running[sock] = stage, t
    for sock, attempt, ok, value in (self.pool.answers() if self.running else ()):
        if not ok:
            raise TaskFailed(value if attempt is None else f"attempt {attempt} failed:\n{value}")
        stage, t = self.running.pop(sock)
        self.done[stage][t] = sock, value
```

- **The loop runs until the last stage is complete.** That stage's records are what the run returns.
- **`zip(idle, self.ready())`** pairs workers with tasks.
  - `zip` pulls from its first argument first. When `idle` runs out, it stops without pulling another
    task from `ready()`, so no task is taken and dropped.
- **The message** is what `Pool.map` sent before: an id and `work`'s `(number, task, prefix, budget,
  partitions)`.
  - The id is now the attempt number, so an answer names its attempt.
  - The prefix gains `a{attempt}`. DESIGN.md: "Attempts write under their own names."
- **`answers()` only when something runs.** A last stage with no tasks would leave nothing running and
  nothing ready. The guard lets the loop re-check `complete` instead of waiting forever.
- **A failed attempt raises** `TaskFailed` with its traceback, and a death (attempt `None`) with the pool's
  sentence. The next commits change the death case.
- **A commit** moves the task from `running` to `done`, with the socket that answered.
- **The return** walks the last stage's tasks in order and `unpack`s each result (explanation 073), as
  `run_stages` did.

## The tests

`tests/test_lineage.py` makes a 3,000-row file with 13 keys and a pool of 2 workers per test, closed by
`addCleanup` even when the test fails.

**`test_a_run_gives_run_local_s_records_and_spills_each_attempt_under_its_own_prefix`:**
- It sums by key and sorts by sum. The sums differ, so `run_local`'s order is the only right one, and
  `records()` must equal it exactly, order included.
- The spill files' prefixes must be exactly `s0t0a0`–`s0t2a2` and `s1t0a3`–`s1t3a6`: one attempt per
  task, numbered in dispatch order, which the trace above shows to be fixed.

**`test_a_failed_attempt_fails_the_run`:** row 2000 divides by zero, and the message must match
`^attempt \d+ failed:.*ZeroDivisionError`.

Ten bugs were seeded, and all are caught:

| Seeded bug | Caught by |
| --- | --- |
| No attempt in the prefix | the prefix check |
| An unsized stage counted complete | both tests: the run ends before stage 1 is sized |
| Parents only sized, not complete | the first test: a reduce task reads a partial list |
| Running tasks ready again | the first test: duplicate attempts |
| Committed tasks ready again | the first test, after 45 s of rerunning |
| Busy workers given tasks | the first test |
| A failed attempt ignored | the suite hangs |
| A worker never freed | the suite hangs |
| Records in reverse task order | the first test's exact order |
| Every task given task 0's input | both tests |

Two are caught only by the suite hanging. The next commit gives `test_lineage.py` the 10-second timer
that `test_scheduler.py` has, so that a hang fails fast.

## How to verify it yourself

- **Run the tests:** `python3 -m unittest tests.test_lineage -v`. Then
  `python3 -m unittest discover -s tests` should run 104 tests.
- **Reproduce the trace:** `CODE=work/code-30035c3 python3 work/run_trace_30035c3.py`. Change `i % 3`
  to `i % 5` and watch both reduce partitions get keys.
- **Measure it:** `CODE=work/code-30035c3 taskset -c 2-5 python3 -u work/run_probe_30035c3.py`
  (record 059).

## How it fits the project

- **Explanations 069–071:** `run_stages`, whose per-stage loop this replaces for pools.
- **Explanation 070:** `task_inputs`, which `inputs()` wraps.
- **Explanation 074:** `Pool.answers`.
- **Explanation 075:** the death answers that `records()` still turns into `TaskFailed`.

Next:
1. `run_stages` uses `Run` and keeps a log of attempts.
2. On a death, `Run` deletes the dead worker's spill files and drops its entries from `done`. The rule in
   `ready()` then reruns exactly the lost tasks whose outputs are still needed.

## Questions to reason through

1. In pass 4 nothing was ready, and `records()` waited for attempt 4. Suppose the plan had a second,
   independent branch (a join's other parent). What would `ready()` have yielded there, and which
   worker would have taken it?
2. A worker dies after committing stage 0's task 1, while stage 1's task 1 is running and reading its
   file. If `done[stage 0]` simply lost task 1, what would `complete(stage 0)` and `ready()` say on the
   next pass? Which of stage 1's tasks should then be thrown away, and why is that not decided yet?
