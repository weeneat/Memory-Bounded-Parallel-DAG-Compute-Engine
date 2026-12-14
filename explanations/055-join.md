# Explanation 055: joining two Datasets by key

**Commit explained:** `dcf37e3` "Join two Datasets by key" (commit 147).
- **`dagrun/dag.py`** gains `Dataset.join`, `join_local` and its `LOCAL` entry.
- **`tests/test_dag.py`** gains two tests.

## Why it exists

**DESIGN's milestone 4 cuts stages at `group_by_key`, `join` and `sort_by`.** Its check includes "join"
among the operators whose results must match a single-process reference.

**DESIGN does not define the join, so the commit takes the usual one: an inner join.** That is SQL's
`INNER JOIN`, and what Spark's `RDD.join` does for key–value records.
- **Two records with equal keys, `(k, a)` on the left and `(k, b)` on the right, give `(k, (a, b))`.**
- **Every such pair gives one record,** so a key with 2 values on the left and 3 on the right gives 6.
- **A key found on one side only gives nothing.**

## A concrete input, traced

**Explanation 053's six rows** (`work/join-trace-dcf37e3.txt`). The left side is the error rows as
`(path, status)`. The right side is the requests that took 12 ms or more, as `(path, ms)`:

```python
rows = Dataset.read_csv("work/trace-053/access.csv", ("ts", "method", "path", "status", "ms"))
errors = rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, r.status))
slow = rows.filter(lambda r: int(r.ms) >= 12).map(lambda r: (r.path, int(r.ms)))
joined = errors.join(slow)
```

**The plan is a diamond.**
- `join#6` reads `[map#3, map#5]`: the errors first, then the slow requests.
- `order` gives `[read_csv#1, filter#4, filter#2, map#5, map#3, join#6]`, so the file is read once for
  both branches.

**The two inputs:**

```
left  (errors): [('/api/items/0', '500'), ('/api/users', '503'), ('/api/items/0', '502'), ('/api/items/1', '500')]
right (slow):   [('/api/items/0', 12), ('/api/items/2', 40), ('/api/items/0', 40), ('/api/items/1', 40)]
```

**Step 1: index the right side by key.**

```
{'/api/items/0': [12, 40], '/api/items/2': [40], '/api/items/1': [40]}
```

**Step 2: walk the left side and look each key up:**

```
left '/api/items/0'   '500': rights.get -> [12, 40]
left '/api/users'     '503': rights.get -> ()
left '/api/items/0'   '502': rights.get -> [12, 40]
left '/api/items/1'   '500': rights.get -> [40]
```

**The output:**

```
[('/api/items/0', ('500', 12)), ('/api/items/0', ('500', 40)), ('/api/items/0', ('502', 12)),
 ('/api/items/0', ('502', 40)), ('/api/items/1', ('500', 40))]
```

**Why five records:**
- `/api/items/0` has 2 errors and 2 slow requests, which gives 4 records.
- `/api/items/1` gives 1.
- `/api/users` has no slow request, and `/api/items/2` has no error, so both drop out.

## The code, line by line

```python
    def join(self, other):
        """An inner join of two Datasets of (key, value) records: (key, (this value, other's value)) for
        every pair of records with equal keys. Keys found on one side only are dropped."""
        return Dataset(Node("join", [self.node, other.node]))
```

**`join` cannot use `then` (explanation 053), which gives a node one parent.** It builds the node itself
with two parents, `self`'s first.
- **The order matters:** `run_local` passes the parents' outputs in this order, so `self`'s values come
  first in each pair.
- **This is the plan's first node with two parents.** `order` and `run_local` were written for any
  number, so neither changed.

```python
def join_local(node, left, right):  # a hash join: index the right side's values by key, then walk the left
    rights = collections.defaultdict(list)
    for key, value in right:
        rights[key].append(value)
    return [(key, (value, other)) for key, value in left for other in rights.get(key, ())]
```

**A hash join has two phases.**
1. **Build:** put one side's values into a hash table by key. The first three lines are
   `group_local`'s loop from explanation 054.
2. **Probe:** look each record of the other side up in the table.

**Its cost is linear in what it touches:** each right record once, each left record once, and each
output record once.
- **A nested-loop join compares every left record with every right record.** That is |left| × |right|
  comparisons: 100 × 32 = 3,200 in the first test, and 99,375 × 300 ≈ 30 million in record 038.
- **A sort-merge join sorts both sides by key, then walks them together.** PROGRESS entry 147 rejected
  it: it needs comparable keys and two sorts, and DESIGN asks only that a join cut a stage.

**A comprehension with two `for` clauses is two nested loops, the first outermost.** It is the same as:

```python
out = []
for key, value in left:
    for other in rights.get(key, ()):
        out.append((key, (value, other)))
```

