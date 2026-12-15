# Explanation 073: sending a last stage's `Row`s as tuples

**Commit explained:** `808454e` "Send a last stage's Rows from workers as tuples" (commit 202).
- **`dagrun/execute.py`:**
  - `work` gains `pack`, which the pool's handler sets;
  - the new `unpack` rebuilds `Row`s in the coordinator.
- **`tests/test_execute.py`** checks both, with `Row`'s own pickling made to fail.

## Why it exists

**Record 055 found that collecting `Row`s on 4 workers was slower than in one process:** 1,270 ms
against 782 ms for 399,678 rows.
- Each `Row` pickles as a call to `_row` (explanation 072).
- **Pickling** calls the `__reduce__` lambda once per row, in the worker.
- **Unpickling** calls `_row` once per row, in the coordinator, one row after another.

**A plain tuple pickles in C alone,** so sending the rows as tuples avoids both calls.

## A concrete input, traced

**One task over the whole six-row file, for the plan `logs.filter(errors)`**
(`work/pack-trace-808454e.txt`):

```
work(plan, task)            -> a list of 5 Rows
work(plan, task, pack=True) -> (('ts', 'method', 'path', 'status', 'ms'), [('10:00', 'GET', '/a', '500', '7'),
                                 ('10:02', 'GET', '/a', '503', '5'), …, ('10:05', 'GET', '/d', '503', '4')])
pickle of plain: 272 bytes, 5 REDUCE, 1 STACK_GLOBAL
pickle of packed: 216 bytes, 0 REDUCE, 0 STACK_GLOBAL
    0: \x80 PROTO      5
    2: \x95 FRAME      167
   11: (    MARK
   12: \x8c     SHORT_BINUNICODE 'ts'
   …                                              'method', 'path', 'status', 'ms'
   42: t        TUPLE      (MARK at 11)
   43: ]    EMPTY_LIST
   44: (    MARK
   45: (        MARK
   46: \x8c         SHORT_BINUNICODE '10:00'
   …                                              'GET', '/a', '500', '7'
   70: t            TUPLE      (MARK at 45)
   …                                              four more rows, each MARK, 5 strings, TUPLE
  175: e        APPENDS    (MARK at 44)
  176: \x86 TUPLE2
  177: .    STOP
unpack(packed) -> 5 records, all Rows of the class: True, equal to work's: True
errors.collect(workers=2) -> 5 Rows of the class: True
```

**Reading it:**
1. **Without `pack`, the task returns its 5 `Row`s.** Their pickle holds 5 `REDUCE`s, one call to `_row`
   per row.
   - **One `STACK_GLOBAL`** looks up `_row` once.
   - **The later rows** fetch it from the pickle's memo.
2. **With `pack`, it returns the columns once and the rows as plain tuples.**
   - The pickle is a tuple of 5 strings, then a list of 5 tuples, which the C unpickler builds directly.
   - It is 56 bytes smaller, since no row carries the call's opcodes.
3. **`unpack` rebuilds 5 `Row`s** of `read_csv`'s class, equal to the task's own records.
4. **`collect` on 2 workers** returns `Row`s of that class, as before, now by this route.

## The code, line by line

### `work`

```python
def work(plan, task, pack=False):
    number, given, prefix, budget, partitions = task
    records = run_task(plan[number], given, prefix, budget, partitions)
    kind = type(records[0]) if pack and plan[number].shuffle is None and records else None
    if kind in ROWS.values() and all(type(record) is kind for record in records):
        return kind._fields, list(map(tuple, records))
    return records
```

**`kind` is the class of the first record, but only when packing is possible:**
- **`pack`:** we are on a worker;
- **`shuffle is None`:** this is the last stage, whose result is a list of records, not `(runs, sample)`;
- **`records`:** the list is not empty, so `records[0]` exists.

**`and` stops at the first false operand,** so `records[0]` is never read from an empty list.

**`kind in ROWS.values()` asks whether it is one of `read_csv`'s `Row` classes.**
- A class compares equal only to itself, so this is a scan of a few classes for one that is `kind`.
- **`None` is in no dictionary's values,** so a task that cannot pack falls through.

**`all(type(record) is kind for record in records)` checks every record.**
- A map may return a `Row` for some records and something else for others.
- Packing those would turn the others into `Row`s on the way back.
- `all` stops at the first record that fails.

**`list(map(tuple, records))` copies each `Row`'s fields into a plain tuple,** in C. That takes 73 ms per
400,000 rows (record 055), spread over the workers.

**`kind._fields` is the tuple of column names,** the key `ROWS` holds the class under.

