# Explanation 070: running join and sort stages

**Commit explained:** `e8a59c0` "Run join and sort stages" (commit 193).
- **`dagrun/execute.py`:**
  - `stage_input` reads a join's two partitions and a sort's key range;
  - `run_task` spills a sort's keyed records with a sample;
  - `task_inputs` cuts a sort's ranges and pairs a join's partitions.
- **`tests/test_execute.py`** adds a sort, a join and the reference job with its `sort_by`, against
  `run_local`.

## Why it exists

**Explanation 069's driver ran only `group_by_key` stages.** DESIGN.md cuts stages at three wide
operators, so two were missing:
- **A join** reads two parents. Task q must merge-join partition q of the left with partition q of the
  right. Both sides hash a key with the same `place`, so a key is in the same partition on both sides.
- **A sort** cannot use hash partitions: it needs every key of task 0 below every key of task 1.
  - So its parent writes keyed records into one partition and samples their keys.
  - Each sort task reads one key range of those runs.
  - The tasks' outputs, joined in order, are then sorted.

**The shuffle readers already existed:** `join_groups` and `range_of` (explanations 066 and 067). This
commit connects them to the driver.

## A concrete input, traced

**Explanation 069's six-row file, with 2 tasks and 2 partitions.** The job joins the errors with each
path's count, maps each pair to `(path, ms, count)` and sorts by `ms`, largest first:

```python
logs = Dataset.read_csv(path, ("ts", "method", "path", "status", "ms"))
errors = logs.filter(lambda r: r.status[0] == "5").map(lambda r: (r.path, int(r.ms)))
counts = logs.map(lambda r: (r.path, 1)).group_by_key().reduce(SUM)
job = errors.join(counts).map(lambda kv: (kv[0], kv[1][0], kv[1][1])).sort_by(lambda t: -t[1])
```

**The trace prints `describe`'s plan, then each stage's inputs and each task's result.** The module's
`task_inputs` and `run_task` are wrapped, and paths are cut to file names
(`work/joinsort-trace-e8a59c0.txt`):

```
stage 1: read_csv -> filter -> map, hash shuffle
stage 2: read_csv -> map, hash shuffle
stage 3: group_by_key -> reduce, reads stage 2, hash shuffle
stage 4: join -> map, reads stage 1 and stage 3, range shuffle
stage 5: sort_by, reads stage 4
task_inputs(read_csv -> filter -> map): [(0, 57), (57, 114)]
   s0t0 -> ([(0, 's0t0-0', 35)], [])
   s0t1 -> ([(0, 's0t1-0', 32), (1, 's0t1-1', 35)], [])
task_inputs(read_csv -> map): [(0, 57), (57, 114)]
   s1t0 -> ([(0, 's1t0-0', 36)], [])
   s1t1 -> ([(0, 's1t1-0', 32), (1, 's1t1-1', 32)], [])
task_inputs(group_by_key -> reduce): [['s1t0-0', 's1t1-0'], ['s1t1-1']]
   s2t0 -> ([(0, 's2t0-0', 37)], [])
   s2t1 -> ([(1, 's2t1-0', 32)], [])
task_inputs(join -> map): [(['s0t0-0', 's0t1-0'], ['s2t0-0']), (['s0t1-1'], ['s2t1-0'])]
   s3t0 -> ([(0, 's3t0-0', 56)], [-7])
   s3t1 -> ([(0, 's3t1-0', 49)], [-9])
task_inputs(sort_by): [(['s3t0-0', 's3t1-0'], None, -7), (['s3t0-0', 's3t1-0'], -7, None)]
   s4t0 -> [('/d', 9, 2)]
   s4t1 -> [('/a', 7, 3), ('/a', 5, 3), ('/d', 4, 2), ('/a', 2, 3)]
run_stages -> [('/d', 9, 2), ('/a', 7, 3), ('/a', 5, 3), ('/d', 4, 2), ('/a', 2, 3)]
run_local  -> [('/d', 9, 2), ('/a', 7, 3), ('/a', 5, 3), ('/d', 4, 2), ('/a', 2, 3)]
```

**Reading it:**
- **Numbering:** `describe` counts stages from 1, while the run prefixes count from 0, so stage 4 writes
  `s3…`.
