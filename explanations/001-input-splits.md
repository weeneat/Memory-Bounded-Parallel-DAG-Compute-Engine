# Explanation 001: splitting a file into newline-aligned byte ranges

**Commit explained:** `9661607` "Split input files into newline-aligned byte ranges" (commit 3 in
PROGRESS.md). It added `dagrun/splits.py` with `next_line_start`, `split_ranges` and `read_lines`, and
`tests/test_splits.py`. `next_line_start` and `split_ranges` are unchanged today. `read_lines` was
replaced in `3802b90` (see [003](003-block-reads.md)).

## The problem

Several workers will count words in one file. Each worker gets a piece of the file. If we cut the file
at arbitrary byte offsets, a line, and a word in it, could be split between two workers and counted
wrong. So every piece must begin where a line begins. A piece is described by three things:
`(path, start, end)`, the bytes `[start, end)` of the file. The coordinator computes the pieces and
sends each worker only those three values, never the data.

## A concrete input, traced

Take an 8-byte file holding `b"abcd\nef\n"` and ask for 2 pieces: `split_ranges(path, 2)`.

```
offset:  0 1 2 3 4  5 6 7
byte:    a b c d \n e f \n
```

1. `n < 1` is false, so no error.
2. `fd = os.open(path, os.O_RDONLY)` asks the kernel to open the file and returns a **file
   descriptor**, a small integer such as `3` that names the open file in later system calls.
3. `size = os.fstat(fd).st_size` asks the kernel for the file's metadata: `size = 8`.
4. `bounds = [0]`: the first piece always starts at byte 0.
5. The loop runs for `i = 1` only (`range(1, 2)`). `target = 1 * 8 // 2 = 4`, the even cut point.
   `4 > bounds[-1]` (that is, `4 > 0`), so it calls `next_line_start(fd, 4)`.
6. In `next_line_start`, `offset` is 4, not 0, so `pos = 3`. `os.pread(fd, CHUNK, 3)` reads up to
   128 KiB starting at byte 3 and returns `b"d\nef\n"`. `chunk.find(b"\n")` finds the first newline at
   index 1, so the function returns `3 + 1 + 1 = 5`: the line after that newline begins at byte 5.
7. `bounds` becomes `[0, 5]`. The `finally` block closes the descriptor.
8. `bounds.append(size)` gives `[0, 5, 8]`. `zip(bounds, bounds[1:])` pairs neighbours: `(0, 5)` and
   `(5, 8)`. Both have `start < end`, so the result is **`[(0, 5), (5, 8)]`**.

The even cut point, 4, fell inside the line `abcd\n`. That line belongs to the piece where it
**starts**, so the cut moved forward to 5. Then `read_lines(path, 0, 5)` yields `b"abcd\n"`, and
`read_lines(path, 5, 8)` yields `b"ef\n"`.

## Line by line

### `next_line_start(fd, offset)`

```python
def next_line_start(fd, offset):
    if offset == 0:
        return 0
    pos = offset - 1  # if the byte before offset is b"\n", a line begins exactly at offset
    while chunk := os.pread(fd, CHUNK, pos):
        newline = chunk.find(b"\n")
        if newline >= 0:
            return pos + newline + 1
        pos += len(chunk)
    return pos
```

- **Offset 0** always begins a line.
- **`pos = offset - 1`** handles a cut that lands exactly on a line start. For `b"ab\ncd\n"` cut at 3,
  the search starts at byte 2, which is the `\n`, so it returns 3 and the cut stays put. Searching from
  `offset` itself would skip that line start and move the cut a whole line too far.
- **`os.pread(fd, n, pos)`** is the `pread(2)` system call. It copies up to `n` bytes at offset `pos`
  from the kernel's **page cache** (file data the kernel keeps in RAM) into a new `bytes` object. Unlike
  `read`, it does not move the descriptor's file position, so code that shares a descriptor cannot
  disturb another reader's position. At end of file it returns `b""`, which is false, so the loop ends.
- **`while chunk := ...`** uses the walrus operator (Python 3.8+): it assigns and tests in one
  expression, so the loop runs while the read returned data.
- **`chunk.find(b"\n")`** searches in C; for one byte it can use `memchr`, which scans memory at many
  GB/s. A scan reads 128 KiB at a time, so a line longer than that costs several reads.
