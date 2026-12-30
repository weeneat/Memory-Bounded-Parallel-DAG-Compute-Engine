# Four rows, two workers, one published answer

Take the [README example](../../README.md) at `743446afc47668da975cecbdb89aaa8c9e5bd565`. Why do two reducers give the right answer when one gets no keys? And if a map runs twice, what stops its first row from being counted twice?

```text
GET,/a,503
GET,/b,500
GET,/a,500
GET,/b,200
```

There is a newline after every row. We want a CSV of paths with 5xx responses, ordered by descending error count and then path. Start with the [history index](INDEX.md) for the full sequence or use the chapter links here to follow one job.

## From a request to a graph

```python
job = (Dataset.read_csv("work/demo.csv", ("method", "path", "status"))
       .filter(lambda row: row.status.startswith("5"))
       .map(lambda row: (row.path, 1))
       .group_by_key().reduce(SUM)
       .sort_by(lambda pair: (-pair[1], pair[0])))
```

The calls construct a directed acyclic graph. Each node remembers its parents and arguments. Calling `explain()` needs the graph alone. Connecting a node back to itself would make the required parent-first order impossible, so `order` rejects a cycle before workers start. [Chapter 138](138-4ba1003a4ddf.md) introduces this check. [Chapter 141](141-6cb42ce21b54.md) provides a small local evaluator whose intermediate results can be too large for production inputs.

Read [dag.py](../../dagrun/dag.py) lines 142–199. The compiler walks back through operators whose output for one row needs no other rows, then reverses each chain once. Where a new operator must see records from multiple input partitions, the preceding stage materializes a shuffle. The printed plan numbers stages from one. The attempt log indexes the same stages from zero.

| Printed stage | Operators | What crosses the boundary |
| --- | --- | --- |
| 1 | Read, filter, map | Sorted runs partitioned by path |
| 2 | Group, reduce | Runs ordered by the requested sort key and a sample of those keys |
| 3 | Sort by range | A closed CSV part per task when writing |

The planner may compute a shared narrow chain more than once, trading CPU for less retained data. The choice to combine is stricter. In [chapter 225](225-20de6b8dcff6.md), every reader of this hash shuffle must start by grouping and reducing with the exact `SUM` function. A join also reading the original pairs would need duplicates. Premature addition would change the number of matches. For non-associative work, preserve the fold order.

## Which worker gets which bytes?

The demo calls `job.write` with two workers, a 16 MiB buffer budget and a 128 MiB virtual address limit per worker. At [dag.py](../../dagrun/dag.py) lines 110–125 this also selects two source tasks and two partitions. The pool forks after construction of the graph. Children inherit the Python functions, including lambdas, through Linux fork. The parent sends a stage number and a task description. Writing private memory after fork can force physical copies of previously shared pages.

[Chapter 8](008-2b9419b15f2d.md) explains why a socket read need not return one whole request. The receiver keeps incomplete bytes until the length and body arrive. [Chapter 13](013-7f4a4c79f73e.md) explains why a child closes other workers’ descriptors. An extra endpoint left open can hide EOF when a worker dies. [Chapter 53](053-f8256be7aae0.md) sets both soft and hard address limits before entering the service loop. The inherited mappings already count against that allowance.

In [splits.py](../../dagrun/splits.py) lines 10–38, 44 bytes divided by two gives a target offset of 22. Byte 21 is LF, so the second task starts exactly at 22. A target inside a row would move forward to the next complete line. The first range excludes its end and the second includes its start. That ownership rule also supplies a stable unit to retry, assuming unchanged input. See [chapter 3](003-966160714763.md).

| Input interval | Decoded rows | Contributions after filtering |
| --- | --- | --- |
| `[0, 22)` | `/a 503`, `/b 500` | `("/a", 1)`, `("/b", 1)` |
| `[22, 44)` | `/a 500`, `/b 200` | `("/a", 1)` |

[execute.py](../../dagrun/execute.py) lines 21–86 decode aligned blocks and drive the fused iterators. Empty trailing fields from splitting the block on newlines are skipped at the line level. The parser expects simple comma-separated fields and no header. A quoted comma would split into extra fields. The output writer has a separate quoting policy.

## Why the empty reducer is correct