**So the output keeps the left side's order,** and within one left record, the right side's order.

**`rights.get(key, ())` returns the key's list, or an empty tuple when the key is missing.**
- **Iterating `()` gives nothing,** so a left record without a match adds no output. That is what makes
  the join inner.
- **`get` never calls `defaultdict`'s `__missing__`.** So probing adds no empty lists to the table.
  The trace's step 4 shows its keys unchanged after the walk.
- **`rights[key]` would have added one per unmatched left key.**

**Each output is a tuple holding a tuple, `(key, (value, other))`.**
- Record 038 found that CPython tracks such a tuple for the cyclic collector when it is created.
- A flat tuple of `str` and `int` it does not track.
- So 2,000 join outputs start a collection where 2,000 `(path, 1)` pairs do not.

```python
         "join": join_local,
```

**`run_local` calls `LOCAL[node.op](node, *(results[parent] for parent in node.parents))`.** For a join,
that is `join_local(node, left_output, right_output)`.

## A self-join

**`items0.join(items0)` makes a node whose parents are `[filter#8, filter#8]`, the same node twice:**

```
input  [('/api/items/0', 12), ('/api/items/0', 40)]
output [('/api/items/0', (12, 12)), ('/api/items/0', (12, 40)), ('/api/items/0', (40, 12)), ('/api/items/0', (40, 40))]
```

**`graphlib` counts the repeated parent twice:** `join#9` starts with 2 predecessors.
- When `filter#8` is done, `done` lowers the count once for each time `join#9` appears in its successor
  list, twice.
- So the join becomes ready once, after its only parent, and `order` gives `[read_csv#1, map#7,
  filter#8, join#9]`.

**`run_local` then passes `results[filter#8]` twice.** `join_local` indexes the list and walks the same
list. A key with n values gives n × n records.

## The tests

**`test_join_pairs_every_left_value_with_every_right_value_of_the_same_key`**
- The left side is the 100 error rows as `(path, status)`. The right side is the 32 rows over 80 ms as
  `(path, ms)`.
- **The expected result is a nested-loop join,** `[... for lk, lv in left for rk, rv in right if lk ==
  rk]`. It compares every pair, so it shares no hashing with the code under test.
- **Both are sorted before comparing,** since a join promises no order.
- **The data must exercise the join's cases.** `len(nested) > len(left) > len(joined keys) > 1` holds,
  with 1,088 > 100 > 2 > 1:
  - keys repeat, so there are more outputs than left records;
  - some left keys find no match, since only 2 of the left's 7 keys remain;
  - more than one key joins.

**`test_a_dataset_joined_with_itself_pairs_each_key_s_values_with_each_other`**
- It takes the 20 rows whose timestamps end in `0Z`. Their paths repeat 1, 1, 2, 3, 6 and 7 times.
- The self-join must give 1 + 1 + 4 + 9 + 36 + 49 = 100 records, including `(k, (v, v))` for every
  input.
- The counts are pinned, so the test cannot pass on a filter that leaves one value per key.

**Five seeded bugs, all caught:**
- a left outer join, `(None,)` for a missing key;
- the first match only;
- the pair's sides swapped;
- the index keeping only the last value per key;
- `join` reading `self` twice.

## Cost

**Record 038:** the diamond job above, scaled to the 16 MiB slice, takes 424.05 ms in `run_local`.
- **That is 1.96× the cheapest CPython found.**
- **The join alone takes 35.41 ms for 99,375 outputs.** That is 1.02× a plain dict lookup, which only
  works because the counts' keys are unique.
- **Nearly half of that is collections of the nested output tuples.**

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-dcf37e3 python3 work/join_trace_dcf37e3.py      # the trace above
python3 work/tuple_tracking_check.py                            # which tuples the collector tracks
```

## How it fits the project

**Every operator in DESIGN's API now has a local reference except `write`.**

**For the parallel join, the planner will cut a stage at the join.**
- Both sides will be shuffled by the same `zlib.crc32` of the key into the same partitions, as
  `aggregate` shuffles its one side (explanations 044 and 048).
- Each reduce task then holds matching keys from both sides, and can run this same hash join on its
  partition.

## Questions to reason through

1. `errors.join(slow)` and `slow.join(errors)` hold the same pairs. How do their records differ, and which
   side does each index? Record 038 measured both directions; why was the difference only 1.66 ms?
2. If `join_local` used `rights[key]` instead of `rights.get(key, ())`, the output would not change.
   What would, and why would it matter for a long-running reduce task?
3. In a self-join, a key with 1,000 values gives a million records. Which records in DESIGN's access log
   could make that happen in a join on `path`? What would that do to a reduce task's memory budget?
