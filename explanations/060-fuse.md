# Explanation 060: fusing a stage's narrow operators

**Commit explained:** `14827e2` "Fuse a stage's narrow operators" (commit 163).
- **`dagrun/dag.py`** gains `STEP` and `fuse`.
- **`tests/test_dag.py`** gains a test that checks a fused stage against `run_local` and checks how far
  it reads.

## Why it exists

**DESIGN's milestone 4 is to "fuse narrow operators into one pass per partition".**
- **`stages` (explanation 057) decided which nodes run together.** This commit decides how they run.

**`run_local` runs one operator at a time over a whole list** (explanation 053).
- `read_csv` builds a list of every `Row`.
- `filter` builds a second list.
- `map` builds a third.
- Each list holds a whole partition, and the next operator reads it back from memory.

**A fused stage passes one record at a time through every operator.** It holds one `Row`, not a
partition of them.

## A concrete input, traced

**DESIGN's reference job over the 6-row sample `work/trace-053/access.csv`.** The file ends with an empty
line, so its text splits into 8 strings, the last two empty.

**The trace prints each line as the stage reads it, and each call of the user's functions**
(`work/fuse-trace-14827e2.txt`):

```
stage 1: read_csv -> filter -> map; its input is 8 strings, the last ''
fuse(first)(lines) returned map <map object at 0x7f73a825c080>; nothing is read yet
   read line 0: '2026-12-07T10:00:00Z,GET,/api/items/0,500,12'
      filter: status '500' -> True
      map: -> ('/api/items/0', 1)
   -> out: ('/api/items/0', 1)
   read line 1: '2026-12-07T10:00:01Z,GET,/api/items/2,200,40'
      filter: status '200' -> False
   read line 2: '2026-12-07T10:00:02Z,POST,/api/users,503,7'
      filter: status '503' -> True
      map: -> ('/api/users', 1)
   -> out: ('/api/users', 1)
   ...
   read line 6: ''
   read line 7: ''
stage 1 gave [('/api/items/0', 1), ('/api/users', 1), ('/api/items/0', 1), ('/api/items/1', 1)]
```

**Three things to see:**
1. **Calling the fused function reads nothing.** It returns a `map` object, an iterator. Work starts
   only when something asks it for a record.
2. **Each line goes through the filter and, if kept, the map, before the next line is read.** Line 1
   fails the filter, so the iterator reads line 2 without returning anything.
3. **The two empty lines are read and dropped.** They reach neither the filter nor the map.

**Stage 2 is `group_by_key → reduce`.** Its input is the shuffle's groups; here the trace makes them with
`group_local`:

```
stage 2: group_by_key -> reduce; its input, the shuffle's groups: [('/api/items/0', [1, 1]), ('/api/users', [1]), ('/api/items/1', [1])]
stage 2 gave [('/api/items/0', 2), ('/api/users', 1), ('/api/items/1', 1)]
stage 3: sort_by; fuse(third) returns its input unchanged: True
```

**Fusing covers only the narrow nodes after a wide head.**
- The wide node's own work comes from the shuffle: the groups, the joined pairs, or the sorted run.
- Stage 3 has no narrow nodes, so its function returns what it is given.

## The code, line by line

```python
STEP = {"map": map, "filter": filter,  # each narrow operator as a lazy iterator: map(fn, records) and so on
        "reduce": lambda fn, records: ((key, functools.reduce(fn, values)) for key, values in records)}
```

**Each entry takes the user's function and an iterable of records, and returns an iterator of the
operator's output.**

**`map` and `filter` are the builtins.**
- In Python 3 each returns an iterator: `map(fn, records)` computes `fn(record)` only when asked for its
  next item.
- `filter(fn, records)` asks `records` for items until `fn(item)` is true, then returns that item.
- Both are written in C, so passing a record along costs no Python frame. Only the user's function
  runs bytecode.

**`reduce` has no builtin of this shape, so it is a lambda that returns a generator expression.**
- It folds each record's values from the left, as `run_local`'s `reduce` does (explanation 054).
- `fn` is the lambda's parameter, so each generator keeps the `fn` it was made with.

```python
def fuse(stage):
    """Return one function from the stage's input to its output, both iterables of records: lines of the
    file for a read_csv stage, else its wide node's output. Each record goes through every narrow node
    before the next is read, so the stage is one pass that holds one record at a time."""
    head, narrow = stage.nodes[0], stage.nodes[1:]
```

**`stage.nodes` runs head first** (explanation 057). `narrow` is everything after the head.

**`stages` only ever puts narrow nodes after a head.**
- A wide node always starts a stage.
- `read_csv` has no parents, so it is always a head.

