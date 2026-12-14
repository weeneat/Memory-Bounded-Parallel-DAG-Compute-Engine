# Explanation 066: grouping and joining a hash shuffle's runs

**Commit explained:** `f13c352` "Group and join a hash shuffle's runs" (commit 181).
- **`dagrun/shuffle.py`** adds `merge_pairs`, `group_runs` and `join_groups`.
- **`tests/test_shuffle.py`** adds `ReadRunsTest`. Three map tasks write runs with `ShuffleBuffer`, and
  the readers' output must equal `group_local`'s and `join_local`'s.

## Why it exists

**A hash shuffle has two sides.**
- **The map side, explanations 062–065:** every task of a stage spills its `(key, value)` pairs into
  sorted runs, one per hash partition.
- **The reduce side:** one task per partition reads that partition's runs from every map task.
  - A `group_by_key` hands the next stage each key with all its values.
  - A `join` pairs each key's values from two such shuffles.

**This commit is the reduce side.** It must give what `run_local` gives (explanations 053–055), within
the memory cap:
- **The same groups,** each key's values in the order they came.
- **The same joined pairs.**

## A concrete input, traced

**Two map tasks each spill one run into a single partition** (`work/readers-trace-f13c352.txt`):

```
task 0 came [('b', 1), ('a', 2), ('b', 3)], spilled [('a', 2), ('b', 1), ('b', 3)]
task 1 came [('a', 4), ('c', 5), ('b', 6)], spilled [('a', 4), ('b', 6), ('c', 5)]
merge_pairs: [('a', 2), ('a', 4), ('b', 1), ('b', 3), ('b', 6), ('c', 5)]
group_runs:  [('a', [2, 4]), ('b', [1, 3, 6]), ('c', [5])]
right came [('c', 'y'), ('a', 'x'), ('ab', 'u'), ('a', 'v')], grouped [('a', ['x', 'v']), ('ab', ['u']), ('c', ['y'])]
   right gives ('a', ['x', 'v'])
   left gives ('a', [2, 4])
      yield ('a', (2, 'x'))
      yield ('a', (2, 'v'))
      yield ('a', (4, 'x'))
      yield ('a', (4, 'v'))
   left gives ('b', [1, 3, 6])
   right gives ('ab', ['u'])
   right gives ('c', ['y'])
   left gives ('c', [5])
      yield ('c', (5, 'y'))
   left is used up
join_local: [('a', (2, 'x')), ('a', (2, 'v')), ('a', (4, 'x')), ('a', (4, 'v')), ('c', (5, 'y'))]
the same, sorted by key: True
```

**What to see:**
1. **Each run is sorted by key, and its ties keep their arrival order:** task 0's `b` values are 1, then
   3.
2. **The merge puts task 0's pairs before task 1's wherever keys are equal:** `a` gives 2, then 4; `b`
   gives 1, 3, then 6.
   - So each group lists its values in the order they came: tasks in order, and each task's pairs in
     order.
   - `group_local` gives the same, reading the pairs in that order.
3. **The join reads the right side first, once.** Then for each left group:
   - it skips right groups with smaller keys (`ab`, smaller than `b`, is passed over on the way to `c`);
   - it pairs values only when the keys are equal.
   - So `b`, with no right group, gives nothing; `ab`, with no left group, gives nothing.

## The code, line by line

### `merge_pairs`

```python
def merge_pairs(paths):
    """The pairs of the sorted runs at paths as one stream in key order. Equal keys come in the order of
    paths, then of each run, so a key's values keep the order they came in."""
    return heapq.merge(*map(read_run, paths), key=KEY)
```

**`map(read_run, paths)` gives one generator per run.** Each reads its file a block at a time
(explanation 035). `*` passes them to `heapq.merge` as separate arguments.

**`heapq.merge` is a generator, written in Python in `Lib/heapq.py`.** It keeps a heap with one entry
per run: a list `[key, order, value, next]`.
- **`order`** is the run's position among the arguments.
- **`next`** is the run's `__next__` method.

**Each step works on the heap's smallest entry:**
1. it yields that entry's value;
2. it calls that run's `next` for the run's next pair;
3. it stores the new key and value in the same list;
4. `heapreplace` sinks the entry to its place.

**Lists compare item by item, so equal keys are ordered by `order`, the run's position.** That gives the
tie rule this project relies on: equal keys come out in the order of `paths`.

**`key=KEY` compares pairs by key alone.** Without it, `heapq.merge` would compare whole pairs.
- **It would then order a key's values by value,** not by arrival. That was one seeded bug: the group
  test's values fall as they came, so a merge on whole pairs reverses them.
- **Values that do not compare,** a dict for instance, would raise `TypeError`.

**`merge_runs`, from explanation 038, is the same call without a key.** The external sort compares whole
`bytes` lines.

### `group_runs`

```python
def group_runs(paths):
    """Yield (key, [value, ...]) for each key of the sorted runs at paths, in key order."""
    for key, pairs in itertools.groupby(merge_pairs(paths), KEY):
        yield key, list(map(VALUE, pairs))
```

**`itertools.groupby(iterable, key)` gathers neighbours with equal keys.**
- **It yields `(key, group)`,** where `group` is an iterator over that run of items.
- **The groups share one underlying iterator,** so a group is valid only until `groupby` moves on.
- **`list(map(VALUE, pairs))` therefore reads each group at once,** keeping only the values.

**`groupby` groups only neighbours,** so it needs its input sorted by key; the merge provides that.

