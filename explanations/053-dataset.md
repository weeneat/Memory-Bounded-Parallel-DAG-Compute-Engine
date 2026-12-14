# Explanation 053: building pipelines lazily with `Dataset`

**Commit explained:** `6cb42ce` "Build pipelines lazily with Dataset" (commit 141).
- **`dagrun/dag.py`** gains `Dataset`, `read_local`, `LOCAL` and `run_local`.
- **`tests/test_dag.py`** gains `DatasetTest`.

## Why it exists

**DESIGN.md's first paragraph:** "A pipeline stays lazy until `.collect()` or `.write()`, then compiles
into a DAG of stages."

**Its reference job:**

```python
(Dataset.read_csv("access.csv", columns=("ts", "method", "path", "status", "ms"))
    .filter(lambda r: r.status.startswith("5"))
    .map(lambda r: (r.path, 1))
    .group_by_key().reduce(SUM)
    .sort_by(lambda kv: (-kv[1], kv[0]))
    .write("errors_by_path.csv"))
```

**Milestone 4's check:** "Results match a single-process reference for map, filter, group, reduce, join
and sort".

**This commit builds two things.**
- **The API's first methods:** `read_csv`, `filter`, `map`, `sort_by` and `collect`. Each adds a `Node`
  from commit 138 (explanation 052).
- **That single-process reference, `run_local`.** It runs a plan in the plainest way possible. The
  parallel engine's results will be compared against it.

## A concrete input, traced

**Six log rows and an empty last line** (`work/trace-053/access.csv`; the trace's output is in
`work/dataset-trace-6cb42ce.txt`):

```
2026-12-07T10:00:00Z,GET,/api/items/0,500,12
2026-12-07T10:00:01Z,GET,/api/items/2,200,40
2026-12-07T10:00:02Z,POST,/api/users,503,7
2026-12-07T10:00:03Z,GET,/api/items/0,502,40
2026-12-07T10:00:04Z,GET,/api/users,404,3
2026-12-07T10:00:05Z,GET,/api/items/1,500,40

```

**The pipeline: server errors, as `(path, ms)` pairs, slowest first.** `is_error` also records each row
it is called on, so we can see when it runs.

```python
rows = Dataset.read_csv("work/trace-053/access.csv", ("ts", "method", "path", "status", "ms"))
errors = rows.filter(is_error)                     # is_error(r): r.status.startswith("5")
pairs = errors.map(lambda r: (r.path, int(r.ms)))
slowest = pairs.sort_by(lambda kv: (-kv[1], kv[0]))
```

**Each line makes one node and reads nothing:**

```
1. read_csv: read_csv#1 {'path': 'work/trace-053/access.csv', 'row': <class 'dagrun.dag.Row'>}
2. filter:   filter#2 reads [read_csv#1] | args ['fn']
3. map:      map#3 reads [filter#2]
4. sort_by:  sort_by#4 reads [map#3]
   calls of is_error so far: []
```

**`slowest.collect()` calls `run_local(sort_by#4)`.**
1. **`order` (explanation 052) gives `[read_csv#1, filter#2, map#3, sort_by#4]`.**
2. **Each node's operator runs on its parent's whole output:**

```
read_csv#1 -> [Row(ts='2026-12-07T10:00:00Z', method='GET', path='/api/items/0', status='500', ms='12'),
               Row(... status='200' ...), Row(... '/api/users', status='503', ms='7'),
               Row(... '/api/items/0', status='502', ms='40'), Row(... status='404' ...),
               Row(... '/api/items/1', status='500', ms='40')]
filter#2   -> the four rows whose status starts with 5
map#3      -> [('/api/items/0', 12), ('/api/users', 7), ('/api/items/0', 40), ('/api/items/1', 40)]
sort_by#4  -> [('/api/items/0', 40), ('/api/items/1', 40), ('/api/items/0', 12), ('/api/users', 7)]
calls of is_error: ['00', '01', '02', '03', '04', '05']
```

**`is_error` ran six times, once per row, and only inside `collect`.** The empty last line made no row.

**The sort key `(-ms, path)` works like this:**
- the largest `ms` first, because negating turns ascending into descending;
- equal times by path: `(-40, '/api/items/0') < (-40, '/api/items/1')`.

## The code, line by line

```python
import collections
```

**For `collections.namedtuple`.**

```python
class Dataset:
    def __init__(self, node):
        self.node = node
```

**A `Dataset` is only a handle on the last node of a plan.** It holds no records.

```python
    @classmethod
    def read_csv(cls, path, columns):
        return cls(Node("read_csv", path=path, row=collections.namedtuple("Row", columns)))
```

**`@classmethod` passes the class itself as `cls`.** So `Dataset.read_csv(...)` is called on the class,
with no instance yet; it is a constructor with a name, and `cls(...)` calls `Dataset(...)`.

**The node is a source: it has no parents.** Its arguments are the path, and a row type made from the
column names.

