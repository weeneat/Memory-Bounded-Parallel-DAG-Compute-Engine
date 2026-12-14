# Explanation 057: cutting a plan into stages

**Commit explained:** `67f1483` "Cut a plan into stages" (commit 153).
- **`dagrun/dag.py`** gains `WIDE`, `Stage` and `stages`.
- **`tests/test_dag.py`** gains `StagesTest`, with three tests.

## Why it exists

**DESIGN's milestone 4:** "fuse narrow operators into one pass per partition and cut stages at
`group_by_key`, `join` and `sort_by`."

**Its walk through the reference job:** "It cuts stages at `group_by_key` (hash shuffle) and `sort_by`
(range shuffle), giving three stages."

**Two kinds of operator.**
- **A narrow operator,** such as `map`, `filter` or `reduce`, makes each output record from one input
  record, or from one `(key, values)` record. A partition can run it alone.
- **A wide operator** needs records from every partition.
  - `group_by_key` needs all of a key's values.
  - `join` needs both sides' records for a key.
  - `sort_by` needs to know where each record falls among all the others.

**So the records must be shuffled before a wide operator:** each sent to the partition that will hold
its key, or its range of sort keys.

**A stage is what runs between shuffles,** in one pass over each partition. This commit decides where the
stages are. Running them comes later.

## A concrete input, traced

**DESIGN's reference job** (`work/stages-trace-67f1483.txt`; the trace replays `stages` with prints and
checks its result against `stages`'s):

```
stage_of(sort_by#6, None): nodes [sort_by#6]; head sort_by#6 is wide, its inputs cut by sort_by#6
  stage_of(reduce#5, sort_by#6): nodes [group_by_key#4, reduce#5]; head group_by_key#4 is wide, its inputs cut by 'hash'
    stage_of(map#3, 'hash'): nodes [read_csv#1, filter#2, map#3]; head read_csv#1 is a source
    -> stage 1: read_csv -> filter -> map, parents []
  -> stage 2: group_by_key -> reduce, parents [1]
-> stage 3: sort_by, parents [2]
```

**The cutting starts from the sink, `sort_by#6`, whose output is the plan's result** (shuffle `None`).
1. **`sort_by#6` is wide, so it starts its stage alone.** Its input must be cut into ranges of its own
   sort key, so its parent is asked for with shuffle `sort_by#6`.
2. **That parent, `reduce#5`, is narrow.** The walk goes back through it to `group_by_key#4`, which is
   wide. Stage: `[group_by_key#4, reduce#5]`, whose input must be hash-shuffled.
3. **`map#3` walks back through `filter#2` to `read_csv#1`,** a source. Stage: `[read_csv#1, filter#2,
   map#3]`.

**Each stage is numbered as its call returns, so parents get lower numbers:** 1, 2, 3. These are
DESIGN's three stages.

**A node read through two shuffles.** `x` is `read_csv → map`. It is grouped, and also sorted by `ms`,
and the two results are joined:

```
stage_of(join#10, None): ... its inputs cut by 'hash'
  stage_of(group_by_key#9, 'hash'): ... its inputs cut by 'hash'
    stage_of(map#7, 'hash'): nodes [read_csv#1, map#7]          -> stage 1
  -> stage 2: group_by_key
  stage_of(sort_by#8, 'hash'): ... its inputs cut by sort_by#8
    stage_of(map#7, sort_by#8): nodes [read_csv#1, map#7]       -> stage 3
  -> stage 4: sort_by
-> stage 5: join, parents [2, 4]
```

**`map#7` is asked for twice, with different shuffles, and so becomes two stages.**
- Stage 1 hashes its output for the group.
- Stage 3 cuts the same records into ranges for the sort.
- Both read the file.

**A self-join.** `x.join(x)` asks for `map#7` with `'hash'` twice. The second call finds the stage
already made:

```
stage_of(map#7, 'hash'): nodes [read_csv#1, map#7] -> stage 1
stage_of(map#7, 'hash'): made already -> read_csv -> map
-> stage 2: join, parents [1, 1]
```

## The code, line by line

```python
WIDE = {"group_by_key", "join", "sort_by"}  # operators that read their input shuffled: each starts a stage
```

**A set, so `op in WIDE` is one hash lookup.** `read_csv` is in neither group: it is a source, with no
parents.

```python
class Stage:
    """Nodes run in one pass over a partition: a source or wide node, then the narrow ones after it; the
    stages its first node reads; and how its output is cut: "hash" by key, a sort_by node's ranges or
    None, for the plan's result."""

    def __init__(self, nodes, parents, shuffle):
        self.nodes, self.parents, self.shuffle = nodes, parents, shuffle

    def __repr__(self):
        return " -> ".join(node.op for node in self.nodes)
```

**A stage holds three things:**
- **Its nodes in running order.** The first, its head, reads the stage's input; the last, its tail,
  gives its output.
- **The stages its head reads.**
- **Its `shuffle`,** which says how the tail's output is cut for the next stage.

**A range shuffle is named by the `sort_by` node itself,** not the string `"range"`.
- The ranges depend on that node's key function, so two sorts by different keys need different cuts.
- A `Node` hashes by identity (explanation 052), so it can sit in a dict key beside the strings.

**`__repr__` joins the operator names:** `read_csv -> filter -> map`.

```python
def stages(sink):
    """Cut the plan ending at sink into stages, each after the stages it reads. A narrow node that two
    stages read is computed in each, as Spark does: nothing between shuffles is kept."""
    order(sink)  # a cycle raises here, before the walks below could follow it forever
```

**`order` (explanation 052) is called only for its check.**
- A cycle through wide nodes would recurse without end.
- One through a narrow chain would loop forever in the `while` below.
- The third test checks that a cycle still raises `ValueError` here.

