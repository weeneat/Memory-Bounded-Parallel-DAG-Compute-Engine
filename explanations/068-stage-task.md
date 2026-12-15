# Explanation 068: running one task of a stage

**Commit explained:** `7e9a4c1` "Run one task of a stage" (commit 187).
- **`dagrun/execute.py`** is a new module with `stage_input` and `run_task`.
- **`tests/test_execute.py`** runs tasks by hand and compares them with `run_local`.

## Why it exists

**Milestone 4's last check is that results match the single-process reference.** For that, the stages
from explanation 057 must run as tasks, as the external sort's map and reduce tasks did in milestone 3.

**A task is one stage over one part of its input:**
- **A source stage (`read_csv`):** a byte range of the file, as `split_ranges` cuts it (explanation 001).
- **A `group_by_key` stage:** one hash partition's runs, from every task of the stage before.

**This commit runs one task.** The next gives each task its input and runs the stages in order.

## A concrete input, traced

**A file of six rows; the job keeps the errors, maps each to `(path, ms)`, groups by path and folds with
`operator.sub`** (`work/task-trace-7e9a4c1.txt`):

```
stages: read_csv -> filter -> map (shuffle hash), group_by_key -> reduce (shuffle None)
file of 114 bytes; ranges [(0, 57), (57, 114)]
map task 0 on (0, 57): lines ['10:00,GET,/a,500,7', '10:01,GET,/b,200,3', '10:02,GET,/a,503,5', '']
   spilled partition 0 to s0t0-0, 35 bytes: [('/a', 7), ('/a', 5)]
map task 1 on (57, 114): lines ['10:03,GET,/d,500,9', '10:04,GET,/a,500,2', '10:05,GET,/d,503,4', '']
   spilled partition 0 to s0t1-0, 32 bytes: [('/a', 2)]
   spilled partition 1 to s0t1-1, 35 bytes: [('/d', 9), ('/d', 4)]
reduce task 0 on ['s0t0-0', 's0t1-0']: [('/a', 0)]
reduce task 1 on ['s0t1-1']: [('/d', 5)]
run_local: [('/a', 0), ('/d', 5)]; the same records, sorted: True
```

**Step by step:**
1. **`stages` cuts the plan in two.**
   - The first stage reads, filters and maps, then shuffles by hash.
   - The second groups and reduces, and ends the plan.
2. **`split_ranges` gives two byte ranges** that begin at line starts.
3. **Each map task reads its range's lines.**
   - Each block ends with `\n`, so splitting it leaves an empty last string, which the stage skips as
     `run_local` does.
   - The `/b` row, status 200, is filtered out.
4. **Each map task spills its pairs by `place`'s partition.**
   - `/a` goes to partition 0 and `/d` to 1.
   - Each run is sorted by key, with equal keys in the order they came.
5. **Reduce task 0 reads partition 0's runs in task order:** `s0t0-0`, then `s0t1-0`. So `/a`'s values
   come as 7, 5, 2 and fold to 7 − 5 − 2 = 0, as `run_local`'s do.
6. **The reduce tasks' records, sorted, equal `run_local`'s.** Unsorted, they come by partition and then
   by key, not in order of first appearance.

## The code, line by line

```python
from dagrun.dag import fuse
from dagrun.shuffle import ShuffleBuffer, group_runs
from dagrun.splits import read_blocks
```

**The module puts together what the earlier commits built:**
- `fuse` (explanation 060);
- `ShuffleBuffer` (063);
- `group_runs` (066);
- `read_blocks` (003).

### `stage_input`

```python
def stage_input(stage, task):
    head = stage.nodes[0]
    if head.op == "read_csv":
        blocks = read_blocks(head.args["path"], *task)  # each block ends a line, so none is cut in two
        return (line for block in blocks for line in block.decode().split("\n"))
    return group_runs(task)
```

**`stage.nodes[0]` is the stage's head:** the node whose input comes from outside the stage.

**`*task` unpacks the pair `(start, end)`** into `read_blocks(path, start, end)`.

**`read_blocks` yields the range in blocks of about 128 KiB, each ending at a `\n`,** except perhaps the
file's last.

**`block.decode()` turns each block into a str,** UTF-8 by default. Decoding block by block is safe
because of how UTF-8 is built.
- Every byte of a character written in more than one byte has its high bit set, `0x80` or above.
- `\n` is `0x0A`, so a cut just after a `\n` never falls inside a character.

