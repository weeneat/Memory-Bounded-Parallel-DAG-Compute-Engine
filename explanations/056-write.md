# Explanation 056: writing a Dataset to a CSV file

**Commit explained:** `6169beb` "Write a Dataset to a CSV file" (commit 150).
- **`dagrun/dag.py`** gains `Dataset.write` and an `import csv`.
- **`tests/test_dag.py`** gains two tests.

## Why it exists

**DESIGN's reference job ends in `.write("errors_by_path.csv")`.** "A pipeline stays lazy until
`.collect()` or `.write()`".

**`write` is the second way to run a plan.** It is the one the finished engine's benchmarks and crash
tests compare by SHA-256 (DESIGN's milestone 5). This commit adds the local version: run the plan with
`run_local`, then put each record on its own CSV line.

## A concrete input, traced

**Explanation 053's six rows, through DESIGN's reference job** (`work/write-trace-6169beb.txt`):

```python
job = (rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, 1))
       .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))
job.write("work/trace-053/errors_by_path.csv")
```

**The records and the bytes written:**

```
records: [('/api/items/0', 2), ('/api/items/1', 1), ('/api/users', 1)]
bytes:   b'/api/items/0,2\n/api/items/1,1\n/api/users,1\n'
```

**Each record became one line:**
- its fields joined by commas;
- the count's `int` turned into its digits;
- a `\n` at the end.

**strace on the same write** (`work/write-strace-6169beb.txt`) shows five kinds of system call:

```
openat(AT_FDCWD, "work/trace-053/errors_by_path.csv", O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0666) = 3
fstat(3, {st_mode=S_IFREG|0664, st_size=0, ...}) = 0
lseek(3, 0, SEEK_CUR)                   = 0
lseek(3, 0, SEEK_CUR)                   = 0
write(3, "/api/items/0,2\n/api/items/1,1\n/a"..., 43) = 43
close(3)                                = 0
```

**One `write` system call carried all three lines.**

## The code, line by line

```python
import csv
...
    def write(self, path):
        """Run the plan and write this Dataset's records to path as CSV, one line per record: each record a
        sequence of fields, str() of each, quoted where a field holds a comma, quote or line break."""
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(run_local(self.node))
```

### `open(path, "w", ...)`

**Mode `"w"` opens for writing, creates the file if it is missing, and truncates it to 0 bytes if
not.** strace shows those three as `O_WRONLY|O_CREAT|O_TRUNC`.
- **`0666` is the permission requested for a new file.** The process's umask, 002 here, clears the
  others-write bit when the file is created: `0666 & ~002` is the `0664` that `fstat` reports.
- **`O_CLOEXEC` is PEP 446's default,** as in explanation 053.

**The two `lseek(3, 0, SEEK_CUR)` calls ask for the current offset** without moving it.
- The buffered writer records where it starts, as the reader did in explanation 053.
- The text layer asks again, to learn whether it starts at offset 0, where some encodings write a
  byte-order mark.

**`encoding="utf-8"` fixes how `str` becomes bytes,** whatever the machine's locale.

**`newline=""` turns off newline translation on output, and the `csv` module's documentation asks for
it.**
- The writer chooses its own line ends.
- A line break inside a quoted field must reach the file unchanged.
- On Linux the default would also write `"\n"` as it is, but on Windows it would write `"\r\n"`.
- A seeded bug that set `newline="\r\n"` was caught by the tests.

### `csv.writer(f, lineterminator="\n")`

**`csv` is the standard library's CSV module,** written in C as `_csv`.

**A writer wraps any object with a `write` method.**
- **`lineterminator="\n"` overrides the default `"\r\n"`,** which RFC 4180 specifies, so lines end
  the way `read_csv` splits them.
- **The defaults are `delimiter=","`, `quotechar='"'` and `quoting=csv.QUOTE_MINIMAL`.**

**`writerows(records)` calls `writerow` for each record.** For each field of a record, `writerow` does
three things:
1. **It turns the field into a `str`.** `None` becomes an empty field, and anything else goes through
   `str()`, so `1.5` gives `1.5` and `True` gives `True`.
2. **It quotes the field if it holds the delimiter, the quote character or a line break.** A quote
   inside is doubled.
3. **It joins the fields with commas, adds the line terminator, and calls `f.write` with the line.**

**The trace shows each rule:**

```
('/api/items/0', 2)  -> '/api/items/0,2\n'
('a,b', 1)           -> '"a,b",1\n'
('say "hi"', 2)      -> '"say ""hi""",2\n'
('two\nlines', 3)    -> '"two\nlines",3\n'
(None, 1.5, True)    -> ',1.5,True\n'
('',)                -> '""\n'
```

**The lone empty field is written as `""`.** An empty line would read back as no fields at all.

**A record must be a sequence of fields:**

```
5      -> csv.Error: iterable expected, not int
'abc'  -> 'a,b,c\n'
```

A `str` is a sequence of characters, so a record that is a bare string is split into one field per
character. `write`'s docstring asks for sequences of fields for that reason.

### Why one system call carried three lines

**`csv.writer` called `f.write` three times, once per record.** A `StringIO` subclass that counts the
calls shows it.

**`open` in text mode stacks three objects:**
1. **A `TextIOWrapper`,** which encodes `str` to bytes and collects them.
2. **A `BufferedWriter`,** which holds bytes until its buffer fills.
   - Since CPython 3.14 (NEWS, gh-117151), `open` sizes the buffer as
     `max(min(st_blksize, 8 MiB), io.DEFAULT_BUFFER_SIZE)`.
   - `io.DEFAULT_BUFFER_SIZE` is 131,072 bytes, and this ext4's `st_blksize` is 4,096, so the buffer
     is 131,072 bytes.
3. **A `FileIO`,** which makes the system calls.

**So small writes are gathered, and a `write` system call happens only when a buffer fills or the file
closes.**
- For three short lines, that is once, at `close`, when the `with` block ends.
- For record 039's 99,375 lines, 1,856,831 bytes, strace counted 16 `write` calls of about 123,000
  bytes each (`work/write-strace-big-6169beb.txt`).

**Record 039 measured what the per-line calls still cost in Python:** about 196 ns a record more than
one `write` of joined lines.

### `with` and `run_local`

**`run_local(self.node)` runs inside the `with` block,** so the file is opened, and truncated, before the
plan runs.
- **If the plan raises, `with` closes the file, and the exception propagates.** The file is left
  empty or partly written.
- **Writing to a temporary name and renaming it when done would leave the old file intact.** PROGRESS
  entry 150 deferred that to the parallel writer, whose crash recovery milestone 5 defines.

## The tests

**`test_write_puts_the_reference_job_s_counts_in_a_file_one_line_each`**
- **It first fills the output path with 100 stale lines,** longer than the real output.
- **It then writes DESIGN's job and compares the file's bytes exactly:**
  `b"/api/items/8,36\n/api/items/7,32\n…/api/items/3,2\n"`.
- **A writer that appended, or overwrote in place without truncating, would leave stale bytes.** Both
  were seeded as bugs and caught. The stale file was added after a first seeded-bug run let the
  appending writer survive.

**`test_write_quotes_a_field_that_holds_a_comma_or_a_quote_so_csv_reads_it_back`**
- **It writes row 0 as `("/api/items/0,GET", 'say "200"', 0)`.**
- **It checks the exact bytes:** `b'"/api/items/0,GET","say ""200""",0\n'`.
- **It reads them back with `csv.reader`** to get the three original fields, as strings.

**Six seeded bugs, all caught:**
- the dialect's default `\r\n` line ends;
- never quoting;
- writing the first record only;
- appending;
- overwriting in place without truncating;
- translating newlines.

PROGRESS entry 150 counted seven, because the appending writer was run twice.

## Cost

**Record 039:** `write`'s own lines take 45.02 ms for 99,375 sorted records, 1.86 MB.
- **That is 1.76× one `write` of joined f-strings, which cannot quote.**
- **The kernel's part is under 0.4 ms.**
- **About half of the formatting is cache misses.** The records' strings lie scattered by the sort.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-6169beb python3 work/write_trace_6169beb.py      # the trace above
python3 -c "
import csv, sys
csv.writer(sys.stdout, lineterminator='\n').writerow(['a,b', 'say \"hi\"', None, 3])"
```

The last command prints `"a,b","say ""hi""",,3`.

## How it fits the project

**DESIGN's whole reference job now runs in one process,** from `read_csv` to `write`, and its output
file is the reference.

**Next is the planner:**
1. **Fuse the narrow operators.**
2. **Cut stages at `group_by_key`, `join` and `sort_by`.**
3. **Print the reference job's plan with its three stages,** milestone 4's first check.
4. **Run those stages on the workers,** checked against `run_local`.

## Questions to reason through

1. `read_csv` splits lines on `","` without understanding quotes. Which of the trace's records would
   `write` then `read_csv` not give back unchanged? What would a reader need to handle them?
2. The output file is truncated before the plan runs. If the plan fails halfway, what does a reader of
   `errors_by_path.csv` see? How would writing to `errors_by_path.csv.tmp` and calling `os.replace` at
   the end change that, and why is `os.replace` safe against a crash on the same file system?
3. strace showed 16 `write` calls for 1.86 MB. Before 3.14, `open` sized the buffer by the device block
   size, 4,096 bytes on this ext4. About how many calls would the same file have taken then, and would
   record 039's time have changed much? Use record 039's breakdown to decide.