- **`return pos`** at end of file: no newline remains, so the next "line start" is the end of the file.

### `split_ranges(path, n)`

- **`if n < 1: raise ValueError`** rejects a request that would make no sense.
- **`try`/`finally`** closes the descriptor even if `pread` raises, for example on an I/O error.
  Descriptors are a limited resource per process (`ulimit -n`).
- **`target = i * size // n`** spaces the cut points evenly; `//` is integer floor division.
- **`if target > bounds[-1]`** skips cuts that fall inside a line that already ran past them. With
  `b"x" * 100 + b"\ny\n"` and `n = 4`, the first cut moves to 101, and the cuts at 51 and 77 lie inside
  that same line, so they are skipped instead of scanning again. The test expects `[(0, 101), (101, 103)]`.
- **`if start < end`** in the final list drops empty pieces. An empty file gives `bounds = [0, 0]` and
  so no ranges, which is why the function returns *at most* n ranges.

### `read_lines(path, start, end)` as this commit wrote it

```python
with open(path, "rb", buffering=CHUNK) as f:
    f.seek(start)
    while start < end:
        line = f.readline(end - start)
        if not line:
            return
        start += len(line)
        yield line
```

- `open(..., "rb", buffering=CHUNK)` builds an `io.BufferedReader` with a 128 KiB buffer around a
  raw `FileIO`. It reads the file in 128 KiB system calls and hands out lines from memory.
- `yield` makes this a **generator**: it produces one line each time the caller asks, so a 2 GiB
  range never has to fit in memory.
- `readline(end - start)` stops at the range's end even if the file grew or changed after the split.
- `if not line: return` handles a file that shrank after it was split.

It was correct but slow. Every line paid for a Python-level `readline` call, a length update and a
`yield`: 106 ns a line on the quiet host (record 007), against 29–31 ns for CPython's fastest loop.
Explanation [003](003-block-reads.md) shows the replacement, which works a block at a time.

## The tests

- **`DATA`** contains every awkward case at once: 5,000 short lines, so cut points land mid-line; a
  line longer than both a piece and one 128 KiB scan; more short lines; and a last line with no `\n`.
- **`test_every_line_is_read_once_for_1_to_8_splits`** joins the lines of all pieces and compares them
  with `DATA.splitlines(keepends=True)`, the lines that a single reader sees. Any line read twice, lost
  or cut in two fails it. `self.subTest(n=n)` reports which piece count failed and keeps testing the others.
- **`test_a_cut_line_belongs_to_the_range_where_it_starts`** pins the exact boundaries of three small
  files, including the long-line case above.
- **`test_empty_file_has_no_ranges_and_n_must_be_positive`** covers the edges.
- `tempfile.TemporaryDirectory()` with `self.addCleanup(tmp.cleanup)` deletes the test file even when
  an assertion fails, as AGENTS.md requires.

## How to verify it yourself

```sh
python3 -m unittest tests.test_splits -v
printf 'abcd\nef\n' > /tmp/two.txt
python3 -c "from dagrun.splits import split_ranges; print(split_ranges('/tmp/two.txt', 2))"
```

The last command prints `[(0, 5), (5, 8)]`. Run it under `strace -e trace=pread64` and the cut shows up
as `pread64(3, "d\nef\n", 131072, 3) = 5`. Two earlier `pread64` calls come from the dynamic loader
reading library headers while Python starts.

## How it fits the project

The coordinator calls `split_ranges` once per input file, before forking workers, and sends each map
task `(path, start, end)`. Later milestones rely on that descriptor: lineage (milestone 5) records that
map partition 3 needs exactly bytes `[start, end)`, so a lost partition can be recomputed from the
input alone.

## A question to reason through

What does `split_ranges` return for a 10-byte file holding `b"abcdefghij"`, with no newline, when
asked for 3 pieces? How many `pread` calls does it make?

**Answer, to check after trying:** the cut at 3 searches from byte 2 and finds no newline. The first
`pread` returns `b"cdefghij"` and the second returns `b""`, so the cut moves to 10, the end of the file.
The cut at 6 is skipped because `6 > 10` is false. The bounds are `[0, 10, 10]`, the empty piece is
dropped, and the result is `[(0, 10)]`. That takes two `pread` calls.
