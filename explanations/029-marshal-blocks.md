# Explanation 029: packing each block as one marshalled list

**Commit explained:** `594c24b` "Pack each block as one marshalled list" (commit 73). It changed
`dagrun/shm.py`'s block format and `tests/test_shm.py`'s checks of it.

## What it is for

[Perf record 015](../perf/015-transfer.md) found where the descriptor method's time went: about 190 ns
of Python per row on each side.
- `BlockWriter.write` packed a 4-byte length and the row into a `bytearray`.
- `read_block` unpacked each length and sliced each row out.

`marshal` can do both in C. It is the module that writes and reads Python's `.pyc` files. Given a list of
`bytes` objects, `marshal.dumps(records, 2)` writes them out in C and `marshal.loads` rebuilds the list
in C. Record 015 measured 37.3 ns a row to encode and 17.0 ns to decode.

This commit changes what a block holds. It keeps `write(record)`'s interface, so it measures the reading
side's gain alone ([perf record 016](../perf/016-marshal-blocks.md)). The next commit lets `write` take a
whole list.

## A concrete input, traced

`work/marshal_trace_594c24b.py` writes the log's first two rows and an empty row
(`work/marshal-trace-594c24b.txt`):

```
wrote 48 bytes: pending 1 records, size 58
wrote 45 bytes: pending 2 records, size 108
wrote  0 bytes: pending 3 records, size 113
descriptors: [('dagrun-2517500-trace', 0, 113)]
    0: 5b 03 00 00 00 73 30 00 00 00 32 30 32 36 2d 31 32 2d 30 37 54 31 30 3a
   24: 30 39 3a 32 35 5a 2c 47 45 54 2c 2f 61 70 69 2f 6f 72 64 65 72 73 2f 33
   48: 37 2c 35 30 33 2c 31 30 39 38 73 2d 00 00 00 32 30 32 36 2d 31 32 2d 30
   72: 37 54 30 33 3a 32 33 3a 33 37 5a 2c 47 45 54 2c 2f 61 70 69 2f 69 74 65
   96: 6d 73 2f 35 39 2c 32 30 30 2c 37 37 73 00 00 00 00
read_block: [b'2026-12-07T10:09:25Z,GET,/api/orders/37,503,1098', b'2026-12-07T03:23:37Z,GET,/api/items/59,200,77', b'']
three rows of 30,000 bytes: [('dagrun-2517500-trace2', 0, 60015), ('dagrun-2517500-trace2', 61440, 30010)]
a str: records must be bytes: a block of 12 bytes, not 11
```

### The running size

- **A new writer starts at size 5:** the list's own prefix, before any record.
- **Each record adds 5 bytes and its own:**
  - the 48-byte row brings it to 5 + 5 + 48 = 58;
  - the 45-byte row to 58 + 5 + 45 = 108;
  - the empty row to 113. An empty record still costs its 5-byte prefix.
- **`close()` flushes the pending list as one block of exactly 113 bytes,** the size the writer
  predicted.

### The bytes of the block

| Offset | Bytes | Meaning |
| --- | --- | --- |
| 0 | `5b` | `[`: marshal's type code for a list |
| 1 | `03 00 00 00` | 3 items, as a 4-byte little-endian integer |
| 5 | `73` | `s`: the type code for `bytes` |
| 6 | `30 00 00 00` | the length, 0x30 = 48, little-endian |
| 10 | `32 30 32 36 ...` | the 48 bytes of `2026-12-07T10:09:25Z,...`, as written |
| 58 | `73 2d 00 00 00` | `s`, length 0x2d = 45 |
| 63 | ... | the 45 bytes of the second row |
| 108 | `73 00 00 00 00` | `s`, length 0: the empty row |

- **This is still a block of length-prefixed records,** as DESIGN.md says: a 5-byte prefix where the
  old format had a 4-byte one. The lengths are now little-endian (the low byte first), where the old
  format used network byte order.
- **No byte has its top bit set.** In formats 3 and later, marshal may set bit 0x80 of a type code (`[`
  would become `db`, `s` would become `f3`). That flag marks an object that later bytes can refer back
  to, and keeping track of it costs a table entry per object. Format 2 has no such flag.
- **`read_block` returns the three rows,** rebuilt by `marshal.loads` straight from the mapped block.

### A block that fills

Three rows of 30,000 bytes:
- **the first two make 5 + 2 × (5 + 30,000) = 60,015 bytes;**
- **a third would make 90,020**, more than `BLOCK` (65,536), so `write` flushes the first two
  before adding it;
- **the next block starts at 61,440,** the first multiple of 4,096 at or after 60,015, and holds 5 + 5 +
  30,000 = 30,010 bytes.

### A record that is not bytes

`"é"` is a `str` of one character, so the writer counts 5 + 5 + 1 = 11 bytes.
- Marshal writes it as a string of UTF-8, where `é` takes two bytes: the block has 12.
- `flush` compares the two and raises `TypeError`, instead of writing a block whose descriptor would
  disagree with the size the writer had counted.