The explicit sum reserves one quarter of the budget, 4 MiB, for local subtotals. The shuffle gets the remaining 12 MiB. Every input key is distinct within each of the two tiny maps, so neither actually reduces the number of contributions. With repeated keys in a map the dictionary can save many outgoing pairs.

Placement in [shuffle.py](../../dagrun/shuffle.py) lines 159–217 uses the remainder of a CRC32 over the encoded string. Both paths give zero modulo two. Hashing selects a destination. The original keys remain on the records. The reducer merges the two sorted sequences, groups equal adjacent keys, then folds their values.

| Reducer | Groups | Output |
| --- | --- | --- |
| 0 | `/a → [1, 1]`, `/b → [1]` | `("/a", 2)`, `("/b", 1)` |
| 1 | No runs | No records |

The stage can advance because both tasks completed. Counting only nonempty replies as completed work would make this job wait forever. A hash collision cannot merge two groups with distinct keys. The merge compares keys again. [Chapter 181](181-f13c352f81b8.md) also shows how joining two groups with the same key produces all matching pairs.

## Two meanings of bounded memory

The engine estimates retained object sizes in batches of 1,024 pairs. A batch that would cross 80% of the remaining shuffle budget first spills any held pairs. A batch alone can exceed that threshold. Shallow sizes omit nested allocations. `RLIMIT_AS` is the independent kernel limit and exhausting it can fail a task. The coordinator, page cache and shared mount each have separate costs.

- A full shuffle buffer writes sorted blocks to disk. A block stores the length of a compressed, marshalled list and its bytes. [Chapter 92](092-85c2fdaabbed.md) adds a zero-length terminator so a missing suffix at a block boundary can be detected by a reader that reaches it.
- For the final partial buffer, attempt IDs 0 through 15 can each use up to 4 MiB of shared tail storage across partitions. Descriptors name page-aligned blocks. A reader maps a window and decodes objects. Sending a descriptor saves a control-channel payload but still costs memory and CPU. Oversized tails and insufficient tmpfs space can force disk use. [Chapter 229](229-d5a01e587611.md) connects this mechanism to pooled execution.
- A merge keeps streams for its runs, and grouping builds a list for the current key. Many runs can exhaust descriptors or decoder memory. One hot key can exhaust the worker even if its map buffers stayed small. The standalone byte sort and aggregate use a separate pool path. Their performance and retry behavior cannot be inferred from this DAG alone.

## How sorted parts become one file

The second stage decorates the two totals with keys `(-2, "/a")` and `(-1, "/b")`. The first key of each sorted run enters the sample and then every 256th key. Here there is one nonempty run, so the sample has just `(-2, "/a")`. For two ranges the cut uses sample index `1 * 1 // 2 = 0`. The first range ends strictly below that key, making the first part empty. The other range includes the cut and contains both totals.

This second imbalance is caused by sampling, independently of the earlier hash collision. Correctness requires disjoint ranges covering every key. Even load is a separate goal. On disk, [chapter 245](245-5712f52512c2.md) indexes each range block by its final key and offset. A binary search for the first final key greater than or equal to the lower bound preserves ties. The streaming filter still enforces both ends of the range.

The final stage drops the decoration. [Chapter 231](231-1009e96a71fc.md) writes a private part for each attempt. The coordinator joins winning parts in task order, retrying `sendfile` until it reaches EOF, then uses `os.replace` from the temporary directory beside the destination. An earlier file remains visible until publication. The resulting bytes are `b"/a,2\n/b,1\n"`.

```text
/a,2
/b,1
```

Replacing a directory entry does not flush the data to stable storage or preserve the old inode’s permissions. A call to `collect` instead returns all records in parent memory.

## A worker dies after success

Consider a larger job in which one worker commits map 3 and dies during map 4. The scheduler must distinguish a logical task, an individual attempt and the worker that holds its output.

