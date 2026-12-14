# Explanation 048: the aggregate job

**Commit explained:** `502819f` "Aggregate a field by key on forked workers" (commit 124).
- **`dagrun/aggregate.py` is new,** 40 lines.
- **`tests/test_aggregate.py` is new,** 35 lines.

## Why it exists

**Milestone 3's check compares an aggregate with an `awk | gnusort | uniq -c` pipeline.** That is a
COUNT of rows grouped by one field.

**DESIGN.md's reference job counts server errors per path.**
- Filtering belongs to milestone 4's DAG.
- This job runs the grouping half on its own, for SUM, COUNT, MIN or MAX of any integer field.

**It joins the last three commits:**
- `CombineBuffer` folds on the map side (explanations 044 and 045);
- `fold_runs` folds on the reduce side (explanation 046);
- `run_job` runs both on forked workers (explanation 047).

## A concrete input, traced

**Six rows, 273 bytes, summed by path on two workers** (`work/aggregate-trace-502819f.txt`):

```
2026-12-07T10:00:01Z,GET,/api/orders,503,182
2026-12-07T10:00:02Z,GET,/api/items/1,200,77
2026-12-07T10:00:03Z,POST,/api/orders,200,96
2026-12-07T10:00:04Z,GET,/api/users/3,500,1285
2026-12-07T10:00:05Z,GET,/api/orders,404,12
2026-12-07T10:00:06Z,GET,/api/items/1,200,1108
```

`aggregate(path, out, 2, 2, "sum", 4)`: key field 2 (the path), value field 4 (the milliseconds).

**1. `split_ranges` cuts the file at a line start:** `[(0, 182), (182, 273)]`. Rows 1–4 take
45 + 45 + 45 + 47 = 182 bytes.

**2. Each map task folds its rows and spills once, at its end.** crc32 sends `/api/orders` and
`/api/users/3` to partition 0, and `/api/items/1` to partition 1.

| Map task | Run | Partition | Pairs |
| --- | --- | --- | --- |
| 0 | `m0-0` | 0 | `(b'/api/orders', 278)` (182 + 96), `(b'/api/users/3', 1285)` |
| 0 | `m0-1` | 1 | `(b'/api/items/1', 77)` |
| 1 | `m1-0` | 0 | `(b'/api/orders', 12)` |
| 1 | `m1-1` | 1 | `(b'/api/items/1', 1108)` |

**3. Each reduce task folds its partition's runs, map task 0's first:**

```
part 0: b'/api/orders,290\n/api/users/3,1285\n'      278 + 12
part 1: b'/api/items/1,1185\n'                       77 + 1108
```

**4. `run_job` joins the parts with `sendfile`:**

```
/api/orders,290
/api/users/3,1285
/api/items/1,1185
```

`stats` reports 4 runs and 189 spilled bytes.

**With `"count"`, the same rows give `/api/orders,3`, `/api/users/3,1` and `/api/items/1,2`.**

## The code, line by line

```python
FOLDS = {"sum": operator.add, "count": operator.add, "min": min, "max": max}  # COUNT sums a 1 per row
```

**Four names, three folds.**
- **COUNT is a SUM of ones.** That keeps its partials associative: two partial counts add up.
- **An unknown name raises `KeyError` in `aggregate`,** before any process is forked.

```python
def map_task(path, start, end, prefix, budget, *, partitions, fold, key, value):
```

**The five positional parameters are `run_job`'s contract** (explanation 047).

**The four after `*` come from the `functools.partial` that `aggregate` builds.** They must be named,
so a partial cannot pass them in the wrong order.

```python
    buffer = CombineBuffer(prefix, budget, partitions, fold)
    for block in read_blocks(path, start, end):
        rows = (line.split(b",") for line in block.split(b"\n") if line)  # lazily: no list of rows
        buffer.extend((row[key], 1 if value is None else int(row[value])) for row in rows)
```

**`read_blocks` yields whole lines, up to 128 KiB at a time** (explanation 003).

**`block.split(b"\n")` splits one block in C.** `if line` drops the empty string after the block's last
newline, and any blank lines. A blank row has no key to group by.

**Both comprehensions are generator expressions, in parentheses,** so no list of rows or pairs is
built.
- `extend` pulls one pair at a time.
- Each pair's row becomes garbage as soon as the pair is folded.

The `CombineBuffer` charge covers only held entries. One block's row at a time fits in the budget's
last 20%.

**`row[key]` is a bytes object,** a new one per row.
- When the key is already held, `extend` folds the value and this object is freed.
- Only a key's first appearance is stored.

**`int(row[value])` parses bytes directly:** `int(b"182")` is 182, and it ignores surrounding
whitespace. A malformed row raises in the worker, and the job fails with the worker's traceback
(`TaskFailed`).