### `unpack`

```python
def unpack(records):
    if isinstance(records, tuple):  # a last stage's records are otherwise a list
        return map(functools.partial(tuple.__new__, ROWS[records[0]]), records[1])  # _make, less its checks
    return records
```

**A last stage's task result is a list, or, if packed, a `(columns, tuples)` tuple.** So the type tells
them apart.

**`tuple.__new__(Row, fields)` makes a `Row` from a tuple of fields.**
- That is the call `_make` itself makes. `_make` adds a Python frame and a check that there are as many
  fields as columns.
- **The fields came from `Row`s of this class,** so the check cannot fail.

**`functools.partial(tuple.__new__, Row)` fixes the first argument,** and `map` calls it once per tuple,
all in C.
- That takes 95.61 ms per 400,000 rows, against 132.77 ms for `_make` (record 055).

**`unpack` returns an iterator,** which the list comprehension in `run_stages` consumes at once.

### `run_stages`

```python
    pool = Pool(functools.partial(work, plan, pack=True), workers, cap) if workers else None  # forked now
    …
    return [record for records in results[stage] for record in unpack(records)]
```

**The pool's handler packs,** and the in-process handler, `partial(work, plan)`, does not.
- **Nothing is pickled in this process,** so packing there would only add a copy and a rebuild, about
  0.25 µs a row.

**The last line rebuilds each task's `Row`s as it joins the tasks' records in task order.**

## What it gains

**Record 056, the 64 MiB file's 399,678 error rows on 4 workers:**
- **Collecting them as `Row`s:** 815.41–823.44 ms against 1,276.43–1,286.62 ms before, 1.56× faster.
- **Against one process:** now level, at 791.19–825.31 ms.
- **Against the practical:** 1.24 times its 659.31–663.76 ms. Its workers send each line's fields
  without making a `Row` first.

**The coordinator's unpickling stays serial.**
- Any job that collects as many records as it reads gains little from workers.
- DESIGN.md's answer is for sort tasks to write their output files on the workers.

## The tests

**`test_a_worker_sends_a_last_stage_s_rows_as_columns_and_tuples_and_they_come_back_as_rows`:**
- **Packing:** `work(..., pack=True)` on the 404 rows returns `Row._fields` and 2,250 plain tuples.
- **No packing for mixed records:** a map that returns a `Row` for the first row, status 200, and plain
  tuples for others gets its list back unpacked.
  - **Why the first record must be a `Row`:** an earlier version started with a tuple, so a seeded bug
    that dropped the `all` check survived. Starting with a `Row` makes `kind` a `Row` class, so only
    `all` can refuse.
- **Proof that rows cross without `__reduce__`:**
  - the test replaces `Row.__reduce__` with a lambda that divides by zero, before the pool forks, and
    restores it with `addCleanup`;
  - a pooled job of `Row`s must still give `run_local`'s records, record by record of the same class;
  - a worker that pickled a `Row` by itself would fail the job.
- **The same, for plain tuples:** a job that keeps only the mixed map's tuples is never packed and still
  comes back as tuples.

**Six seeded bugs, five caught:**
- the pool never packing;
- never unpacking;
- rows rebuilt as plain tuples;
- mixed records packed;
- any class packed.

**The survivor drops `shuffle is None`.** It cannot change a result: a shuffled stage returns
`(runs, sample)`, whose first item is a list, not a `Row`. The check stays because it states which
results are packed, and `unpack` relies on that.

## How to verify it yourself

```sh
python3 -m unittest tests.test_execute -v
CODE=work/code-808454e python3 work/pack_trace_808454e.py       # the trace above
python3 -c "
import collections, functools
Row = collections.namedtuple('Row', 'a b')
make = functools.partial(tuple.__new__, Row)
print(make((1, 2)), type(make((1, 2))) is Row)"                  # Row(a=1, b=2) True
```

## How it fits the project

**`collect` of rows no longer loses to one process.** Every result now crosses from the workers as plain
data.

**Next is milestone 5:**
- record which attempt of each partition committed and which worker holds its output;
- rerun only what a killed worker's death loses.

## Questions to reason through

1. A job's last stage is a join, so its records are `(key, (value, other))` tuples whose values are
   `Row`s. Does `work` pack them? What would it take, and is it worth it?
2. `unpack` trusts that a packed tuple's fields match its columns. What could make that false, and what
   would `tuple.__new__` do then that `_make` would not?
3. Record 056's tuples case shows 4 workers barely beating one process. Which part of the job grows with
   the workers, and which does not?
