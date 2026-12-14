# Explanation 061: looking `_make` up once per partition

**Commit explained:** `ef5fda1` "Look _make up once per partition" (commit 166).
- **`dagrun/dag.py`** changes `fuse`'s parse: one line added, one changed.
- **No test changes.** The behaviour is the same, so explanation 060's test still covers it.

## Why it exists

**Explanation 060 showed the parse's loop doing four lookups for every line before parsing anything:**
`head`, `.args`, `["row"]` and `._make`.
- **The last stays generic even after the interpreter specializes the loop.** `_make` is a classmethod
  found on a class, and each lookup builds a new bound method.
- **Record 043 measured looking it up once instead at 43.8 ns a row less:** 15.3 ms of the stage's 198.

## A concrete input, traced

**The 6-row sample `work/trace-053/access.csv`, through a `read_csv` stage**
(`work/make-once-trace-ef5fda1.txt`):

```
generator fuse.<locals>.run.<locals>.<genexpr>; free variables ('make',); make = <bound method Row._make of <class 'dagrun.dag.Row'>>
each lookup of Row._make builds a new method: Row._make is Row._make -> False
   Row(ts='2026-12-07T10:00:00Z', method='GET', path='/api/items/0', status='500', ms='12'); make is the same object: True
   ...
   Row(ts='2026-12-07T10:00:05Z', method='GET', path='/api/items/1', status='500', ms='40'); make is the same object: True
```

**What the trace shows:**
- **The generator's only free variable is now `make`.** Before, it was `head`.
- **`make` holds one bound method, made once, when `run` was called.**
- **After every row, the generator's `make` is still that object.** The trace reads it while the
  generator is paused, through `gi_frame.f_locals`.
- **The `Row`s are the ones `read_local` gives,** as the unchanged test checks.

**The loop's work for one line is now:**

```
 L4:     LOAD_DEREF               2 (make)         # the bound method, from the cell
         PUSH_NULL
         LOAD_FAST_BORROW         1 (line)
         LOAD_ATTR                1 (split + NULL|self)
         LOAD_CONST               0 (',')
         CALL                     1                # line.split(",")
         CALL                     1                # make(fields)
         YIELD_VALUE              0
```

**After 5,000 rows,** every instruction that can be specialized is:
- `LOAD_ATTR_METHOD_NO_DICT`;
- `CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS`;
- `CALL_BOUND_METHOD_EXACT_ARGS`.

**What the change removed:** `LOAD_ATTR args`, `LOAD_CONST 'row'`, `BINARY_OP []` and the generic
`LOAD_ATTR _make`, with its new method object for every row.

## The code, line by line

```python
        if head.op == "read_csv":  # empty lines are skipped, as a map task skips them
            make = head.args["row"]._make  # once, not per line: each lookup binds a new method (record 043)
            records = (make(line.split(",")) for line in records if line)
```

**`make = head.args["row"]._make` runs once per call of `run`,** so once per partition.

**What the lookup does:**
1. `head.args["row"]` is the namedtuple class `Row`.
2. Asking a class for `_make` finds a `classmethod` object in its dictionary.
3. Python calls that object's `__get__(None, Row)`, a descriptor, which returns a bound method.
4. A bound method is a small object that holds the function and its first argument, here `Row`. Calling
   `make(fields)` calls `_make(Row, fields)`.

**`make` is a local of `run` that the generator expression reads,** so CPython keeps it in a cell. The
generator loads it with `LOAD_DEREF`: one indexed load, with no dictionary lookup.

**Why the old line could not be specialized away:**
- Specializing replaces an instruction with one that assumes what it saw last time.
- It does not specialize this lookup, a classmethod found on a class. The adaptive listing in
  explanation 060 left that `LOAD_ATTR` generic.
- So each row ran the full lookup, and allocated and freed a method object.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v                          # the behaviour is unchanged
CODE=work/code-ef5fda1 python3 work/make_once_trace_ef5fda1.py   # the trace and bytecode above
python3 -c "
import collections
Row = collections.namedtuple('Row', 'a b')
print(Row._make is Row._make, Row._make.__func__ is Row._make.__func__)"   # False True
```

## Cost

**Record 044 ran record 043's probes on the old and new code in turn, twice each.**
- **The parse lost 15.16 and 14.78 ms,** 42–44 ns a row, as predicted.
- **The fused first stage fell from 199.89–201.49 ms to 183.34–185.84 ms.** That is 1.73–1.75× the
  practical, and 38.3–38.8× the estimated ideal.

## How it fits the project

**The fused stage's remaining cost over the practical is the API's:**
- about 188 ns a row to make each `Row`;
- about 70 ns to call the user's filter.

**Next, stages run on partitions:**
1. map tasks run a stage's function over a byte range and shuffle its output;
2. reduce tasks merge it into the next stage's input.

## Question to reason through

1. `make` is looked up when `run` is called, not when `fuse` is. Suppose a stage ran on 1,000
   partitions. How many bound methods would each choice make? Why might looking it up in `fuse` still
   be wrong if a `Node`'s `args` could change between planning and running?