- **Two source stages:** both read the file. `stages` makes one per wide operator that reads a narrow
  chain, so the file is read twice (explanation 057).
- **A run's name counts its task's runs,** not partitions. `s2t1-0` is task `s2t1`'s first run, and it
  belongs to partition 1. Its partition is the first item of its tuple.
- **Every result is now `(runs, sample)`.** A hash shuffle's sample is empty.

**Step by step:**
1. **Stage 1, the errors.** Task 0 reads rows 1–3 and keeps `/a` 7 and 5, which hash to partition 0.
   Task 1 reads rows 4–6 and keeps `/d` 9, `/a` 2 and `/d` 4: `/a` goes to partition 0 and `/d` to
   partition 1.
2. **Stages 2 and 3, the counts.** Partition 0's reduce task gives `('/a', 3)` and `('/b', 1)`, and
   partition 1's gives `('/d', 2)`.
3. **Stage 4, the join.** Its task q gets a pair: partition q's left runs, then its right runs.
   - **Task 0:** the left groups are `('/a', [7, 5, 2])`, in file order, since the paths come in task
     order. The right groups are `('/a', [3])` and `('/b', [1])`.
     - `join_groups` gives `('/a', (7, 3))`, `('/a', (5, 3))` and `('/a', (2, 3))`.
     - It stops when the left ends, so it never reads `/b`.
   - **The fused map** turns each pair into `('/a', 7, 3)` and so on.
   - **Then `run_task` keys each record** with `-ms` and spills the pairs `(-7, …)`, `(-5, …)` and
     `(-2, …)`, sorted, into partition 0. The sample takes every 256th key from the first: `[-7]`.
   - **Task 1** joins `/d`'s 9 and 4 with its count 2, giving keys −9 and −4 and the sample `[-9]`.
4. **`task_inputs` for the sort:**
   - it sorts the samples into `[-9, -7]`;
   - with 2 partitions it takes one bound, `sample[2 * 1 // 2]`, which is −7;
   - that gives the ranges `(None, -7)` and `(-7, None)`, each over both runs.
5. **Stage 5, the sort.**
   - **Task 0:** `range_of` merges both runs and takes keys below −7, which is only −9.
   - **Task 1:** it drops keys below −7 and gives −7, −5, −4 and −2.
   - The sort stage has no narrow nodes, so `fuse` passes the records through.
   - **Joined in task order,** they are `run_local`'s list.

## The code, line by line

### `STRIDE`

```python
STRIDE = 256  # a range shuffle samples every 256th key of each run, within 3.5% of even (record 048)
```

**One sampled key stands for about 256 records.**
- Record 048 measured this stride on all 348,218 rows: bounds at the sample's quarters split them within
  0.5% of even with 2 runs, and within 3.5% with 38.
- Each run's first sampled key is its smallest, so many runs bias the sample low.
- The sample costs about one key per 256 records. Record 053's sort, with 4 tasks of one run each, samples
  1,364 keys from the slice's 348,218.

### `stage_input`

```python
    if head.op == "join":
        return join_groups(group_runs(task[0]), group_runs(task[1]))
    return range_of(*task) if head.op == "sort_by" else group_runs(task)
```

**A join task's input, `task`, is a pair of path lists:** the left's runs for its partition, then the
right's.
- `group_runs` turns each list into `(key, values)` groups in key order.
- `join_groups` walks the two in step (explanation 066).

**A sort task's input is `(paths, low, high)`,** and `range_of(*task)` spreads it into the three
arguments.

**`a if condition else b` is a conditional expression:** it evaluates `condition`, then only the branch
it picks.

### `run_task`

```python
    if stage.shuffle == "hash":
        buffer = ShuffleBuffer(prefix, budget, partitions)
    else:  # a sort_by node: its key orders the records, in one partition sampled for the ranges' bounds
        key, buffer = stage.shuffle.args["fn"], ShuffleBuffer(prefix, budget, 1, STRIDE)
        records = ((key(record), record) for record in records)
    buffer.extend(records)
    buffer.spill()
    return buffer.runs, buffer.sample
```