```python
    made, ordered = {}, []
    def stage_of(tail, shuffle):
```

**`stage_of` is a nested function, so it can read `made` and `ordered` from `stages`'s frame.** It only
mutates them, never rebinds them, so it needs no `nonlocal`.

**`made` memoizes:** it maps `(tail, shuffle)` to the stage already built for that pair.

```python
        if (tail, shuffle) not in made:
            nodes = [tail]
            while nodes[0].op not in WIDE and nodes[0].parents:  # a narrow node has one parent
                nodes.insert(0, nodes[0].parents[0])
```

**The walk goes back from the tail through narrow nodes.** It stops at a wide node, or at a source,
which has no parents.
- **Each step puts the parent at the front,** so `nodes` ends in running order.
- **Record 040 found the cost:** `insert(0, …)` shifts the whole list, so a chain of n narrow nodes
  costs n²/2 moves. Appending and reversing once would be linear. That fix is its own commit.

**`nodes[0].parents[0]`: a narrow node built by `Dataset` has exactly one parent.** A hand-built node
with more would have the others ignored here. `order` has already checked them for cycles.

```python
            head = nodes[0]
            cut = "hash" if head.op in ("group_by_key", "join") else head  # how head's inputs are shuffled
            parents = [stage_of(parent, cut) for parent in head.parents] if head.op in WIDE else []
```

**What a wide head needs its inputs cut by:**
- **`group_by_key` and `join` need every record with one key in one partition.** Hashing the key does
  that.
- **`sort_by` needs each partition to hold one range of its sort key,** so that sorted partitions,
  concatenated in order, give a sorted whole.

**A source head has no parents, so no input stages.**

**Recursion builds the parent stages first.** A `join`'s two parents come back in its node's order: left
side, then right side.

**The recursion goes one call deeper per stage in a chain.**
- A plan with about a thousand wide nodes in a row would pass Python's default recursion limit of 1,000.
- Real plans have a handful of stages, so this stays recursive, unlike `order`'s walk over every node.

```python
            made[tail, shuffle] = Stage(nodes, parents, shuffle)
            ordered.append(made[tail, shuffle])  # after its parents, which stage_of just made
        return made[tail, shuffle]
```

**`ordered` gets each stage after its parents.** The recursive calls above have already appended them.
That is a post-order, and a topological order of the stages, built without `graphlib`.

```python
    stage_of(sink, None)
    return ordered
```

**The sink's stage gives the plan's result,** so its shuffle is `None`.

## Why compute a shared node twice

**In the second trace, `read_csv → map` runs in two stages, reading the file twice.**

**The alternative is to keep that output between stages,** in memory or on disk, for both readers.
- That is caching, and the engine has no store for it.
- Spark does the same by default: an RDD read by two shuffles is recomputed unless it is persisted.

**PROGRESS entry 153 rejected the alternative.** Recomputing costs a second pass over the input.
Keeping the output would cost a new kind of storage, with its own memory budget and lineage.

## The tests

**`setUp` builds `Dataset.read_csv("access.csv", …)` and never reads it.** Planning runs nothing.

1. **`test_the_reference_job_has_three_stages_cut_at_group_by_key_and_sort_by` checks the three
   stages:**
   - their names;
   - their parents, `[[], [plan[0]], [plan[1]]]`;
   - their shuffles, `["hash", job.node, None]`. The second is the `sort_by` node itself.
2. **`test_a_node_read_through_two_shuffles_is_computed_once_for_each` checks five stages:**
   - their parents as indexes, `[[], [0], [], [2], [1, 3]]`;
   - their shuffles;
   - that stage 1 and stage 3 hold the same `map` node object.
3. **`test_a_self_join_reads_one_stage_twice_and_a_cycle_is_rejected` checks two things:**
   - the join stage's parents are the same stage twice;
   - a node that reads itself raises `ValueError` starting `cycle: `.

**Eight seeded bugs, all caught:**
- every cut made by hash;
- no fusing;
- `reduce` treated as wide;
- no cycle check;
- a join's parents reversed;
- children before parents;
- a join's inputs cut by range;
- memoizing by tail alone.

The first attempt at the last bug was written wrongly. It still built a new stage for the second
shuffle, which is the correct behaviour, so it was rewritten to share one stage for both.

## Cost

**Record 040:** 16.36 µs for the reference job.
- 11.02 µs of it is `order`'s `graphlib`.
- The total is 3.05× a hand-written cutter.

**The `insert(0, …)` walk is quadratic:** 4× the chain costs 16.1× the time.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-67f1483 python3 work/stages_trace_67f1483.py      # the trace above
python3 -c "
from dagrun.dag import Dataset, stages
d = Dataset.read_csv('x.csv', ('a', 'b')).map(lambda r: (r.a, 1)).group_by_key()
print(stages(d.node))"                                            # [read_csv -> map, group_by_key]
```

## How it fits the project

**Stages are the planner's unit of work.**

**Next:**
1. **`describe` prints a plan,** milestone 4's first check.
2. **The quadratic walk is fixed.**
3. **Each stage's narrow nodes are fused into one function per record.**
4. **The stages are run on workers,** each after the stages it reads have committed.

## Questions to reason through

1. `stage_of` memoizes on `(tail, shuffle)`. Give a plan where memoizing on `tail` alone would cut one
   stage's output by hash for one reader that needs ranges. What would that reader get wrong?
2. In the reference job, `reduce` fuses into the `group_by_key` stage. Could `filter` after `sort_by`
   fuse into the `sort_by` stage, so that it filters sorted records? Would the output still be sorted?
3. The self-join's two inputs are the same stage. When the stages run, what could the join stage read
   for its two sides, without the stage running twice?