**`collections.namedtuple("Row", columns)` builds a new class at run time.** The trace's step 7 shows:
- **Its base is `tuple`,** so a `Row` is a tuple: `r[3]` and `r.status` are the same field. It also
  hashes, compares and sorts like a tuple.
- **Each field name is a `_tuplegetter` descriptor on the class,** a small C object. `r.status` asks
  the class's `status` descriptor for item 3 of `r`.
- **`__slots__ = ()` gives a row no `__dict__`.** So a `Row` is 88 bytes, the same as a plain 5-tuple.
- **Its `__new__` is generated source text**, `lambda _cls, ts, method, path, status, ms:
  _tuple_new(_cls, (ts, method, path, status, ms))`, compiled by `eval`
  (`/usr/lib/python3.14/collections/__init__.py`, lines 436–449). Record 036 measures what that costs.
- **`namedtuple` sets the class's module to its caller's.** So it prints as `dagrun.dag.Row`.

**A new class is made for each `read_csv`.** Two reads with different columns get different row types.

```python
    def then(self, op, **args):
        return Dataset(Node(op, [self.node], **args))
```

**Every narrow operator is built the same way:** a node that reads this Dataset's node, wrapped in a new
`Dataset`.
- **`**args` collects keyword arguments into a dict,** and `Node(..., **args)` spreads it back out. So
  `then("map", fn=f)` makes a node with `args == {"fn": f}`.

**`self` is never changed.** Trace step 8 shows:
- `rows.node.parents` is still `[]`;
- a second `rows.map(len)` makes a new node `map#5`.

**So one Dataset can feed two branches,** and both share its node. That is how a plan becomes a graph
rather than a chain, as in explanation 052's diamond.

```python
    def map(self, fn):
        return self.then("map", fn=fn)

    def filter(self, fn):
        return self.then("filter", fn=fn)

    def sort_by(self, fn):
        return self.then("sort_by", fn=fn)
```

**The three narrow operators each store the user's function as `fn`.** They are named methods rather
than one generic call, so the API reads as DESIGN's job does.

```python
    def collect(self):
        return run_local(self.node)
```

**`collect` is where the work happens.** It runs in this process for now. Once the planner exists,
`collect` will compile the plan into stages and run them on workers. `run_local` will stay as the
tests' reference.

```python
def read_local(node):  # empty lines are skipped, as a map task skips them
    with open(node.args["path"], encoding="utf-8", newline="") as f:
        return [node.args["row"](*line.split(",")) for line in f.read().split("\n") if line]
```

**`open(..., encoding="utf-8")` opens the file in text mode.** Reading decodes UTF-8 bytes into `str`. The
encoding is named, so the result does not depend on the machine's locale.

**`newline=""` turns off newline translation.**
- Without it, Python would turn `"\r\n"` into `"\n"`.
- With it, a `"\r"` stays at the end of the line's last field.
- Lines then split exactly where `aggregate`'s map task splits them, at `b"\n"` (`dagrun/aggregate.py`,
  line 20). That task also skips empty lines with `if line`.

**`f.read()` reads the whole file into one `str`.** On Linux, strace (`work/dataset-strace-6cb42ce.txt`)
shows six system calls:

```
openat(AT_FDCWD, "work/trace-053/access.csv", O_RDONLY|O_CLOEXEC) = 3
fstat(3, {st_mode=S_IFREG|0664, st_size=266, ...}) = 0
lseek(3, 0, SEEK_CUR)                   = 0
read(3, "2026-12-07T10:00:00Z,GET,/api/it"..., 267) = 266
read(3, "", 1)                          = 0
close(3)                                = 0
```

1. **`openat` returns file descriptor 3.**
   - The descriptor indexes the process's table of open files; 0–2 are stdin, stdout and stderr.
   - `O_CLOEXEC` is Python's default since PEP 446. It closes the descriptor if the process calls `exec`,
     so a child program never inherits it.
2. **`fstat` gives the size, 266 bytes,** so `read()` can allocate the whole buffer at once.
3. **`lseek(3, 0, SEEK_CUR)` asks for the current offset** without moving it. The buffered reader
   records where it starts.
4. **One `read` asks for size + 1 bytes.** The kernel copies the 266 bytes from its page cache.
   - The spare byte means a file that grew after `fstat` would fill the buffer, and be read on.
5. **`read` stops only at a return of 0, which is end of file.** So it asks once more, for the one byte
   left in its buffer, and gets 0.
6. **`with` closes the file when the block ends,** even on an exception.

**`.split("\n")` cuts the text into lines.**
- The file ends with `"\n\n"`, so the last two pieces are empty strings.
- `if line` skips them, because an empty `str` is false.

**`node.args["row"](*line.split(","))` builds a row.**
- `split(",")` gives five `str` fields.
- `*` spreads them as five arguments to `Row`.
- A line with the wrong number of fields raises `TypeError` here.

