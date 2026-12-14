# Explanation 058: printing a plan

**Commit explained:** `1b020c9` "Print a plan's stages" (commit 156).
- **`dagrun/dag.py`** gains `describe` and `Dataset.explain`.
- **`tests/test_dag.py`** checks the printed plans of explanation 057's tests.

## Why it exists

**Milestone 4's first check is "The reference job's printed plan has three stages."**
- `stages` (explanation 057) builds the plan.
- This commit prints it.
- `Dataset.explain()` is the call a user makes: `print(job.explain())`.

## A concrete input, traced

**DESIGN's reference job** (`work/describe-trace-1b020c9.txt`). `describe` first numbers the stages
from 1, in plan order:

```
number = {read_csv -> filter -> map: 1, group_by_key -> reduce: 2, sort_by: 3}
```

**Then, for each stage, it works out two strings:**

```
read_csv -> filter -> map    shuffle='hash'       reads=''           cut=', hash shuffle'
group_by_key -> reduce       shuffle=sort_by#6    reads='stage 1'    cut=', range shuffle'
sort_by                      shuffle=None         reads='stage 2'    cut=''
```

**It joins each stage's line from its number, its `repr`, those two strings, and the line breaks:**

```
stage 1: read_csv -> filter -> map, hash shuffle
stage 2: group_by_key -> reduce, reads stage 1, range shuffle
stage 3: sort_by, reads stage 2
```

**The plan of explanation 057's second test.** Stage 5, the join, reads two stages:

```
stage 1: read_csv -> map, hash shuffle
stage 2: group_by_key, reads stage 1, hash shuffle
stage 3: read_csv -> map, range shuffle
stage 4: sort_by, reads stage 3, hash shuffle
stage 5: join, reads stage 2 and stage 4
```

**Stages 1 and 3 print the same operators.** They run the same `read_csv` and `map` nodes, once for each
shuffle. Their shuffles tell them apart.

## The code, line by line

```python
def describe(plan):
    """One line per stage of plan, a list from stages(): its nodes, the stages it reads and its shuffle."""
    number, lines = {stage: i for i, stage in enumerate(plan, 1)}, []
```

**`enumerate(plan, 1)` counts from 1,** so the first stage is "stage 1", as DESIGN counts.

**The dict maps each `Stage` object to its number.**
- `Stage` defines no `__eq__` or `__hash__`, so it hashes by identity, like `Node`.
- Two stages that print the same, such as stages 1 and 3 above, are still two keys.

**The tuple assignment makes both names on one line.** The right side is evaluated first, then unpacked.

```python
    for stage in plan:
        reads = " and ".join(f"stage {number[parent]}" for parent in stage.parents)
```

**`" and ".join(...)` puts `" and "` between items, none at the ends:**
- `''` for no parents;
- `'stage 1'` for one;
- `'stage 2 and stage 4'` for a join.

**The argument is a generator expression.** `join` first turns it into a list, since it needs the total
length before copying. Record 041 found that a list comprehension would be slightly cheaper.

**A self-join prints its parent twice: `reads stage 1 and stage 1`.** That is true, since the join reads
it twice.

```python
        cut = {None: "", "hash": ", hash shuffle"}.get(stage.shuffle, ", range shuffle")
```

**A dict literal used as a lookup table.**
- **`dict.get(key, default)` returns `default` for a key the dict lacks.** That is every `sort_by` node,
  since a range shuffle is named by its sort node (explanation 057).
- **`None` and `"hash"` are hashable, and so is a `Node`, by identity.** So `get` works on any shuffle.

**The dict is built anew on every loop iteration,** which is part of record 041's 1.88× over a
hand-written formatter. Hoisting it to a module constant would save that, for a function called once
per plan.

```python
        lines.append(f"stage {number[stage]}: {stage!r}{', reads ' + reads if reads else ''}{cut}")
    return "\n".join(lines)
```

**Inside an f-string's braces, `!r` asks for `repr()`.** `{stage!r}` calls `Stage.__repr__`, giving
`read_csv -> filter -> map`.

**`{', reads ' + reads if reads else ''}` is a conditional expression inside the braces.**
- A stage with no parents prints no "reads".
- An empty `str` is false.

**Joining with `"\n"` gives no line break after the last line,** so the test compares exact strings.

```python
    def explain(self):
        """Return the plan's stages, one line each, as describe() prints them."""
        return describe(stages(self.node))
```

**`explain` plans and prints, and runs nothing.**
- **It returns a string rather than printing it,** so tests can compare it and callers can log it.
- **Like `stages`, it raises `ValueError` on a cycle.**

## The tests

**The reference job's test now ends with `job.explain()` equal to the three lines above.** That is
milestone 4's check.

**The two-shuffles test checks `describe(plan)`'s last two lines:**
- the `sort_by` stage's hash shuffle, which feeds the join;
- the join's two parents, joined by `and`.

**Five seeded bugs, all caught:**
- numbering from 0;
- a range shown as a hash;
- parents joined by a comma;
- `explain` describing only the last stage;
- leaving out "reads".

## Cost

**Record 041:** `describe` takes 3.22 µs for three stages, 1.88× a hand-written formatter.
- `explain` takes 22.38 µs, most of it planning.
- No change, since a plan is printed once.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-1b020c9 python3 work/describe_trace_1b020c9.py      # the trace above
python3 -c "
from dagrun.dag import SUM, Dataset
rows = Dataset.read_csv('access.csv', ('ts', 'method', 'path', 'status', 'ms'))
print(rows.filter(lambda r: r.status.startswith('5')).map(lambda r: (r.path, 1))
      .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])).explain())"
```

## How it fits the project

**Two of milestone 4's three checks now pass:**
- a cycle is rejected and named;
- the reference job prints three stages.

**The third is that results match a single-process reference for map, filter, group, reduce, join and
sort.** It needs the stages to run. Next:
1. **The quadratic walk of record 040 is fixed.**
2. **Each stage's narrow nodes are fused into one function per record.**
3. **The stages are run on workers.**

## Questions to reason through

1. Why does `describe` take the list from `stages` rather than a sink node? What would a caller gain
   from calling `stages` once and passing its result to both `describe` and a future runner?
2. Stages 1 and 3 of the second plan print as `read_csv -> map`. What could `describe` add to show that
   they run the same node objects? Is it worth a longer line?
3. `{stage!r}` and `repr(stage)` give the same text. What would `{stage}` give, and why? Look up what
   `object.__str__` does when a class defines only `__repr__`.