## The code, line by line

### The module's header

```python
"""Records in 64 KiB blocks of /dev/shm segments, which processes pass as (name, offset, length).

A segment is a file in /dev/shm, a RAM-backed filesystem. Each block is one list of records, each bytes,
in marshal's format 2, which C code packs and parses: a type byte and a 4-byte count, then a type byte,
a 4-byte length and the bytes of each record. Each block starts where mmap can map from, so that a reader
can map one block instead of receiving its bytes through a socket.
"""

import marshal
import mmap
import os
```

- **The docstring now describes the new layout.**
- **`from dagrun.ipc import HEADER` is gone:** blocks no longer use the frame header's `struct`.

```python
BLOCK = 64 * 1024  # the most bytes in a block, unless one record is longer
SHM = "/dev/shm"
VERSION = 2  # marshal's format 2 has no back-references: it writes every record out in full
PREFIX = 5  # what it writes before the list and before each record: a type byte and a 4-byte number
```

- **`VERSION = 2`** is passed to every `marshal.dumps`. The default in Python 3.14 is format 5, which
  tracks references, as record 015 measured (58.3 against 37.3 ns a row).
- **`PREFIX = 5`** makes every size computable from `len()` alone: n records take 5 + Σ(5 + len)
  bytes.
- **Removed:** `PACK`, `UNPACK`, `HEAD` and `FIT`, the bound methods and sizes of the 4-byte header.
  Record 010 had bound them once for speed. With no Python loop over records left in the reader, and
  none in the next writer, there is nothing for them to speed up.

### `BlockWriter`

```python
    def __init__(self, name):
        self.name, self.offset, self.blocks, self.pending, self.size = name, 0, [], [], PREFIX
```

- **`pending` is now a list of the records themselves,** not a `bytearray` of packed bytes. Appending a
  record stores a reference, without copying its bytes.
- **`size` is the size the pending block will have,** starting with the list's prefix.

```python
    def write(self, record):
        """Append one record, after writing out the current block if the record would not fit in it."""
        if self.size + PREFIX + len(record) > BLOCK:
            self.flush()
        self.pending.append(record)
        self.size += PREFIX + len(record)
```

- **The test is the same as before,** in the new units. If this record would take the block past
  `BLOCK`, the pending records are written out first.
- **A record longer than a block still gets one of its own.** When `pending` is empty, `flush` does
  nothing, the record is appended anyway, and the next `write` or `close` writes it alone.
- **Exactly `BLOCK` is allowed:** `>` rather than `>=`. The test's two records of 32,761 and 32,760 bytes
  fill a block to 65,536 bytes.

```python
    def flush(self):
        """Write the pending records, if any, as one block, so that the next record starts a new block."""
        if not self.pending:
            return
        block = marshal.dumps(self.pending, VERSION)
        length = len(block)
        if length != self.size:  # a record other than bytes may not take PREFIX + len() bytes
            raise TypeError(f"records must be bytes: a block of {length} bytes, not {self.size}")
        if os.pwrite(self.fd, block, self.offset) != length:
            raise OSError(f"short write to {SHM}/{self.name}")
        self.blocks.append((self.name, self.offset, length))
        # mmap maps only from multiples of 4096 bytes on Linux; the gap up to one is left unwritten
        self.offset += length + -length % mmap.ALLOCATIONGRANULARITY
        self.pending, self.size = [], PREFIX
```

- **`marshal.dumps(self.pending, VERSION)`** encodes the whole list in C and returns a new `bytes`
  object.
- **The size check** guards the promise that a block never exceeds `BLOCK` unless one record does.
  - `bytes` and `bytearray` records always pass.
  - A `str` passes only when it is ASCII, and then comes back from `read_block` as a `str`.
  - An `int` fails earlier, at `len(record)` in `write`.
- **The rest is unchanged:**
  - `pwrite` at the block's offset;
  - the descriptor;
  - the next offset rounded up to a multiple of 4,096.
- **The reset gives a new list and a size of 5.** A new list, rather than `clear()`, because `marshal`
  has finished with the old one and nothing else holds it, so it is simply freed.

### `read_block`

```python
    with window:  # marshal copies each record out, so none keeps the mapping open after the return
        return marshal.loads(window)
```

- **`marshal.loads` accepts the `mmap` object directly.** It takes any object that supports the
  buffer protocol: a C-level interface through which an object lends out its memory.
  - The mapping is read in place.
  - Each record is copied into a new `bytes` object, as slicing used to do.
- **The mapping can close safely on return.** `marshal.loads` has released the buffer, and no `bytes`
  object refers to the mapped pages.
- **The eight-line loop is gone:** the lengths, the slices and the appends now happen inside
  `marshal.loads`.

## The tests

### Parsing a block independently