**`1 if value is None` gives COUNT its ones.**

```python
    buffer.spill()
    return buffer.runs
```

**The last spill writes what is still held.** The runs go back to the coordinator as
`(partition, path, size)`.

```python
def reduce_task(paths, out, *, fold):
    with open(out, "xb") as f:
        f.writelines(b"%s,%d\n" % pair for pair in fold_runs(paths, fold))
        return f.tell()
```

**`b"%s,%d\n" % pair` is bytes formatting** (PEP 461, Python 3.5).
- `%s` takes the bytes key as it is, and `%d` writes the int partial in decimal.
- No decoding to `str` and back is needed.

**`writelines` takes the generator,** and the file's 8 KiB buffer gathers the lines into large
writes.

**`"xb"` refuses an existing part,** like `write_lines` (explanation 038).

```python
def aggregate(path, out, workers, key, op, value=None, *, budget=64 << 20, cap=None, spill_dir=None):
    value = None if op == "count" else value
    maps = functools.partial(map_task, partitions=workers, fold=FOLDS[op], key=key, value=value)
    reduces = functools.partial(reduce_task, fold=FOLDS[op])
    return run_job(path, out, workers, maps, reduces, workers, budget=budget, cap=cap, spill_dir=spill_dir)
```

**COUNT ignores any value field given,** so `aggregate(..., "count", 4)` still counts rows.

**There is one hash partition per worker,** so each worker runs one reduce task, as in the sort.

**Why hash partitions and not sorted ranges?**
- **The sort needs ranges** so its parts concatenate in order. That costs a sampling pass.
- **An aggregate needs only that a key's partials meet in one reduce task,** and crc32 guarantees it
  without sampling.
- **The price is output order:** partition by partition, keys sorted within each. Milestone 4's
  `sort_by` stage will order results when a job asks for it.

## The test

```python
row = b"2026-12-07T10:00:%02dZ,GET,/api/items/%d,200,%d"  # each 300 rows hold all 300 keys once
self.rows = [row % (i % 60, i * 7919 % 300, i % 1999 + 1) for i in range(3_000)]
```

**7,919 shares no factor with 300,** so `i * 7919 % 300` visits all 300 keys in every 300 consecutive
rows.

**This is the hardest order for a combiner:** no key repeats until all the others have come.

**The test then checks each of COUNT, SUM, MIN and MAX:**
- **It computes the expected dict with a plain loop** over the rows.
- **It runs `aggregate(..., 3, 2, op, 4, budget=46_000)`:**
  - the limit is 36,800 bytes;
  - a key of 12–14 bytes is charged about 184;
  - so a buffer holds about 200 of the 300 keys.
- **The output parsed into a dict must equal the expected one.**
- **The keys must come in `sorted(expected, key=lambda key: (zlib.crc32(key) % 3, key))` order,**
  partition by partition, sorted within each.
- **More than 18 runs must have spilled:** each map task spilled more than twice. Each job spills 51.

After all four jobs, only the input and the four outputs may remain, so `run_job` removed its spill
directories.

**Seven seeded bugs were tried, and all are caught:**
- the value ignored;
- COUNT summing the value field;
- one map partition for three reduces;
- the reduce always adding;
- empty lines kept;
- the last partials dropped;
- MIN folding with `max`.

## What to watch for

**When keys cycle through more of them than the buffer holds, it spills about every 200 rows.**
- Every run then reaches the reduce, which merges all of its partition's runs at once.
- Each open run holds a file descriptor and a block.
- This host allows 524,288 open files per process, but 1,024 is a common default.
- Hadoop merges in passes of at most `io.sort.factor` runs for this reason.

The benchmark will show how many runs real jobs make.

## How to verify it yourself

```sh
python3 -m unittest tests.test_aggregate -v
cut -d, -f3 work/access-64MiB-seed7.csv | LC_ALL=C gnusort | uniq -c | head -3
python3 -c "from dagrun.aggregate import aggregate; print(aggregate('work/access-64MiB-seed7.csv', 'work/count.csv', 4, 2, 'count'))"
grep -E '^/api/items/0,' work/count.csv; rm work/count.csv
```

## Questions to reason through

1. In the trace, the runs `m1-0` and `m0-0` were passed to partition 0's reduce in the opposite order.
   Would part 0 change for this SUM? Would it for a SUM of floats?
2. COUNT is a SUM of ones. Why is AVG not in `FOLDS`? What partial would make AVG foldable?
3. With 300 keys cycling and a buffer of 200, how many runs would a map task over 1,000,000 rows
   write? What would the reduce then hold open at once?
