# Explanation 038: merging runs and writing lines

**Commit explained:** `17ce72a` "Merge runs and write lines" (commit 98). It adds `merge_runs` and
`write_lines` to `dagrun/shuffle.py`, 18 lines, and two tests.

## What it is for

**The reduce side of the shuffle.** DESIGN.md's step 5 has each reduce task:
- stream the spill runs of its partition;
- merge everything with `heapq.merge`;
- keep memory that "grows with the number of runs, not the size of the data".

The brief names the same tool: "Merge dozens of sorted spill files on disk using Python's heapq.merge
with streaming buffered file readers".

**The two functions:**
- `merge_runs(paths)` turns several sorted runs into one sorted stream;
- `write_lines(path, records)` writes such a stream to a part file, one line per record.

## A concrete input, traced

`work/merge_trace_17ce72a.py` writes three runs and merges them (`work/merge-trace-17ce72a.txt`):

| Run | Records |
| --- | --- |
| `a` | `apple`, `cherry` |
| `b` | `banana`, `cherry`, `date` |
| `c` | none |

```
stream 2 (c) is empty: no entry
heap after heapify: [(b'apple', 0), (b'banana', 1)]
merge_runs returned generator - first: b'apple' - the rest: [b'banana', b'cherry', b'cherry', b'date']
write_lines returned 32; the part file holds b'apple\nbanana\ncherry\ncherry\ndate\n'
```

**What `heapq.merge` does with the three streams,** following its source in
`/usr/lib/python3.14/heapq.py`:

1. **It builds one entry per stream that has a first record:** `[first record, order, next]`.
   - `order` is the stream's position among the arguments.
   - `next` is the stream's bound `__next__` method.
   - Stream `c` raises `StopIteration` at once, so it gets no entry.
2. **`heapify` orders the entries** as a min-heap: `[apple, 0, …]` first, then `[banana, 1, …]`.
3. **Each step yields `h[0]`'s record.**
   - It stores that stream's next record into the same entry: `s[0] = next()`.
   - `heapreplace` then moves the entry down to its place.

| Out | Then | Heap after |
| --- | --- | --- |
| `apple` | `a` gives `cherry` | `banana` from `b`, then `cherry` from `a` |
| `banana` | `b` gives `cherry` | `[cherry, 0, …]` before `[cherry, 1, …]` |
| `cherry`, from `a` | `a` is used up: `next()` raises `StopIteration`, and `heappop` removes `a`'s entry | one entry left |
| `cherry` and `date`, from `b` | | |

**Lists compare item by item.** With equal records, the `order` decides, so `a`'s `cherry` comes out
before `b`'s. Ties always leave in the order of `paths`.

**When one entry is left, `heapq.merge` stops using the heap:**

```python
            value, order, next = h[0]
            yield value
            yield from next.__self__
```

`next.__self__` is the generator that the bound method belongs to, so `yield from` hands out the rest of
`b` directly.

**`write_lines` joins the five records into one batch and returns the file's size, 32 bytes.**

### The system calls

`strace` bracketed by failing `stat` calls (`work/merge-strace-17ce72a.txt`, memory calls left out):

```
openat(AT_FDCWD, "work/merge-trace-2530936/part", O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0666) = 5
…
openat(AT_FDCWD, "work/merge-trace-2530936/a", O_RDONLY|O_CLOEXEC) = 6
read(6, "\37\0\0\0x\1\213fb``(f\5\22\211\5\59\251\305l@VrFjQQ%\0>"..., 131072) = 39
openat(AT_FDCWD, "work/merge-trace-2530936/b", O_RDONLY|O_CLOEXEC) = 7
read(7, "$\0\0\0x\1\213ff``(f\3\22I\211y@\10f&g\244\26\25U\26\263\0ES"..., 131072) = 44
openat(AT_FDCWD, "work/merge-trace-2530936/c", O_RDONLY|O_CLOEXEC) = 8
read(8, "\0\0\0\0", 131072)             = 4
close(8)                                = 0
close(6)                                = 0
close(7)                                = 0
lseek(5, 0, SEEK_CUR)                   = 0
write(5, "apple\nbanana\ncherry\ncherry\ndate\n", 32) = 32
close(5)                                = 0
```

1. **The part file opens first.**
   - `merge_runs` only created three generator objects.
   - `heapq.merge` is a generator too.
   - No run is opened until `islice` first asks for a record.