```python
def read_records(name, offset, length):
    """Parse one block's records, reading the segment as a plain file."""
    with open(os.path.join(SHM, name), "rb") as f:
        data = os.pread(f.fileno(), length, offset)
    if data[:1] != b"[" or any(data[i:i + 1] != b"s" for i in record_starts(data)):
        raise ValueError("not a list of bytes in marshal's format 2")
    return marshal.loads(data)


def record_starts(data):
    """Where each record's type byte sits in a marshalled list of bytes."""
    pos, count = PREFIX, int.from_bytes(data[1:PREFIX], "little")
    for _ in range(count):
        yield pos
        pos += PREFIX + int.from_bytes(data[pos + 1:pos + PREFIX], "little")
```

- **`marshal.loads` alone would accept any format.** The helper first walks the block itself and
  requires every type byte to be a plain `[` or `s`.
  - A writer using format 5 would put `db` and `f3` there, and the tests would fail.
  - The seeded bug that changes `VERSION` to 5 is caught this way.
- **`int.from_bytes(..., "little")`** reads a 4-byte little-endian number.
- **`data[i:i + 1]`, not `data[i]`:** indexing `bytes` gives an `int`, while a one-byte slice gives
  `bytes`, comparable with `b"s"`.

### The packing test's sizes

```python
        a, b = b"a" * 32_761, b"b" * 32_760  # 5 + (5 + 32,761) + (5 + 32,760): a block exactly
        tight = b"t" * (BLOCK - 18)  # leaves 8 bytes, one short of what a 4-byte record takes
        records = [a, b, b"x" * (2 * BLOCK), tight, b"four"]
        ...
        self.assertEqual([length for _, _, length in blocks[:3]], [BLOCK, 2 * BLOCK + 2 * PREFIX, BLOCK - 8])
```

- **Two records fill a block to the byte:** 5 + 32,766 + 32,765 = 65,536. The old test used two equal
  halves, but 65,536 − 15 is odd, so the halves now differ by one byte.
- **The long record's block is 2 × BLOCK + 10:** the list's prefix and the record's.
- **`tight` leaves 8 bytes free,** and `b"four"` needs 9, so it starts the next block. That block's
  length, `BLOCK - 8`, proves the cut came exactly there.
- **The last loop's "did not fit" check** now adds `PREFIX` instead of the old header's 4 bytes.

### The refused record

```python
    def test_a_record_that_is_not_bytes_is_refused_rather_than_misplaced(self):
        writer = self.writer("str")
        writer.write("é")  # marshal writes it as 2 bytes of UTF-8, though len() counts 1
        with self.assertRaisesRegex(TypeError, "records must be bytes"):
            writer.flush()
        os.close(writer.fd)
```

- **`flush` is called directly,** because `close` would raise before closing the descriptor. The test
  then closes it itself.
- **That gap in `close` goes away in the next commit,** where `close` no longer writes anything.

### Seeded bugs

| Bug | Caught by |
| --- | --- |
| `VERSION = 5` | the format check in `read_records` (three tests) |
| `PREFIX = 4` | every test that writes a block: the size check fails |
| No size check | the refused-record test |
| `size` not reset after a flush | the size check, in six tests |
| A block cut at `>= BLOCK` | the packing test's exact fit |
| `close` without a final flush | six tests: the last records are missing |
| Offsets not rounded up to 4,096 | five tests: `mmap` refuses the offset |
| `size` grown without the prefix | the size check, in seven tests |

## The result

From [perf record 016](../perf/016-marshal-blocks.md), in one process with the previous version:
- **reading:** 370–374 ms became 67–68 ms, 5.5× faster, 31 ns a row;
- **writing:** 402–404 ms became 299–300 ms, 1.34× faster;
- **the transfer at 97.9 MiB:** 0.365–0.379 s instead of 0.785–0.821 s. The queue, at 0.232–0.235 s,
  still wins.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm -v
python3 work/marshal_trace_594c24b.py
python3 -c "import marshal; rows = [b'ab']; print(marshal.dumps(rows, 2), marshal.dumps(rows))"
taskset -c 3 python3 work/shm_compare_594c24b.py
```

The third command prints the same list in format 2 and in the default format:
`b'[\x01\x00\x00\x00s\x02\x00\x00\x00ab'` against `b'\xdb\x01\x00\x00\x00\xf3\x02\x00\x00\x00ab'`.
The default format flags an object only when something else also refers to it, so a list written out
as a literal inside the call, `marshal.dumps([b'ab'])`, keeps a plain `[`.

## How it fits the project

- **The producer is now the slow side.** It spends 80% of the descriptor method's CPU, calling `write`
  once per row.
- **The next commit takes whole lists.** `write(records)` will cut them into blocks by summing lengths in
  C, which record 016 measured at 116 ms against today's 300.

## A question to reason through

A `str` record that is pure ASCII passes the size check and comes back from `read_block` as a `str`,
not `bytes`. Is that a problem for the engine? Think about what a reduce task does with a record, and
about two map tasks writing the same key, one as `str` and one as `bytes`.