**`stage.shuffle` has three kinds of value** (explanation 057): `None` for the plan's last stage, the
string `"hash"`, or the `sort_by` node that reads this stage.
- **`stage.shuffle == "hash"` is false for a node.** `Node` defines no `__eq__`, so Python falls back to
  identity, and a node is not the string.

**For a sort, `run_task` builds the key the shuffle needs.**
- **The key:** `stage.shuffle.args["fn"]` is the function given to `sort_by`.
- **The records:** each record goes into the buffer as the pair `(key(record), record)`. The sort
  reads the record back as the pair's value, unchanged.
- **One partition:** `ShuffleBuffer` then hashes nothing (explanation 065), and a range task reads every
  run anyway.

**Rebinding `records` inside the generator expression is safe.**
- A generator expression evaluates its first `for`'s iterable at once, when it is created.
- So the new generator holds the fused stage's iterator, not the name `records`.
- Iterating it pulls one record at a time through the whole stage, then keys it.

**`key, buffer = …, …` assigns both names from one tuple.**

**Every shuffled task returns `(runs, sample)`,** the hash ones with an empty sample. Then `task_inputs`
reads both kinds the same way.

### `task_inputs`

```python
    head, parents = stage.nodes[0], stage.parents
    if head.op == "read_csv":
        return split_ranges(head.args["path"], tasks)

    def part(parent, q):
        return [path for runs, _ in results[parent] for p, path, _ in runs if p == q]
    if head.op == "sort_by":
        sample = sorted(key for _, keys in results[parents[0]] for key in keys)
        bounds = [sample[len(sample) * q // partitions] for q in range(1, partitions)] if sample else []
        return [(part(parents[0], 0), low, high) for low, high in zip([None, *bounds], [*bounds, None])]
    return [tuple(part(parent, q) for parent in parents) if head.op == "join" else part(parents[0], q)
            for q in range(partitions)]
```

**`part(parent, q)` lists partition q's run paths from one parent stage.**
- **Order:** task order, then each task's spill order, as explanation 069 required.
- **A nested function:** it is defined inside `task_inputs` and reads that call's `results`, a closure.
  - Defining it after the `read_csv` return means a source stage never builds it.
  - Defining it costs one function object per call: once per stage.

**A sort's input:**
- **The sample:** all its parent's samples, sorted, about one key per 256 records.
- **The bounds:** `partitions - 1` of them, at equal steps: positions n·q/P for q = 1 … P − 1.
  - For record 053's sort, n = 1,364 and P = 4, so the bounds are at positions 341, 682 and 1,023.
- **The ranges:** `zip([None, *bounds], [*bounds, None])` pairs each lower end with the next upper end.
  - `*bounds` inside a list display spreads the list's items in (PEP 448).
  - With bounds `[b1, b2, b3]` the pairs are `(None, b1)`, `(b1, b2)`, `(b2, b3)` and `(b3, None)`.
  - Each range is half-open, so every key is in exactly one.
- **Each range task reads all of partition 0's runs.** `range_of` skips what lies outside its range,
  though it still reads from each run's start (record 050).

**An empty sample means the parent spilled nothing.**
- `sample[0]` would then raise `IndexError`, so the guard gives no bounds.
- That leaves one range, `(None, None)`, over no runs: one task that yields nothing.

**Repeated bounds stay.**
- If one key fills a quarter of the sample, two bounds are equal and a range such as `(k, k)` is empty:
  correct, and cheap.
- Removing repeats would need the keys hashable, or a pass to compare neighbours, for no gain in
  correctness.

**A join's input is a tuple of one path list per parent,** left first.
- `stage.parents` follows the join node's parents, and `errors.join(counts)` puts `errors` first.
- A `group_by_key` stage still gets one list.

## Order: where it matches `run_local` and where it cannot

**The sort's ranges, joined in task order, are in key order.** For equal keys:
- **Straight from the file:** they keep the file's order. Source tasks cover the file in order,
  `ShuffleBuffer` sorts stably, and `heapq.merge` takes equal keys in the order of its runs. That is
  `run_local`'s `sorted()` order.