**All fields stay `str`.** The user's functions convert them, such as `int(r.ms)` in the trace.

**This reader holds everything in memory at once:**
- the text;
- every line;
- every row.

On the 16 MiB slice of record 036, the peak resident memory grew by 160.2 MiB (`work/dataset-memory-6cb42ce.txt`). That is 10 bytes of memory for each byte of the file:
- a `Row` is 88 bytes;
- its five fields are 44–61 bytes each.

**So `run_local` is for tests and small inputs.** The engine's own reader works in byte ranges under a
memory cap.

```python
LOCAL = {"read_csv": read_local,  # each operator over all of its input at once
         "map": lambda node, records: [node.args["fn"](record) for record in records],
         "filter": lambda node, records: [record for record in records if node.args["fn"](record)],
         "sort_by": lambda node, records: sorted(records, key=node.args["fn"])}
```

**A dispatch table:** from an operator's name to a function that takes the node and its parents' outputs.

**Adding an operator adds one entry.** `group_by_key`, `reduce` and `join` come next.

**Each operator is the plainest Python for its meaning.**
- **`map`** is a list comprehension calling `fn`.
- **`filter`** keeps the records for which `fn` returns something true.
- **`sort_by`** is `sorted` with `fn` as the key: `sorted` calls `fn` once per record, then compares
  the keys. It is stable, so records with equal keys keep their input order.

**`lambda` makes a function from one expression.** These three need no names.

```python
def run_local(sink):
    results = {}
    for node in order(sink):
        results[node] = LOCAL[node.op](node, *(results[parent] for parent in node.parents))
    return results[sink]
```

**`results` maps each node to its whole output.** Nodes hash by identity (explanation 052), so they work
as keys.

**`order(sink)` puts every parent before its readers.** So `results[parent]` is always ready when a node
runs.

**The generator expression is unpacked with `*` into positional arguments.**
- A source gets none: `read_local(node)`.
- A one-parent operator gets one: `fn(node, records)`.
- A `join` will get two.

**Every intermediate result stays in `results` until `run_local` returns.** In a diamond, a node read by
two others must keep its output until both have run.

## The test

**`DatasetTest` writes 200 rows of five fields and an empty last line,** to a temporary directory that
`addCleanup` removes.

**`test_read_filter_map_and_sort_by_give_what_plain_python_gives` checks five things:**
1. **Laziness.** After building the pipeline:
   - the filter function has been called 0 times;
   - the last node is `sort_by`;
   - its parent is `map`.
2. **The result equals plain Python's,** built separately with `str.split`, a comprehension and `sorted`.
3. **The filter ran exactly 200 times:** once per row, and never on the empty line.
4. **A row read alone has its fields by name,** such as `first.path == "/api/items/0"`.
5. **The row's `_fields` are the given columns.**

**Six seeded bugs, all caught:**
- keeping empty lines;
- inverting the filter;
- sorting without the key;
- ignoring the map;
- collecting the parent's output instead of the sink's;
- running each node as it is built.

## Cost

**Record 036:** `run_local` takes 404.5 ms for the reference pipeline over 16 MiB, 348,218 rows.
- **That is 2.82× the cheapest CPython code found.** That code splits only the fields it needs and sorts
  with C key functions.
- **The cyclic garbage collector takes 65.2 ms of it.** It runs 174 collections, one per 2,000 `Row`s
  held.
- **Tuples of `str` and `int`, such as `map`'s pairs, start none.** Since CPython 3.14.1, such tuples
  are not tracked.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-6cb42ce python3 work/dataset_trace_6cb42ce.py      # the trace above
python3 -c "
from dagrun.dag import Dataset
d = Dataset.read_csv('work/trace-053/access.csv', ('ts', 'method', 'path', 'status', 'ms'))
print(d.map(lambda r: r.method).collect())"                       # ['GET', 'GET', 'POST', ...]
```

## How it fits the project

**After this commit:**
- **Explanation 052's `Node` and `order` hold and order a plan.**
- **`Dataset` builds plans.**
- **`run_local` gives their reference results.**

**Next:**
1. **`group_by_key().reduce(...)` and `join`** join the API, each with a local operator.
2. **`write` follows.**
3. **The planner then fuses `read_csv → filter → map` into one function per record.** It cuts stages
   at the shuffles, which DESIGN counts as three stages for the reference job.
4. **It runs them on milestone 3's workers,** checked against `run_local`.

## Questions to reason through

1. `Dataset.then` returns a new `Dataset` and leaves `self` alone. What would go wrong in the trace if it
   instead did `self.node = Node(op, [self.node], **args)` and returned `self`?
2. `run_local` keeps every node's output until it returns. In a long chain such as the reference job, when
   could it drop `results[parent]`? In a diamond, when could it not?
3. `sort_by` calls `fn` once per record, not once per comparison. Using record 036's numbers, about how
   many times would a comparison-based design have called it instead?