**Memory:** the reader holds one block per run, plus one key's values.
- A key with ten million values is ten million items in one list.
- `run_local`'s `group_local` holds them too.
- The map-side combiner, still to come, will shrink them for `reduce`.

### `join_groups`

```python
def join_groups(left, right):
    """Yield (key, (value, other)) for each value of a left group with each other of the right group of
    the same key, as run_local's join pairs them. Both are iterators of (key, values) in key order."""
    group = next(right, None)
    for key, values in left:
        while group is not None and group[0] < key:  # right keys that no left key has
            group = next(right, None)
        if group is not None and group[0] == key:
            yield from ((key, (value, other)) for value in values for other in group[1])
```

**This is a merge-join.** Both sides are sorted by key, so one pass over each finds every match.

**`group`, the current right group, is always the first right group not yet passed over.**
- **`next(right, None)`** returns `None` instead of raising `StopIteration` when the right side is used
  up.
- **The loop advances `group` while its key is smaller than the left key.**
  - No later left key can match it, since the left keys only grow.
  - It must be a `while`, not an `if`. In the test's partition 1, the left key `k2` passes over `k12` and
    `k18`, and `k3` passes over `k24` and `k27`. A seeded `if` lost `k3`'s pairs.
- **After the loop, `group` has a key at least as large as the left key.**
  - If the keys are equal, each left value is paired with each right value.
  - If not, this left key has no right values and gives nothing, as in an inner join.

**The pairing matches `join_local`'s order within a key.**
- `join_local` walks the left pairs in order and pairs each with all the right values of its key.
- So for one key, the left values come in order, each with all the right values in order, and that is the
  order of the generator expression's two `for` clauses.
- A seeded bug that swapped the clauses was caught.

**`yield from` hands each pair of the generator expression to `join_groups`'s caller.** Record 049
measured plain nested `for` loops 3.5–3.8% faster, which is not worth a commit alone.

**Both sides must come from shuffles with the same number of partitions.**
- `place` (explanation 062) sends a key to the same partition on both sides.
- Partition p's left groups can only match partition p's right groups.
- The driver will give both sides of a join the same partition count.

**No `iter(right)`:** callers pass generators. `next()` on a list raises `TypeError` at once, so a mistake
cannot pass silently.

## Why not a hash join

**`join_local` builds a dict of the whole right side, then walks the left.** In a reduce task, that dict
would hold all of one partition's right side, and a large table can pass the memory cap.

**The merge-join holds one block per run and one key's values per side.** Both sides are already sorted
by the map side's spills, so the merge-join costs no extra sort.

## How fast

**Record 049, on the reference job's 99,375 error pairs:**
- `group_runs` took 36.39–36.84 ms with 4 runs a partition and 55.71–57.57 ms with 24.
- That is 1.92–2.31× a stable block-wise merge, which does the per-pair work in C.
- **`heapq.merge` is 203–438 ns of each pair.** Whether to replace it is the question put to the user.

## The tests

**`shuffle(pairs, partitions, stride=None)` is a helper.** It splits `pairs` among three map tasks in
order, and each task spills often:
- each `extend` gets 50 pairs, about 177 bytes each;
- the 16 KiB budget's limit, 13,107 bytes, holds 73 of them, so a second batch always spills the first.

So each run is one batch of 50, split among the partitions.

It returns each partition's paths in task order, then spill order, as the driver will.

**`test_each_partition_groups_its_keys_values_in_the_order_they_came`:**
- 600 pairs over 30 keys and 3 partitions;
- more than 3 runs per task;
- values `-i`, which fall as they come;
- the sorted groups must equal `group_local`'s (explanation 054), values in order;
- an empty path list gives no groups.

**`test_a_partition_s_groups_join_as_run_local_joins_them`:**
- left keys k0–k12, right keys k0, k3, …, k27;
- k15 to k27 are not left keys; in partition 1, `k18`, `k24` and `k27` lie between `k12` and `k3`;
- the joined pairs, stably sorted by key, must equal `join_local`'s (explanation 055).

**Nine seeded bugs, all caught:**
- the merge without a key;
- the paths reversed;
- groups of pairs, not values;
- `if` for `while`;
- `<=` for `<`;
- no `None` check in the skip;
- only the first right value;
- the `for` clauses swapped;
- an outer join.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.ReadRunsTest -v
CODE=work/code-f13c352 python3 work/readers_trace_f13c352.py   # the trace above
python3 -c "import heapq; print(list(heapq.merge([(1, 'a'), (2, 'b')], [(1, 'c')], key=lambda p: p[0])))"
python3 -c "import itertools; g = itertools.groupby('aab'); k, a = next(g); next(g); print(list(a))"  # []
```

**The last line shows a group read too late.** Advancing `groupby` empties the previous group's
iterator.

## How it fits the project

**A hash shuffle's reduce side now exists:**
- `group_by_key` reads `group_runs`;
- `join` reads `join_groups` of two partitions' groups.

**Next is the range shuffle's reader for `sort_by`.** Then come the stage tasks that run a fused stage
over these readers, and the driver.

## Questions to reason through

1. If `ShuffleBuffer.spill` sorted with a sort that is not stable, which test would fail, and why would
   `heapq.merge`'s tie rule not save it?
2. `join_groups` assumes each key appears once on each side. What would it output if `right` gave two
   groups with the key `a`, as it would if it were not grouped?
3. Why must `group_runs` copy each group into a list? Try yielding `(key, map(VALUE, pairs))` and reading
   the groups after `list(group_runs(paths))`.