**`fuse` returns a function rather than running the stage.** The same stage will run on many
partitions, each with its own input. Building `run` once per stage keeps the per-partition work to
building the iterators.

```python
    def run(records):
        if head.op == "read_csv":  # empty lines are skipped, as a map task skips them
            records = (head.args["row"]._make(line.split(",")) for line in records if line)
```

**`run` is a closure.** It reads `head` and `narrow` from `fuse`'s frame, kept alive in cells after
`fuse` returns.

**For a `read_csv` stage, the input is lines, so the first step parses each into a `Row`.** It does what
`read_local` does, one line at a time:
- **`line.split(",")`** gives the five fields.
- **`Row._make(fields)`** makes the namedtuple from a sequence. Record 036 measured it 29 ns a row cheaper
  than `Row(*fields)`.
- **`if line`** drops empty lines: an empty string is false.

**`records = (... for line in records ...)` reads like a loop that refers to itself. It is not one.**
- A generator expression evaluates its first `for`'s iterable when it is created: the old `records`,
  the list of lines.
- It passes that iterable to the generator as an argument; the bytecode below names it `.0`.
- Only then is the name `records` rebound to the new generator.

```python
        for node in narrow:
            records = STEP[node.op](node.args["fn"], records)
        return records
    return run
```

**Each narrow node wraps the iterator before it.** For the reference job's first stage, `run` returns
`map(path_one, filter(is_error, <the parse generator>))`.

**Asking that `map` for a record makes the request travel down the chain:**
1. `map` asks `filter` for an item.
2. `filter` asks the parser.
3. The parser asks the list of lines for one.

Each answer travels back up. That is the trace's order.

**`node.args["fn"]` is evaluated in the loop, when the chain is built, and handed to `map` or `filter`.**
So each iterator holds its own function. A generator expression that read `node` when it ran would see
only the loop's last node. Question 1 asks about that.

**`run` returns the iterator without consuming it.** The caller decides:
- the test calls `list(...)`;
- a map task will feed it to a shuffle writer;
- the last stage will feed it to the output.

## The bytecode of the parse

**`work/fuse_dis_14827e2.py` disassembles the generator expression** (CPython 3.14.4,
`work/fuse-dis-14827e2.txt`). Its free variable is `head`. The loop for one line is:

```
 L2:     FOR_ITER                63 (to L5)        # next line from .0, the list of lines
         STORE_FAST_LOAD_FAST    17 (line, line)
         TO_BOOL                                   # if line
 L3:     POP_JUMP_IF_TRUE         3 (to L4)
         NOT_TAKEN
         JUMP_BACKWARD           12 (to L2)        # an empty line: back for the next
 L4:     LOAD_DEREF               2 (head)         # head, from the closure's cell
         LOAD_ATTR                0 (args)         # head.args
         LOAD_CONST               0 ('row')
         BINARY_OP               26 ([])           # head.args["row"]
         LOAD_ATTR                3 (_make + NULL|self)
         LOAD_FAST_BORROW         1 (line)
         LOAD_ATTR                5 (split + NULL|self)
         LOAD_CONST               1 (',')
         CALL                     1                # line.split(",")
         CALL                     1                # Row._make(fields)
         YIELD_VALUE              0                # hand the Row up the chain, and pause
         RESUME                   5
         POP_TOP
         JUMP_BACKWARD           65 (to L2)
```

**After 5,000 rows, `dis(..., adaptive=True)` shows what the specializing interpreter made of it.**
- **Specialized:**
  - `LOAD_ATTR_INSTANCE_VALUE` (args);
  - `BINARY_OP_SUBSCR_DICT` (["row"]);
  - `LOAD_ATTR_METHOD_NO_DICT` (split);
  - `CALL_BOUND_METHOD_EXACT_ARGS` (the call of `_make`).
- **Not specialized: `LOAD_ATTR 3 (_make + NULL|self)`.**
  - `_make` is a classmethod found on a class.
  - Each lookup calls the classmethod's `__get__`, which builds a new bound method object:
    `Row._make is Row._make` is `False`.

**So every row pays four lookups and one allocation before it parses anything.** Record 043 measured
looking `_make` up once, before the generator, at 43.8 ns a row less: 15.3 ms of the stage's 198. That
is the next commit.

## Why the fused stage runs no garbage collections

**CPython's cycle collector runs when the count of tracked objects grows by 2,000** (record 036's
threshold; in 3.14 the count is of objects actually tracked, gh-139951).
- **A namedtuple is tracked.**
- **`run_local` keeps all 348,218 `Row`s of the 16 MiB slice in a list,** so the count passes the
  threshold every 2,000 rows: 174 collections, 66.67 ms (record 043).
