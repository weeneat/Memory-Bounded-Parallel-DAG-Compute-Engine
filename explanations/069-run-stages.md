# Explanation 069: running a plan's stages in order, in one process

**Commit explained:** `46c8fd8` "Run a plan's stages in order in this process" (commit 190).
- **`dagrun/execute.py`** adds `task_inputs` and `run_stages`.
- **`tests/test_execute.py`** renames its class `ExecuteTest` and adds whole-job tests against
  `run_local`.

## Why it exists

**Explanation 068's `run_task` runs one task once it is given its input.** Something must decide:
- which tasks each stage has, and what each one reads;
- that a stage runs only after the stages it reads have finished.

**That is the driver.** This first version runs every task in this process, one at a time. That tests its
logic before the tasks move onto workers, which will call the same `run_task`.

## A concrete input, traced

**Explanation 068's six-row job, with 2 tasks and 2 partitions.**
- For the trace only, the module's `task_inputs` and `run_task` are wrapped to print what they give.
- `run_stages` looks both names up in the module each time it calls them, so it calls the wrappers
  (`work/stages-trace-46c8fd8.txt`).

```
task_inputs(read_csv -> filter -> map): [(0, 57), (57, 114)]
   run_task(..., prefix s0t0) -> [(0, 's0t0-0', 35)]
   run_task(..., prefix s0t1) -> [(0, 's0t1-0', 32), (1, 's0t1-1', 35)]
task_inputs(group_by_key -> reduce): [['s0t0-0', 's0t1-0'], ['s0t1-1']]
   run_task(..., prefix s1t0) -> [('/a', 0)]
   run_task(..., prefix s1t1) -> [('/d', 5)]
run_stages -> [('/a', 0), ('/d', 5)]
run_local  -> [('/a', 0), ('/d', 5)]
```

**Step by step:**
1. **Stage 0's inputs are two byte ranges.** Its tasks spill runs named after their stage and task:
   - task 0 writes one run, since all its errors are `/a`, in partition 0;
   - task 1 writes one run for each partition.
2. **Stage 1's inputs are the runs, gathered by partition:**
   - partition 0 gets `s0t0-0` before `s0t1-0`, in task order;
   - partition 1 gets `s0t1-1`.
3. **Each stage-1 task returns its records,** and `run_stages` joins them in task order.

## The code, line by line

### `task_inputs`

```python
def task_inputs(stage, results, tasks, partitions):
    head = stage.nodes[0]
    if head.op == "read_csv":
        return split_ranges(head.args["path"], tasks)
    runs = [run for result in results[stage.parents[0]] for run in result]
    return [[path for p, path, _ in runs if p == q] for q in range(partitions)]
```

**A source stage gets `tasks` byte ranges.**
- `split_ranges` (explanation 001) moves each cut forward to the next line start.
- It returns fewer ranges than asked if lines are long enough to swallow a cut.

**A `group_by_key` stage reads its one parent's results.**
- `results[stage.parents[0]]` is a list with one entry per task of the parent, in task order.
- Each entry is that task's list of `(partition, path, size)` runs, in spill order.
- So the flat `runs` list is in task order, then spill order.

**Each partition q gets the paths of its runs, in that same order.**
- `heapq.merge` gives equal keys in the order of its inputs (explanation 066), so each key's values come
  in the order they were read from the file.
- Explanation 068's trace showed what changes otherwise: `/a` would fold as 2 − 7 − 5 instead of 7 − 5 − 2.

**A partition with no runs gets an empty list,** and `group_runs([])` gives no groups.

**`_` names a value that is not used,** here the run's size.

### `run_stages`

```python
def run_stages(sink, where, budget, tasks, partitions):
    results = {}
    for number, stage in enumerate(stages(sink)):
        inputs = task_inputs(stage, results, tasks, partitions)
        results[stage] = [run_task(stage, task, f"{where}/s{number}t{t}", budget, partitions)
                          for t, task in enumerate(inputs)]
    return [record for records in results[stage] for record in records]
```

**`stages(sink)` lists the stages with each after the stages it reads** (explanation 057). So when a
stage's turn comes, its parents' results are already in `results`.

**`results` is a dict keyed by `Stage` objects.**
- `Stage` defines neither `__eq__` nor `__hash__`, so it hashes by identity: each object is its own key.
- That is right here, since `stages` makes each stage once, and a stage that two others read is one
  object.

**`enumerate` numbers the stages for the run names:** `s{number}t{t}` is the prefix for stage `number`,
task `t`.
- No two tasks of a job share a prefix, so no two write the same file.
- A seeded bug that gave every task `t0` was caught: `write_run`'s `"x"` mode refused the second file.

**After the loop, `stage` is still bound to the last stage.**
- In Python, a `for` loop's variable keeps its last value after the loop.
- `stages` puts the sink's stage last, since `stage_of(sink)` appends it after all its parents.
- So `results[stage]` holds the plan's output: one list of records per task.

**The last line joins those lists in task order.**
- A one-stage plan's tasks cover the file in order, so its records come in `run_local`'s order.
- After a shuffle they come by partition, then by key.

### What it holds

**Memory:**
- `results` keeps each shuffled stage's run lists, a few dozen bytes per run;
- the final stage's records, which are the job's result.

**Disk:** every run stays in `where` until the caller removes the directory.
- The tests use a temporary directory.
- Deleting a stage's runs once its children have read them is left for later.

## How fast

**Record 052, on the reference job's counts over the 16 MiB slice:**
- 261.21–263.93 ms, against `run_local`'s 321.41–322.36;
- a peak of 3.52 MiB allocated, against `run_local`'s 149.23 MiB.

**The driver adds nothing measurable to record 051's tasks run by hand.**

## The tests

**`run_both(job)` runs a job both ways** in a new directory: 3 tasks a stage, 4 partitions and a 16 KiB
budget.
- **The counts differ on purpose.** With 3 and 3, a driver that swapped the two arguments would pass.
  The seeded swap was caught.

**`test_a_plan_s_stages_run_in_order_and_give_run_local_s_records`:**
- a one-stage plan must equal `run_local` in order;
- a `group_by_key` plan and a fold by `operator.sub` must equal it sorted;
- the runs on disk must come from exactly the tasks `s0t0`, `s0t1` and `s0t2`.

**`test_the_reference_job_s_counts_match_run_local`:** the error counts, which sum to 4,500.

**Eight seeded bugs, all caught:**
- the parent's tasks reversed;
- the first stage's results returned;
- one task;
- every partition but q;
- the spills reversed;
- the counts swapped;
- a partition left out;
- one prefix for every task.

## How to verify it yourself

```sh
python3 -m unittest tests.test_execute -v
CODE=work/code-46c8fd8 python3 work/stages_trace_46c8fd8.py    # the trace above
python3 -c "
for x in range(3): pass
print(x)"                                                       # 2: the loop variable outlives the loop
```

## How it fits the project

**A plan whose wide operators are `group_by_key` now runs as stages and tasks.**

**Next:**
- **Join and sort stages.** A join's task reads a partition from each of two parents. A sort's tasks read
  key ranges whose bounds come from the parent's samples.
- **Workers:** the tasks then move onto the pool.

## Questions to reason through

1. `split_ranges` may return fewer ranges than `tasks`. Which later lines depend on the number of
   source tasks, and do any break if there are fewer?
2. A plan reads one filtered `Dataset` in two branches that are joined. `stages` makes the narrow part
   twice (explanation 057). How many times is the file read, and why?
3. Why does `results` key on `Stage` objects rather than on their numbers? What would go wrong with
   `results[number]` if two stages had the same parent?
