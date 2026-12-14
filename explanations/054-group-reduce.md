# Explanation 054: grouping and reducing by key

**Commit explained:** `a9dbff9` "Group and reduce records by key" (commit 144).
- **`dagrun/dag.py`** gains `SUM`, `Dataset.group_by_key`, `Dataset.reduce`, `group_local` and two
  `LOCAL` entries.
- **`tests/test_dag.py`** gets new test rows and two tests.

## Why it exists

**The middle of DESIGN's reference job is `.map(lambda r: (r.path, 1)).group_by_key().reduce(SUM)`.**
DESIGN adds: "`SUM` is associative and commutative, so it also runs as a map-side combiner."

**Milestone 4's check includes "group" and "reduce"** in the operators whose results must match a
single-process reference.

**This commit adds both operators to the API, and to the reference `run_local`** (explanation 053).

## A concrete input, traced

**DESIGN's whole reference job on explanation 053's six rows** (`work/group-trace-a9dbff9.txt`):

```python
job = (Dataset.read_csv("work/trace-053/access.csv", ("ts", "method", "path", "status", "ms"))
       .filter(lambda r: r.status.startswith("5"))
       .map(lambda r: (r.path, 1))
       .group_by_key().reduce(SUM)
       .sort_by(lambda kv: (-kv[1], kv[0])))
```

**The plan is a chain of six nodes,** `[read_csv#1, filter#2, map#3, group_by_key#4, reduce#5,
sort_by#6]`. Then:

```
filter#2       -> the 4 rows with status 500, 503, 502, 500
map#3          -> [('/api/items/0', 1), ('/api/users', 1), ('/api/items/0', 1), ('/api/items/1', 1)]
group_by_key#4 -> [('/api/items/0', [1, 1]), ('/api/users', [1]), ('/api/items/1', [1])]
reduce#5       -> [('/api/items/0', 2), ('/api/users', 1), ('/api/items/1', 1)]
sort_by#6      -> [('/api/items/0', 2), ('/api/items/1', 1), ('/api/users', 1)]
```

**`group_by_key` makes one record per key.**
- **The keys come in the order each was first seen:** `/api/items/0` from row 1, `/api/users` from
  row 3, `/api/items/1` from row 6.
- **The values come in the order they came.**

**`reduce(SUM)` folds each list into its total.**

**The sort puts the largest count first,** and breaks the tie between the two 1s by path.

**A fold that is not commutative shows the order.** Mapping instead to `(path, int(ms))`, then
reducing with a subtraction that prints each call:

```
(path, ms) groups: [('/api/items/0', [12, 40]), ('/api/items/2', [40]), ('/api/users', [7, 3]), ('/api/items/1', [40])]
reduce on [12, 40]:   fn(12, 40) = -28
reduce on [5, 3, 1]:  fn(5, 3) = 2, then fn(2, 1) = 1; from the right it would be 5 - (3 - 1) = 3
reduce on [7]:        7, with no call
reduce on []:         TypeError: reduce() of empty iterable with no initial value
```

## The code, line by line

```python
import functools
import operator
...
SUM = operator.add  # associative and commutative, so a planner may also fold it map-side
```

**`operator.add` is the `+` operator as a function,** written in C: `operator.add(2, 3) == 5`.

**Naming it `SUM` gives the reference job its spelling,** and gives the planner something to recognize.
`reduce`'s node keeps the function in `args["fn"]`, and `fn is SUM` is a cheap, exact test.

**Why associative and commutative matter:**
- **Associative:** `(a + b) + c == a + (b + c)`. Partial sums can be added in any grouping.
- **Commutative:** `a + b == b + a`. They can be added in any order.

**Together, these let each map task fold its own pairs into partial sums.** The reduce side then adds
the partials in whatever order the runs arrive, and the total is the same as folding all values in one
list. That is the combiner of explanations 044–046.

**Subtraction has neither property.** `(5 - 3) - 1 = 1`, but `5 - (3 - 1) = 3`. A planner must not
combine it map-side.

```python
    def group_by_key(self):
        """(key, value) records as one (key, [its values in the order they came]) record per key."""
        return self.then("group_by_key")
```

**Like `map` and `filter`, it adds a node through `then`** (explanation 053). It has no arguments, so the
node's `args` is `{}`.

**The docstring promises values in the order they came.** It promises nothing about the order of the
keys. The parallel engine will hash keys into partitions, as `aggregate` does, so the order of its keys
will differ from this one's.

```python
    def reduce(self, fn):
        """Each (key, values) record as (key, its values folded by fn from the left)."""
        return self.then("reduce", fn=fn)
```

**`reduce` works on any Dataset of `(key, values)` records,** not only on `group_by_key`'s output.
- The planner can still recognize the pattern `group_by_key` then `reduce`, from the node and its
  parent.
- PROGRESS entry 144 rejected a separate grouped class that alone would offer `reduce`.

```python
def group_local(node, records):
    groups = collections.defaultdict(list)
    for key, value in records:
        groups[key].append(value)
    return list(groups.items())
```

