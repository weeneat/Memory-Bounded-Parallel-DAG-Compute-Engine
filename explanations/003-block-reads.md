# Explanation 003: reading a range in blocks and splitting lines in C

**Commit explained:** `3802b90` "Read ranges in blocks and split their lines in C" (commit 6). It
replaced the line-at-a-time `read_lines` of [001](001-input-splits.md) with `read_blocks` plus a
one-line `read_lines`, and added `test_reading_stops_at_end_even_inside_a_line`. Its perf record is
[002](../perf/002-block-reads.md), with quiet-host numbers in [007](../perf/007-quiet-host.md).

## The problem

The old `read_lines` did Python work for every line: a `readline` call, an addition and a `yield`. On
the quiet host that cost 106 ns a line, while CPython's own `for line in f` loop costs 29–31 ns. A
256 MiB file has 5.58 million lines, so the difference was 0.4 s per pass. The fix does the Python
work once per **block** of about 128 KiB, roughly 2,700 lines, and lets C code split the lines.

## A concrete input, traced

To keep the numbers small, pretend `CHUNK` is 8 bytes instead of 131,072. Take the 14-byte file
`b"ab\ncde\nfghij\nk"` and read the range `[0, 14)`:

```
offset:  0 1 2  3 4 5 6  7 8 9 10 11 12 13
byte:    a b \n c d e \n f g h i  j  \n k
```

1. `fd = os.open(...)`. Then `start = 0`, `end = 14`.
2. `os.pread(fd, min(8, 14), 0)` returns `b"ab\ncde\nf"`, bytes 0–7.
3. `start + len(block) = 8 < 14`, so this is not the range's last block, and it must end at a line end.
   `block.rfind(b"\n")` finds the last newline at index 6, so `cut = 7`, and `block[:7]` is
   `b"ab\ncde\n"`. The `f` after the cut is not lost: the next read starts at byte 7 and reads it again.
4. `start = 7`; the generator yields `b"ab\ncde\n"`.
5. `os.pread(fd, min(8, 7), 7)` returns `b"fghij\nk"`. `7 + 7 = 14` is not less than 14, so this is the
   last block and keeps its unfinished line `k`. `start = 14`; it yields `b"fghij\nk"`.
6. The loop ends and `finally` closes the descriptor.

`read_lines` turns the blocks into lines: `b"ab\n"`, `b"cde\n"`, `b"fghij\n"`, `b"k"`.

**A line longer than a block:** the file `b"abcdefghijkl\nmn\n"` with `CHUNK = 8`. The first read,
`b"abcdefgh"`, has no newline, so `cut == 0`. Then `next_line_start(fd, 8)` finds the next line start,
13, and `os.pread(fd, 13 - 0, 0)` reads the whole line `b"abcdefghijkl\n"` in one block. The next block
is `b"mn\n"`.

**A range that ends inside a line:** for `[0, 10)` of that same file, `stop = min(13, 10) = 10`, so the
block is `b"abcdefghij"`. The reader never returns a byte at or beyond `end`.

These three traces are what the real code returns with `CHUNK` patched to 8; try it below.

## Line by line

```python
def read_blocks(path, start, end):
    fd = os.open(path, os.O_RDONLY)
    try:
        while start < end:
            block = os.pread(fd, min(CHUNK, end - start), start)
            if not block:  # the file shrank after it was split
                return
            if start + len(block) < end:  # end at the last b"\n"; the next block rereads the rest
                cut = block.rfind(b"\n") + 1
                if cut == 0:  # a line longer than CHUNK: read all of it, but never past end
                    stop = min(next_line_start(fd, start + len(block)), end)
                    block = os.pread(fd, stop - start, start)
                else:
                    block = block[:cut]
            start += len(block)
            yield block
    finally:
        os.close(fd)
```

- **`min(CHUNK, end - start)`** never asks for bytes past the range's end.
- **`if not block: return`** handles a file that got shorter after `split_ranges` measured it.
  `pread` at or past the end of a file returns `b""`.
- **`rfind`** searches from the right for the *last* newline, in C. `+ 1` turns "index of the newline"
  into "length up to and including it". `rfind` returns −1 when there is none, so `cut == 0` means
  "no newline in this block".