2. **Then all three runs open, in order, as `heapq.merge` takes each one's first record.**
   - Each run is read in one call: the reader's 128 KiB buffer holds the whole small file.
   - Run `c` holds only the end marker, so its generator finishes and its `with` closes it at once.
3. **`a` closes when its last record is used, then `b`.** Explanation 035 showed that a generator's
   `with` closes its file when the generator ends.
4. **The part file's 32 bytes go out in one `write`, at `close`.**

## The code, line by line

```python
def merge_runs(paths):
    """Yield the records of the sorted runs at paths as one sorted stream, holding one block of each."""
    return heapq.merge(*map(read_run, paths))
```

**`*map(read_run, paths)` unpacks the map into separate arguments.**
- That calls `read_run` for each path, which only creates a generator object (explanation 035).
- No file opens here.

**`heapq.merge` returns a generator, so calling `merge_runs` does no I/O at all.**

**Memory.** The merge holds what each `read_run` holds: one decompressed block, its list and records,
and a 128 KiB read buffer.
- That is 0.36 MB at most per run for 20-byte records (explanation 035).
- The merge adds one three-element list per run.

Memory therefore grows with the number of runs, as DESIGN.md asks.

```python
def write_lines(path, records):
    """Write records to a new file at path, each followed by a newline, and return the file's size."""
    records = iter(records)  # islice below must resume where the last batch stopped, not restart
```

**`iter()` of a generator returns the generator itself. `iter()` of a list returns a new iterator.**
- **`itertools.islice(records, 4096)` takes up to 4,096 items from whatever `iter(records)` gives.**
- **Given a list directly, each `islice` would start again at the list's first item.** The loop would
  then never end: it would write the same batch forever.
- **Making one iterator first lets every batch continue where the last stopped.** The test passes a
  list of 5,000 records for this reason.

```python
    with open(path, "xb") as f:
        while batch := list(itertools.islice(records, 4096)):  # join a batch in C, then write it once
            f.write(b"\n".join(batch))
            f.write(b"\n")
        return f.tell()
```

**`"xb"` refuses an existing file,** as `write_run` does: a part belongs to one attempt.

**`list(itertools.islice(records, 4096))` collects the next batch,** and the empty list at the end stops
the loop. `islice` pulls each record from the merge in C, but the merge itself is Python code
(`Lib/heapq.py`), so each record still costs a generator step there. Record 023 timed it at 178–179 ns
a row.

**`b"\n".join(batch)` builds one `bytes` in C,** with a newline between records. It is sized in one
pass and filled in a second.

**The second `write` adds the newline after the batch's last record.**

**`f.tell()` returns the size, as in `write_run`.**

**Larger batches go to the kernel directly.** `work/write_lines_strace_17ce72a.py` writes 10,000
records of 47 bytes and records these `write` calls (`work/write-lines-strace-17ce72a.txt`):

```
write(3, "…", 196607) = 196607
write(3, "…", 1)                       = 1
write(3, "…", 196607) = 196607
write(3, "…", 86785) = 86785
```

1. **The first batch of 4,096 records joins into 196,607 bytes.** That is more than the 128 KiB buffer,
   so the buffered writer passes it straight to `write`.
2. **The newline after it waits in the buffer.**
   - The next batch does not fit beside it, so the buffer is flushed first: the 1-byte `write`.
   - Then the second batch is written directly.
3. **The last batch, 1,808 records, fits.** It goes out at `close` together with the two newlines
   around it: 86,785 bytes.

**Each record costs one join step instead of one Python call.** Record 023 measured `write_lines` at
33–35 ns a row.

## The tests, line by line

```python
    def test_runs_merge_into_one_sorted_stream_holding_a_block_of_each(self):
        rows = [b"%07d" % (i * 7919 % 300_000) for i in range(300_000)]
```

**300,000 distinct 7-byte rows, shuffled.** 7919 is prime and shares no factor with 300,000, so
`i * 7919 % 300_000` takes every value once.

```python
        paths = [f"{self.path}{i}" for i in range(4)]
        for i, path in enumerate(paths[:3]):
            write_run(path, sorted(rows[i::3] + rows[:1_000]))  # each also holds the first 1,000 rows
        write_run(paths[3], [])
```

**`rows[i::3]` takes every third row from `i`,** so the three runs split the rows between them.
- Each run also gets the first 1,000 rows, so every one of those appears three more times. The merge
  must interleave equal records across runs.
- The fourth run is empty, the case `heapq.merge` handles by giving it no entry.

