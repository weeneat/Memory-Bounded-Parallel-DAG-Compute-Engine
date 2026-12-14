# Explanation 036: the end marker

**Commit explained:** `85c2fda` "End each run with a zero length" (commit 92). It changes
`dagrun/shuffle.py`, 7 lines added and 3 removed, and two tests in `tests/test_shuffle.py`.

## What it is for

**Explanation 035 found a gap.** A run cut exactly at a block boundary read as a shorter, valid run,
with no error. Nothing in the file said how many blocks should follow.

**Now every run ends with four zero bytes.** `read_run` stops there, and it raises if the file ends
before the marker. A run cut anywhere now raises.

## A concrete input, traced

`work/end_trace_85c2fda.py` writes explanation 035's three log rows, then cuts the truncation test's
run four ways (`work/end-trace-85c2fda.txt`):

```
three rows: write_run returned 101; first 6 bytes 5d 00 00 00 78 01; last 8 bytes be d2 23 1d 00 00 00 00
headers read_run meets: ['5d 00 00 00', '00 00 00 00'] END is 00 00 00 00
records back: 3
no records: 4 bytes: b'\x00\x00\x00\x00' -> []
the test's run: 22863 bytes, the second block starts at 17235
cut in the end marker, 22862 bytes kept: EOFError: the run work/end-trace-2528014/test ends without its end marker
cut at the end marker, 22859 bytes kept: EOFError: the run work/end-trace-2528014/test ends without its end marker
cut in the last block, 22858 bytes kept: error: Error -5 while decompressing data: incomplete or truncated stream
cut at the first block's end, 17235 bytes kept: EOFError: the run work/end-trace-2528014/test ends without its end marker
```

### Three rows

The run is now 101 bytes instead of 97:
- 4 bytes of length;
- the 93-byte block, ending with its Adler-32 `be d2 23 1d`;
- `00 00 00 00`, the marker.

**`read_run` meets two headers.**
1. **`5d 00 00 00`:**
   - it differs from `END`, and it is 4 bytes long;
   - so it is a length, 93;
   - the block is read, decompressed and handed out record by record.
2. **`00 00 00 00`:** it equals `END`, so the loop ends, `with` closes the file, and the generator
   finishes.

**An empty list now makes a 4-byte run,** the marker alone, which reads back as no records.

### The four cuts

The truncation test's run holds `b"0"` to `b"9999"` in two blocks:
- the first block takes bytes 0 to 17,234, its 4-byte length included;
- the second takes bytes 17,235 to 22,858;
- the marker takes the last four bytes, 22,859 to 22,862.

| Cut | Bytes kept | What `read_run` meets | Raises |
| --- | --- | --- | --- |
| inside the marker | 22,862 | a header of 3 bytes | `EOFError` |
| at the marker | 22,859 | `b""` after the last block | `EOFError` |
| inside the last block | 22,858 | 5,619 bytes where the header promised 5,620, so `zlib.decompress` lacks one byte of the checksum | `zlib.error` |
| at the first block's end | 17,235 | `b""` after the first block | `EOFError` |

**The second and fourth cuts fall between blocks, the gap explanation 035 showed.** Before this
commit, a run cut there ended early with no error.

**The error comes after the records of the whole blocks.** A reader cannot know that a run is cut
until it reaches the cut. In the fourth case, the consumer has already received the first block's 7,404
records when `EOFError` arrives.
- **That is why the engine treats an exception as the failure of the whole task attempt.** It discards
  the attempt's output rather than keeping what arrived before the error (DESIGN.md step 4: only
  successful attempts are committed).

## The changes, line by line

The module's docstring gained one sentence: "A zero length ends the run."

```python
END = LENGTH.pack(0)  # no block compresses to nothing, so a zero length can mark the run's end
```

**Why zero cannot be a block's length.** zlib's smallest output is 8 bytes:
- the 2-byte header;
- an empty final deflate block;
- the 4-byte checksum.

`zlib.compress(b"", 1)` is `78 01 03 00 00 00 00 01`. And `write_run` never compresses anything that
small: a marshalled empty list is 5 bytes and compresses to 11.

**So a header of zero is free to mean "no more blocks".** It costs no flag bit and no other format
change.

```python
        f.write(END)  # without it, a run cut short at a block boundary would read as a shorter run
        return f.tell()
```

**The marker goes after the loop, inside `with`.**
- **It is the last thing written,** so a run that has it was written to the end.
- **`f.tell()` now counts it.** The run of three rows reports 101.

```python
        while (header := f.read(LENGTH.size)) != END:
```

**The parentheses matter.** `:=` binds more loosely than any comparison. Without them,
`header := f.read(4) != END` would store the comparison's result in `header`, a `bool`; the trace
script tried it and got `True`.

**The loop now stops on the marker, not on an empty read.**

```python
            if len(header) < LENGTH.size:
                raise EOFError(f"the run {path} ends without its end marker")
```

**At the end of the file, `f.read(4)` returns fewer than 4 bytes:**
- none, if the cut falls between blocks;
- one to three, if it falls inside a header or inside the marker.

Either way, the marker is missing.