- **Rereading the partial line** costs at most one line per block, about 48 bytes of 131,072 here.
  The alternative, carrying the leftover bytes into the next block, would join two `bytes` objects and
  so copy every block once more.
- **`block[:cut]`** copies the kept bytes into a new `bytes` object. At 7.98 GB/s, a 128 KiB copy takes
  about 16 µs (an estimate), one copy more than strictly needed. Measured against the floor, this
  version still runs level, so that copy has not been worth removing.
- **`yield block`** makes `read_blocks` a generator: it holds one block in memory at a time.

```python
def read_lines(path, start, end):
    return itertools.chain.from_iterable(map(io.BytesIO, read_blocks(path, start, end)))
```

- **`map(io.BytesIO, blocks)`** wraps each block in an in-memory file, lazily, one at a time. A
  `BytesIO` made from a `bytes` object shares that object's memory until something writes to it, so
  wrapping copies nothing.
- **Iterating a `BytesIO`** yields its lines, split by C code inside the `io` module, just as iterating a
  real file does.
- **`itertools.chain.from_iterable`** iterates the lines of each `BytesIO` in turn. It is also written
  in C. So between two lines no Python bytecode runs inside `read_lines` at all. Python runs once per
  block: one turn of the `read_blocks` loop.

## Why not the obvious alternatives

PROGRESS.md commit 6 lists them, with one-session timings under load:

- Iterating the file with a position check on every line took 829 ms against 368 ms, because Python
  code ran on every line.
- A `FileIO` subclass that stops at `end` took 475 ms. CPython's `BufferedReader` skips a per-line
  check written in Python only when its raw file is *exactly* `FileIO`. A subclass that overrides
  nothing still cost 20 ns more per line.
- `readlines(hint)` or `splitlines` on each block took 572–589 ms. They build thousands of line objects
  at once and then walk them in Python.

## Results

On the quiet host (record 007), reading 256 MiB as 4 ranges takes 161.3–175.7 ms, 28.9–31.5 ns a line.
CPython's fastest loop takes 160.4–174.5 ms. That is 3.4–3.7× faster than the line-at-a-time version
and level with CPython's floor. It is still 5.4–5.8× slower than the 30.1 ms ideal, because Python
builds a `bytes` object for every line, and that costs about 25 ns that no Python code can avoid.

## The new test

`test_reading_stops_at_end_even_inside_a_line` reads three ranges of `DATA` that end inside a line:
inside the first short line, inside the long line after many short lines, and inside the long line
from its start. For each range it checks two things. Every block except the last ends with `\n`. The
lines equal `DATA[start:end].splitlines(keepends=True)`, the lines of exactly those bytes. It then reads
past the file's end, `[0, len(DATA) + 100)`, and expects exactly `DATA`, as when the file shrank.
Five seeded bugs each fail these tests or hang until the suite's timeout (PROGRESS.md, commits 6 and
13): dropping `min(..., end)`, so a long line is read past the range; keeping the whole block instead
of `block[:cut]`; skipping the long-line branch; dropping the `+ 1`, so every block loses its
newline; and dropping the shrink guard, so a short file loops forever on empty reads.

## How to verify it yourself

```sh
python3 -m unittest tests.test_splits -v
printf 'ab\ncde\nfghij\nk' > /tmp/small.txt
python3 -c "
import dagrun.splits as s; s.CHUNK = 8
print(list(s.read_blocks('/tmp/small.txt', 0, 14)), list(s.read_lines('/tmp/small.txt', 0, 14)))"
taskset -c 2 python3 -m bench.splits
```

## How it fits the project

A map task in the word count reads its range with `read_blocks`. Since every block ends at a line end,
and `\n` is whitespace, `block.split()` yields exactly the words of whole lines. No word is ever cut
between two blocks, so counting can also work a block at a time.

## A question to reason through

With the real `CHUNK` of 131,072 bytes and lines of about 48 bytes, about how many bytes does
`read_blocks` read twice while reading a 256 MiB range? What share of the file is that?

**Answer, to check after trying:** each block except the last rereads its unfinished last line, on
average about half a line, about 24 bytes. That holds for about 268,842,039 ÷ 131,072 ≈ 2,051 blocks,
so about 2,051 × 24 ≈ 49,000 bytes are read twice, about 0.02% of the file.