```python
        expected = sorted(rows + rows[:1_000] * 3)[:3_003]
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(list(itertools.islice(merge_runs(paths), 3_003)), expected)
        self.assertLess(tracemalloc.get_traced_memory()[1], 2 << 20)  # the merge holds three blocks
```

**`expected` is computed before tracing starts.** A first version sorted it inside the traced region,
and its 303,000-item lists pushed the peak to 6.2 MB.

**The test takes the first 3,003 merged records only.** A list of all 303,000 would hold everything and
hide what the merge itself holds.

**The traced peak must stay under 2 MiB.** It was 1,314,812 bytes:
- three runs, each holding a block of about 5,460 seven-byte records, 12 bytes each in marshal's format,
  and a 128 KiB buffer;
- the 3,003 records taken.

A merge that held whole runs would need about 4 MB per run for the records alone.

```python
        self.assertEqual(sum(1 for _ in merge_runs(paths)), 303_000)
```

**A second, complete pass counts every record,** without keeping them.

```python
    def test_lines_are_written_in_batches_to_a_new_file(self):
        rows = (b"%d" % i for i in range(10_000))  # more than two batches, from a generator
        self.assertEqual(write_lines(self.path, rows), 38_890 + 10_000)
```

**The size check.** The decimal numbers from 0 to 9,999 have 38,890 digits in all:

| Numbers | Digits |
| --- | --- |
| 0–9 | 10 × 1 |
| 10–99 | 90 × 2 |
| 100–999 | 900 × 3 |
| 1,000–9,999 | 9,000 × 4 |

Each also gets a newline, 10,000 in all.

A first version of the test expected 48,890 + 10,000, an arithmetic slip that the test itself caught.

```python
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"".join(b"%d\n" % i for i in range(10_000)))
        with self.assertRaises(FileExistsError):
            write_lines(self.path, [b"other"])
        self.assertEqual(write_lines(self.path + "empty", []), 0)
        self.assertEqual(write_lines(self.path + "list", [b"x"] * 5_000), 10_000)  # a list is read once too
```

**The remaining checks:**
- the bytes are exactly the lines;
- writing to the same path again fails;
- no records make an empty file;
- a list of 5,000 records, more than one batch, writes 10,000 bytes once.

## Seeded bugs

Each was put into `dagrun/shuffle.py` alone, and the whole suite run against it:

| Bug | Caught by |
| --- | --- |
| `merge_runs` sorting every record at once | the merge test: a traced peak far over 2 MiB |
| `merge_runs` concatenating the runs instead of merging | the merge test: out of order |
| No `iter()` in `write_lines` | the lines test |
| No newline after each batch | the lines test: two lines run together |
| Mode `"wb"` | the lines test: no `FileExistsError` |
| A size of 0 returned | the lines test |

All six are caught.

**The missing `iter()` loops forever on the list of 5,000.** The seeded-bug runner limits each suite's
file size to 128 MiB, so the endless writes failed there within 3 seconds. Run by hand, such a bug
would fill `/tmp`, which is in RAM on this host.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle -v
python3 work/merge_trace_17ce72a.py
taskset -c 3 python3 work/merge_parts_17ce72a.py
```

## How it fits the project

| Piece | Where it is explained |
| --- | --- |
| The runs that are merged | explanations 035 and 036 |
| The buffer that writes them | explanation 037 |

**Record 023 measured four reduce tasks over record 022's 20 runs:**
- 732–742 ms in all;
- reading 37–38%, `heapq.merge` 52–53%, `write_lines` 10%.

**A block-wise merge in CPython does the same in 428–433 ms.**
- In each round it cuts every held block at the smallest last record with `bisect_right`.
- It merges the pieces with one `list.sort`.

The brief names `heapq.merge`, so replacing it is the user's decision.

**Next: the sort job.** It samples bounds and runs map tasks that feed `SpillBuffer`, then reduce
tasks that call `merge_runs` and `write_lines`, on workers capped at 128 MiB.

## A question to reason through

1. In the trace, why does `a`'s `cherry` come out before `b`'s, and which item of the heap entry
   decides it? Why would that matter for entries such as `(b"/api/orders", 3)` and
   `(b"/api/orders", 5)` that compare equal on their key only?
2. `write_lines` makes a 1-byte `write` after each batch that goes to the kernel directly. Appending
   one item to `batch` before the `join` would remove that call without copying the batch again. Which
   item, and why does it work?
3. A reduce task merges 40 runs instead of 5. How does the memory the merge holds change? How does the
   cost of each record change?