1. In [lineage.py](../../dagrun/lineage.py) lines 39–52 and 113–154, the coordinator walks backward from unfinished work and dispatches forward only when parents are ready. A child records exactly which parent attempts it reads, in partition order.
2. EOF or reset causes replacement. Lines 69–84 remove the interrupted attempt and invalidate that worker’s earlier intermediate slots. The retired output of map 3 stays on disk or in shared memory while a running reader still holds its ID. A lazy reader may need to open the file later.
3. If a consumer needs map 3 again, only that missing slot must be restored alongside unfinished map 4. If all dependent consumers have finished, there is no reason to recreate an unused intermediate. [Chapters 219](219-e9cebe36eb08.md) and [221](221-4545d9d19b38.md) establish those two rules.
4. A spare worker can race an unusually slow task after twice the median completed duration for the stage. The first success wins. The other attempt has its own prefix and can be cancelled safely. A failed backup may leave a viable original. [Chapter 247](247-9a719b507bb6.md) explains that race.

One committed result per slot keeps counts correct. The code inside a task can still execute more than once, so external effects require their own protection. A ninth unexpected worker death aborts. A silent live worker without a completed peer may never supply a useful deadline. Coordinator failure loses the scheduling state.

## What was verified

For this guide I read the Git snapshots and checked the four-row calculation independently with Python’s standard library. The following small calculation reproduces that check without launching workers or touching files.

```sh
python3 -I - <<'PY'
from collections import Counter
from zlib import crc32
buf = b"GET,/a,503\nGET,/b,500\nGET,/a,500\nGET,/b,200\n"
cut = buf.index(b"\n", len(buf) // 2 - 1) + 1
counts = Counter()
for piece in (buf[:cut], buf[cut:]):
    for line in piece.splitlines():
        _, path, status = line.split(b",")
        if status.startswith(b"5"):
            counts[path] += 1
print(len(buf), cut, [crc32(k) % 2 for k in counts])
print(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
PY
```

Expect `44 22 [0, 0]` followed by `[(b'/a', 2), (b'/b', 1)]`. This checks the arithmetic and expected answer. It does not exercise worker scheduling. The [original demo](../../README.md) supplies the corresponding engine invocation.

The following evidence is historical. [Chapter 255](255-76b9915edcc2.md) records 121 passing tests and the [acceptance report](../../perf/079-acceptance.md) for `6a87b9f`. The 2,147,839,961-byte seeded log ran on an i7-10750H with four workers capped at 128 MiB each. The large jobs ran once per configuration. The scaling trial collected records and formatted CSV after the timer. It did not measure the streaming file publication shown above.

| Check | Observation | What the comparison establishes |
| --- | --- | --- |
| Error count | 12,737,034 errors, 300 paths | A direct forked Counter matched the logical result. The CPU and fault runs had identical CSV hashes. |
| Scaling | 38.54, 19.91, 11.82 s on one, two and four CPUs | 3.26× speedup with worker count fixed. The specialized count took 6.90 s. |
| Recovery | 14.89 s after two worker deaths | 26.03% extra time using unrounded durations. Twelve maps, four reducers and four sort tasks took 23 attempts. |
| Byte sort | 34.43 s versus 30.38 s for GNU sort | Output matched after 352 runs and 459,531,546 spill bytes. This sorts every input row. |
| Count all rows by path | 7.58 s with combining, 37.34 s without | Both matched the independent shell pipeline. Combining reduced the number of runs from 576 to 16. |

The [recorded trace](../PERFORMANCE.md) reports the first victim in map 1 and the second in map 4 after committing map 3. Only maps 1, 3 and 4 repeated. The clean run reported 229,376 shared bytes and no disk spill. Retries used up early attempt IDs and the fault run reported 3,164 disk bytes. Counters from successful replies cannot describe unreported peaks or incomplete writes.

## Exercise across the chapters

Append another `GET,/b,500` line to the tiny input before starting the job. Keep two splits. Suppose the worker that finished the first map dies before either reducer starts. What byte ranges, subtotals, replay and CSV should you expect? Would changing to four hash partitions remove the need for a final sort?

### Answer

The file now has 55 bytes. Target 27 lies inside the third row. The next line starts at 33, giving `[0, 33)` and `[33, 55)`. The first map combines two contributions for `/a` and one for `/b`. The second emits just one for `/b`. The lost first map must be rebuilt because its consumers have no snapshots yet. Count its winner once. The totals tie at two, so ascending path breaks the tie and the output is `/a,2` followed by `/b,2`. With four partitions the two paths land in 0 and 2. Those numbers describe placement, never descending count order. A final ordering step is still required.

[Return to the complete reading order](INDEX.md)