**`collections.defaultdict(list)` is a dict that makes missing values itself.**
- `groups[key]` on a missing key calls `list()`, stores the new empty list under `key`, and returns it.
- `.append(value)` then adds to it.
- A plain dict would raise `KeyError` there. The trace's step 2 shows both.

**`for key, value in records` unpacks each record into two names.**
- A record of the wrong length raises `ValueError` ("too many values to unpack").
- One that is not iterable at all, such as an `int`, raises `TypeError`.
- Either way, grouping something that is not a pair fails loudly.

**`list(groups.items())` gives `(key, list)` pairs.**
- Dicts keep insertion order since Python 3.7, so keys come in first-seen order.
- Each list keeps its values in input order, since `append` adds at the end.

**No list is ever empty.** A key exists only because a value arrived.

```python
         "group_by_key": group_local,
         "reduce": lambda node, records: [(k, functools.reduce(node.args["fn"], vs)) for k, vs in records]}
```

**`functools.reduce(fn, vs)` folds from the left:** `fn(fn(fn(v1, v2), v3), v4)`, and so on.
- With one value, it returns that value without calling `fn`.
- With none, it raises `TypeError`, which `group_local`'s lists never trigger.

**Both `functools.reduce` and `operator.add` are C,** so folding costs no Python frame per value.
Record 037 measured 12.4 ns a value.

## The tests

**The rows changed.**
- **Statuses now cycle through 200, 404, 500 and 503,** so half the rows are errors and the filter
  really filters.
- **Paths are `/api/items/{i.bit_length()}`.**
  - `int.bit_length()` is the number of bits needed to write `i`: 0 for 0, 1 for 1, 2 for 2–3, 3 for
    4–7, and so on, up to 8 for 128–199.
  - So path k holds the rows from 2^(k−1) up to 2^k, doubling each time.
  - Errors are the rows with `i % 4` of 2 or 3. That gives the paths 2, 2, 4, 8, 16, 32 and 36 errors.
  - The counts differ, which tests the sort key's first part. The two 2s test its tie-break by path.

**The first test's expected row status became `"200"`,** row 0's new status.

**`test_group_by_key_and_reduce_count_errors_per_path_as_the_reference_job_does`** runs DESIGN's job. It
compares the result with a `collections.Counter` of the error rows' paths, sorted the same way. It also
pins the counts at `[2, 2, 4, 8, 16, 32, 36]`, so the data cannot quietly lose its spread.

**`test_a_group_keeps_its_values_in_order_and_reduce_folds_them_from_the_left`** uses `(path, ms)` pairs.
- **It checks the groups against a plain loop.** Both are sorted, because key order is not promised.
- **It checks `reduce(operator.sub)` against `ms[0] - sum(ms[1:])`.** That is what a left fold of
  subtraction equals, written without `reduce`, so the test does not repeat the code it checks.

**Six seeded bugs, all caught:**
- values reversed in each group;
- only the last value kept;
- the fold run over the reversed list;
- the fold dropping the first value;
- every key put in one group;
- `SUM` as `max`.

## Cost

**Record 037:** DESIGN's reference job takes 322.2 ms in `run_local` over the 16 MiB slice.
- **That is 3.03× a `Counter` of the paths.**
- **Grouping and reducing take 5.74 ms of it,** 1.8%.
- **Folding pairs one by one in a Python loop took 7.90 ms.**
  - In one process, a combiner saves memory, one partial per key instead of every value, rather than
    CPU time.
  - Record 032 measured what it saves in the parallel engine: 576 runs down to 16, and worker peaks
    from about 67 MiB to 16 MiB.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-a9dbff9 python3 work/group_trace_a9dbff9.py      # the trace above
python3 -c "
import functools, operator
print(functools.reduce(operator.sub, [5, 3, 1]), functools.reduce(lambda a, b: b - a, [1, 3, 5]))"
```

The last line prints `1 3`: the left fold, then question 2's fold.

## How it fits the project

**All the reference job's operators but `write` now exist.**
- **`join` and `write` come next.**
- **Then the planner.**
  1. **It fuses `read_csv → filter → map` into one function per record.**
  2. **It cuts a stage at `group_by_key`,** whose shuffle `aggregate`'s combiner can serve when `reduce`
     follows with `SUM`.
  3. **It cuts another at `sort_by`.**

## Questions to reason through

1. `max` is associative and commutative too. If a pipeline ends in `.group_by_key().reduce(max)`, what
   would a planner need, beyond `fn is SUM`, to fold it map-side? Where does `dagrun/aggregate.py`
   already list such folds?
2. `functools.reduce(lambda a, b: b - a, [1, 3, 5])` gives 3. Write out its two calls, and show that it
   is the right fold `5 - (3 - 1)` of the list `[5, 3, 1]`. How could a user get a right fold from
   `group_by_key`'s lists, using only `map`?
3. `group_local` keeps every value of every key until `reduce` runs. Record 037's 16 MiB slice has
   99,375 errors. Scaled to record 032's 2 GiB log, about how many list slots would the reference job's
   group hold, and how many MB at 8 bytes a slot? Why does the parallel engine not have this problem for
   `SUM`?