**`EOFError` is what the standard library raises for data that ends too soon.** `marshal.load` and
`pickle.load` do the same. The message names the run's path, so a failed task's log says which file
was cut.

**Before this commit, a header of one to three bytes reached `LENGTH.unpack`,** which raised
`struct.error`, as explanation 035's trace showed. Now every short header raises the same `EOFError`.

**In bytecode, the old test was `TO_BOOL` and a jump.** The new one adds nine instructions a block:
- `LOAD_GLOBAL END` and `COMPARE_OP`, in place of `TO_BOOL`;
- `LOAD_GLOBAL len`, `LOAD_FAST_BORROW header` and `CALL`;
- `LOAD_GLOBAL LENGTH`, `LOAD_ATTR size`, `COMPARE_OP` and a jump.

The listing is in `work/dis-read-run-85c2fda.txt`.

**Record 021 timed the check alone at 32.5–33.6 ns a block:** 0.056–0.058 ms for the 1,734 blocks of
100 MiB of rows, 0.02% of a read. The whole runs showed no measurable change.

## The tests

```python
    def test_a_run_is_never_overwritten_and_no_records_make_an_empty_one(self):
        self.assertEqual(write_run(self.path, []), LENGTH.size)  # the end marker alone
```

An empty run is no longer an empty file. It is 4 bytes, the marker, so that an empty file, which is
what a crash right after creating the file leaves, raises.

```python
    def test_a_run_cut_anywhere_raises_rather_than_ending_early(self):
        size = write_run(self.path, [b"%d" % i for i in range(10_000)])
        with open(self.path, "rb") as f:
            first = LENGTH.size + LENGTH.unpack(f.read(LENGTH.size))[0]  # where the second block starts
```

**`size` is the run's size, from `write_run` itself:** 22,863.

**`first` is the first block's 4-byte length plus its 17,231 compressed bytes:** 17,235, where the
second block's header begins.

There is a second block because the 10,000 records would take 88,895 bytes as one marshalled list. That
is more than one 65,536-byte block.

```python
        cases = {"in the end marker": (size - 1, EOFError), "at the end marker": (size - 4, EOFError),
                 "in the last block": (size - 5, zlib.error), "at the first block's end": (first, EOFError)}
        for where, (length, error) in cases.items():
            with self.subTest(where):
                os.truncate(self.path, length)
                with self.assertRaises(error):
                    list(read_run(self.path))
```

**A dictionary keeps its insertion order** (Python 3.7+). The cuts therefore run from the longest file
to the shortest: 22,862, 22,859, 22,858 and 17,235 bytes.

**`os.truncate(path, length)` calls `truncate(2)`,** which sets the file's size.
- **Shrinking drops the tail.**
- **Growing would add zeros,** which is why the order matters; see the question below.

**`self.subTest(where)` reports each case on its own.** If one fails, the test still runs the rest and
names the failing case.

## Seeded bugs

Each was put into `dagrun/shuffle.py` alone, and the whole suite run against it:

| Bug | Caught by |
| --- | --- |
| `END` never written | all four run tests: every read raises `EOFError` |
| The short-header check removed | the cut test: `struct.error` instead of `EOFError` |
| The old loop, `while header := f.read(4):` | all four run tests: the marker is taken for a block of length 0, and `zlib.decompress(b"")` raises |
| `END` written first, as well as last | all four run tests: every run reads as empty, and an empty one is 8 bytes |
| Only an empty header checked, `if not header:` | the cut test: the 3-byte header raises `struct.error` |

All five are caught.

## The decision

| Option | What it costs | Verdict |
| --- | --- | --- |
| A zero length after the last block | 4 bytes and 33 ns a block | **kept**: the run checks itself wherever it is read |
| Pass each run's size to `read_run` | an argument that every caller must carry and check | rejected |
| A block count in a header | `write_run` would seek back and fill it in after the last block; a crash between the two leaves a wrong count | rejected |

## What it still does not catch

**A run cut at a block boundary and then extended with zeros reads as a shorter run.** The zeros
begin with a valid marker. The check found 7,404 records and no error.
**Something must grow the file after the cut for that to happen.** The engine never does: it writes
each run once, with `"x"`, and only reads it afterwards.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle -v
python3 work/end_trace_85c2fda.py
taskset -c 3 python3 work/end_marker_7fc65ac_vs_85c2fda.py
```

## How it fits the project

- **The format is the one explanation 035 traced, plus four bytes at the end.**
- **Milestone 5 kills workers mid-task** (DESIGN.md step 7). A worker killed during `write_run` leaves
  a run without its marker.
  - The coordinator deletes such files.
  - If any were read anyway, the read would now fail loudly.
- **Next: the spill buffer.** It holds records up to 80% of a budget, sorts them, and calls
  `write_run`.

## A question to reason through

The cut test shrinks the file four times, from 22,862 bytes down to 17,235.
1. Suppose the dictionary listed "at the first block's end" first. The next case would call
   `os.truncate(path, 22_862)` on a 17,235-byte file. What would the file hold after byte 17,235?
2. What would `read_run` then return, and would `assertRaises(EOFError)` pass?
3. Why would a marker of four nonzero bytes, such as `LENGTH.pack(1)`, have caught that case? Why can
   a length of 1 never belong to a real block either?