- **After another shuffle:** they come by the earlier stage's partition, as DESIGN.md's rule for equal
  keys says: (map partition, run) order, so that a retried task writes the same bytes.
  - **`run_local` keeps the order its join or grouping produced,** which no partitioned run can follow.
  - **Example:** sorting the trace's join by a constant key gives `/a` 7, 5, 2 and then `/d` 9, 4. By
    partition, `run_local` gives `/a` 7, `/a` 5, `/d` 9, `/a` 2, `/d` 4.

**So the tests compare exactly only where that cannot differ:**
- the reference job's sort key `(-count, path)` is unique;
- the 9,000-row sort's ties come straight from the file.

**This commit adds that consequence to DESIGN.md's rule.**

## Memory and time

**Record 053, over the 16 MiB slice in this process:**

| Job | Time | Peak allocated | Against |
| --- | --- | --- | --- |
| Sort of 348,218 records | 1,051.77–1,080.51 ms | 54.21 MiB | 1.34–1.37× a bounded hand-written sort; `run_local` peaks at 157.15 MiB |
| Join | 837.39–843.41 ms | | twice `run_local` |

**What the sort's peak holds:**
- **Mostly its result:** 51.45 MiB is still allocated when `run_stages` returns its list of 348,218
  records.
- **The map stage's buffers** peak at 19.21 MiB, at about 87,000 keyed records a task.

**The sort's map stage sets off 172 collections a run, and its range reads 509.**
- A `(key, record)` pair holds a tuple, so CPython tracks it.
- `(ms, path)` and `(path, 1)` hold only an int and a str, so they are not tracked.

**The join reads the file twice and shuffles all 348,218 `(path, 1)` pairs.** Folding `reduce(SUM)` on
the map side would cut that to at most 1,200.

## The tests

**`test_the_reference_job_and_a_sort_with_many_ties_give_run_local_s_order`** checks three jobs:
- **The reference job,** now with its `sort_by`, must equal `run_local` exactly, and its counts sum to
  4,500.
- **9,000 rows sorted by status:** 4 keys, so almost every record ties, and they must keep the file's
  order.
- **A sort of nothing:** a filter keeps no row, so the sample is empty and one empty range gives `[]`.

**`test_a_task_before_a_sort_spills_its_keyed_records_to_one_partition_and_samples_them`:**
- a 16 KiB budget spills each batch of 1,024 pairs, so 9,000 records make 9 runs, all in partition 0;
- each run of 1,024 or 808 pairs gives 4 sampled keys, at positions 0, 256, 512 and 768: 36 in all.

**`test_a_join_reads_each_partition_from_both_parents`:**
- the errors with status 500 are joined with the counts of 8 of the 13 paths, so left keys with no right
  group are skipped;
- it gives 1,385 pairs, compared sorted.

**The spill test from explanation 068** now also checks that a hash shuffle's sample is empty.

**Ten seeded bugs, all caught:**
- the join's sides swapped;
- one parent read twice;
- the sample left unsorted;
- the first range dropped;
- records keyed by themselves;
- a sort spilled into 4 partitions;
- no sample;
- no guard for an empty sample;
- a sort read as groups;
- the hash test inverted.

## How to verify it yourself

```sh
python3 -m unittest tests.test_execute -v
CODE=work/code-e8a59c0 python3 work/joinsort_trace_e8a59c0.py     # the trace above
python3 -c "
bounds = [3, 3, 8]
print(list(zip([None, *bounds], [*bounds, None])))"             # a repeated bound gives the empty (3, 3)
python3 -c "
import gc; ms, p = 7, '/a'; r = (ms, p); print(gc.is_tracked(r), gc.is_tracked((ms, r)))"   # False True
```

## How it fits the project

**Every operator in DESIGN.md now runs as stages and tasks in this process.** That covers map, filter,
group, reduce, join and sort.

**Next, the tasks move onto workers.** Each stage's `run_task` calls go to the pool, and its parents'
runs are already in files that any worker can open.

## Questions to reason through

1. A sort's parent samples 3 keys, `[4, 4, 9]`, and there are 4 partitions. Which bounds and ranges does
   `task_inputs` give, and which tasks get no records?
2. Why must the stage before a sort spill into one partition? What would `part(parents[0], 0)` miss if
   it hashed into 4?
3. To make a sort's ties after a join match `run_local`, what would each record need to carry? What
   would that cost per record?