**`.split("\n")` gives the block's lines without their newlines,** as `run_local`'s `f.read().split("\n")`
does.
- A block that ends with `\n` gives one empty string last.
- The empty-line test in `fuse` (explanation 060) skips it, as `run_local` skips empty lines.

**The generator expression reads one block at a time.**
- A task holds one block of input, not its whole range.
- Record 051 found this faster than reading the whole file: 163 ms against record 044's 184. Each block's
  lines fit in the CPU's caches.

**`group_runs(task)` serves a `group_by_key` stage.** Here `task` is the partition's run paths, in task
order, then spill order. Join and sort stages come in a later commit.

### `run_task`

```python
def run_task(stage, task, prefix, budget, partitions):
    records = fuse(stage)(stage_input(stage, task))
    if stage.shuffle is None:
        return list(records)
    buffer = ShuffleBuffer(prefix, budget, partitions)
    buffer.extend(records)
    buffer.spill()
    return buffer.runs
```

**`fuse(stage)` returns one function from the stage's input to its output.**
- Applied to the input, it gives a lazy iterator.
- So far nothing has been read.

**`stage.shuffle is None`: the stage ends the plan.**
- `list(records)` pulls every record through the stage.
- The list is the task's result.
- When tasks run on workers, this list will be pickled back to the driver.

**Otherwise the stage is hash-shuffled:**
- **`ShuffleBuffer(prefix, budget, partitions)`** holds pairs up to 80% of `budget`, then spills one
  sorted run per partition (explanation 063).
- **`buffer.extend(records)` is the whole pass.** It pulls records through the stage a batch of 1,024 at
  a time (explanation 064), spilling whenever the next batch would pass the limit.
- **`buffer.spill()` writes what is still held.**
- **`buffer.runs`** lists `(partition, path, size)` for every run, in spill order.

**`prefix` names the runs:** `s0t1` is stage 0, task 1, and its runs are `s0t1-0`, `s0t1-1` and so on.
Different tasks get different prefixes, so no two write the same file. `write_run` opens with `"x"` and
would refuse to overwrite one.

**A task's memory is bounded:**
- one block of input;
- one batch of records;
- the pairs the buffer holds, at most 80% of `budget` plus a batch.

## The tests

**The fixture: 9,000 rows over 13 paths,** with statuses 200, 404, 500 and 503 in turn.

**`test_tasks_over_the_file_s_ranges_give_run_local_s_records_in_its_order`:**
- A one-stage plan keeps the 404s' `ms` field.
- Three tasks over `split_ranges`' three ranges, concatenated, must equal `run_local`'s 2,250 records, in
  order.

**`test_a_task_spills_by_partition_and_each_partition_s_task_groups_its_runs`:**
- **One map task over the whole file, with a 16 KiB budget.** Each batch of 1,024 pairs spills the one
  before, so its 9,000 pairs make 9 spills of 3 partitions: 27 runs.
- **A reduce task per partition folds with `operator.sub`.** The sorted results must equal `run_local`'s,
  which only holds if each key's values arrive in order.

**Seven seeded bugs, all caught:**
- no final spill;
- one partition;
- ranges read from 0;
- only the first run;
- the runs reversed;
- the stage not fused;
- lines kept with their newlines.

## How to verify it yourself

```sh
python3 -m unittest tests.test_execute -v
CODE=work/code-7e9a4c1 python3 work/task_trace_7e9a4c1.py    # the trace above
python3 -c "print([hex(b) for b in 'é\n'.encode()])"         # ['0xc3', '0xa9', '0xa']
```

## How it fits the project

**Each stage can now run as tasks.** What remains to run a plan:
- **The driver:** it works out each task's input from the tasks before, and runs the stages in order.
- **Join and sort stages.**
- **Workers:** the tasks move onto the pool of forked processes from milestone 1.

## Questions to reason through

1. A file's last line has no `\n`, and its range ends at the file's end. What does `split("\n")` give for
   that block, and is any line lost?
2. Why must reduce task 0 read `s0t0-0` before `s0t1-0`? What would `/a` fold to the other way round?
3. A stage that ends the plan returns `list(records)`. How large can that list get, and why is that not
   bounded by `budget` the way a shuffled stage is?