- **The fused stage frees each `Row` as soon as the filter rejects it or the map has used it.** Freeing a
  tracked object takes it off the count, so the count stays near zero.
- **The output tuples, `(str, int)`, are not tracked when they are created** (3.14.1).

**Peak memory follows the same pattern:**
- the fused stage, 48.2 MiB, the read's own;
- the lists, 149.1 MiB.

## The test

```python
rows = Dataset.read_csv(self.path, self.columns)
errors = rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, int(r.ms)))
grouped = errors.group_by_key()  # a left fold by subtraction, so the values' order shows
totals = grouped.reduce(operator.sub).map(lambda kv: (kv[0], -kv[1])).filter(lambda kv: kv[1] > 99)
first, second = stages(totals.node)
```

**The plan has two stages:**
- `read_csv → filter → map`;
- `group_by_key → reduce → map → filter`.

The second ends with a map and a filter after the reduce, so all three entries of `STEP` run.

**`operator.sub` folds `a − b − c …`.** Folding in another order would give another number, which
`sum` would hide.

**The 200 test rows give seven groups.** The map negates each total; the filter keeps four:
`/api/items/5` to `/api/items/8`, with 160, 708, 1,404 and 1,976. So the filter keeps some groups and
drops others.

```python
with open(self.path, encoding="utf-8", newline="") as f:
    lines = f.read().split("\n")
self.assertEqual(list(fuse(first)(lines)), run_local(errors.node))
self.assertEqual(list(fuse(second)(run_local(grouped.node))), run_local(totals.node))
```

**The lines are read as `read_local` reads them.** Each stage's output must equal `run_local`'s for the
same nodes, record for record and in order. Stage 2's input is `run_local`'s groups, standing in for
the shuffle.

```python
read = []
out = fuse(first)(read.append(line) or line for line in lines)  # notes each line as it is read
self.assertEqual(next(out), run_local(errors.node)[0])
self.assertEqual(read, lines[:3])  # rows 0 and 1 are not errors, so row 2 gives the first record
```

**This checks laziness.**
- **`read.append(line)` returns `None`, so `None or line` gives `line`.** The generator passes each
  line on, and notes it on the way.
- **`next(out)` asks for one record.** Rows 0 and 1 have statuses 200 and 404, and row 2 has 500, so
  exactly three lines must have been read.
- **A stage that built a list at any step would have read all 202 lines first.**

**Seven seeded bugs, all caught by this test:**
- parsing into a list;
- keeping empty lines, where `_make` then raises `TypeError`;
- making each step a list;
- skipping the first narrow node;
- running the narrow nodes in reverse;
- folding from the right;
- `filter` mapped to `map`.

## Cost

**Record 043, the reference job's first stage on the 16 MiB slice:** 198.20 ms.
- Against `run_local`: 321.92 ms.
- Against the same steps as lists: 292.06 ms.
- 0 collections against 174.
- A 48.2 MiB peak against 149.1.
- **Gaps:** 41.4× the estimated ideal of 4.79 ms; 1.88× a comprehension that builds no `Row`s.

**A hand-written generator would gain 5.1 ms,** so chaining the C builtins costs little.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-14827e2 python3 work/fuse_trace_14827e2.py     # the trace above
CODE=work/code-14827e2 python3 work/fuse_dis_14827e2.py       # the bytecode, plain and specialized
python3 -c "
m = map(print, [1, 2])
print('nothing printed yet:', m)
next(m)"                                                       # prints 1 only when asked
```

## How it fits the project

**Each stage now has one function from its input to its output.** What remains for milestone 4 is
running stages on partitions:
1. **Map tasks** read a byte range's lines, run a stage's function, and cut its output by the stage's
   shuffle into runs.
2. **Reduce tasks** merge their runs into the next stage's input: groups, joined pairs or sorted
   records.
3. **The coordinator** starts each stage after the stages it reads.

**The result must equal `run_local`'s,** the third of milestone 4's checks.

## Questions to reason through

1. Suppose `fuse`'s loop built each map as `records = (node.args["fn"](r) for r in records)`. A stage
   with two maps, `len` then `str`, would then give wrong output. Why? Which part of a generator
   expression is evaluated at once, and which waits?
2. The fused stage ran no collections because its outputs are untracked tuples. If the map returned
   `[r.path, 1]`, a list, how many collections would the 99,375 records cause, and why?
3. Which of the seven seeded bugs would still pass if the laziness check compared only `next(out)` and
   not `read`?
