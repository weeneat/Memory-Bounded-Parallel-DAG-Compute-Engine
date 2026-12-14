# Explanation 017: binding the header's `pack` once

**Commit explained:** `a038f44` "Bind the block header's pack once" (commit 44). It changed only
`dagrun/shm.py`: two module globals, and a new body for `BlockWriter.write`.

## The problem

[Perf record 009](../perf/009-block-writer.md) measured `write()` at 239 ns a row against 155 ns for
`one_loop`, the same work in one loop ([015](015-writer-benchmark.md)). It traced 78.5 ns of the
difference to two attribute lookups that never specialized, `HEADER.pack` and `HEADER.size`, and to
storing `self.pending` back twice a row.

## The change

```python
# Bound once, because the compiler gives an imported name such as HEADER no fast method call: inside
# write(), HEADER.pack and HEADER.size would be looked up again for every record (perf record 009)
PACK, FIT = HEADER.pack, BLOCK - HEADER.size  # a record fits if the block then holds at most FIT bytes

    def write(self, record):
        """Append one record, after writing out the current block if the record would not fit in it."""
        pending = self.pending  # += extends this same bytearray, so nothing needs storing back
        if len(pending) + len(record) > FIT:
            self.flush()
            pending = self.pending  # flush() started a new one
        pending += PACK(len(record))
        pending += record
```

- **`PACK = HEADER.pack`** runs once, when the module is imported. It builds one bound-method object
  that pairs the `Struct`'s C function `pack` with `HEADER`, and keeps it in the module's globals.
- **`FIT = BLOCK - HEADER.size`** is 65,536 − 4 = 65,532. The old test,
  `len(pending) + 4 + len(record) > 65,536`, becomes `len(pending) + len(record) > 65,532`: the same
  test with one addition fewer.
- **`pending = self.pending`** gives the block's buffer a second name, a local variable. Both names
  refer to one object.

## A concrete input, traced

A new writer, then `write(b"2026-12-07T10:09:25Z,GET,/api/orders/37,503,1098")`, the log's first row,
48 bytes. These are the 27 instructions that run, from `work/dis-write-a038f44.txt`, with the
interpreter's stack after each group:

| Instructions | Stack afterwards | What happens |
| --- | --- | --- |
| `RESUME_CHECK` | | Checks the "eval breaker" for pending work such as signals, and that no tool has instrumented the code |
| `LOAD_FAST_BORROW (self)`, `LOAD_ATTR_INSTANCE_VALUE (pending)` | `[buf]` | Reads `self.pending` from a fixed slot of the instance, after checking its type's version tag |
| `STORE_FAST (pending)` | `[]` | The local now names the same empty `bytearray`, `buf` |
| `LOAD_GLOBAL_BUILTIN (len + NULL)`, `LOAD_FAST_BORROW (pending)`, `CALL_LEN 1` | `[0]` | `len(pending)` is 0 |
| the same for `record` | `[0, 48]` | |
| `BINARY_OP_ADD_INT (+)` | `[48]` | |
| `LOAD_GLOBAL_MODULE (FIT)` | `[48, 65532]` | Reads `FIT` from the module's dictionary at a cached index |
| `COMPARE_OP_INT (bool(>))`, `POP_JUMP_IF_FALSE (to L1)` | `[]` | 48 > 65,532 is false, so it jumps past the flush |
| `LOAD_FAST_BORROW (pending)`, `LOAD_GLOBAL_MODULE (PACK + NULL)` | `[buf, PACK, NULL]` | The bound method made at import, and an empty slot for `self` |
| `LOAD_GLOBAL_BUILTIN (len + NULL)`, `LOAD_FAST_BORROW (record)`, `CALL_LEN 1` | `[buf, PACK, NULL, 48]` | |
| `CALL_BUILTIN_FAST 1` | `[buf, b"\x00\x00\x000"]` | Calls the C function with `HEADER` and 48, and gets 4 new bytes |
| `BINARY_OP (+=)` | `[buf]` | `bytearray.__iadd__` appends in place and returns the same object |
| `STORE_FAST (pending)` | `[]` | Puts the same object back in the local's slot |
| `LOAD_FAST_BORROW_LOAD_FAST_BORROW (pending, record)` | `[buf, row]` | One superinstruction pushes two locals |
| `BINARY_OP (+=)`, `STORE_FAST (pending)` | `[]` | The row's 48 bytes are copied in |
| `LOAD_CONST_IMMORTAL (None)`, `RETURN_VALUE` | | Returns `None` |

Afterwards `self.pending` holds 52 bytes, `00 00 00 30` and the row, although `write()` never assigned
to `self.pending`. The local and the attribute are one object, so every append through the local is
an append to the writer's buffer.

**When a block is full.** About 1,280 rows later, `len(pending) + len(record)` exceeds 65,532:

- `self.flush()` writes the block and sets `self.pending` to a **new** `bytearray`.
- The local still names the old one, which is already written. So line 33,
  `pending = self.pending`, reloads it. Without that line, the row would go into the written-out
  buffer and be lost; that is the first seeded bug below.
- The old buffer is freed when the local drops it.

**`borrow`, `NULL` and `IMMORTAL` in the names** are CPython 3.14's reference-counting shortcuts.

- `LOAD_FAST_BORROW` pushes a local without incrementing its reference count, which is safe because the
  frame keeps the object alive until the instruction that uses it is done.
- `NULL` marks the slot that a method call fills with `self`. Calling `len` or `PACK`, it stays empty.
- `None` is immortal: its reference count is never changed at all.

## Why `HEADER.pack` was slow

`HEADER` came from `from dagrun.ipc import HEADER`. `work/imported_call.py` compiles
`def f(n): return H.pack(n)` twice, once with `H` imported and once with `H` assigned in the module,
and prints the attribute instructions:

```
3.10.12 imported [('LOAD_METHOD', 'pack'), ('CALL_METHOD', '')]
3.10.12 assigned [('LOAD_METHOD', 'pack'), ('CALL_METHOD', '')]
3.12.3 imported [('LOAD_ATTR', 'pack')]
3.12.3 assigned [('LOAD_ATTR', 'NULL|self + pack')]
3.14.4 imported [('LOAD_ATTR', 'pack'), ('PUSH_NULL', '')]
3.14.4 assigned [('LOAD_ATTR', 'pack + NULL|self')]
```

The interpreters are this machine's CPython 3.14.4 and those inside the `core22` and `core24` snaps.
3.11 and 3.13 are not installed, so they were not checked.

- **3.10 makes no distinction.** Both forms load the method without building a bound method.
- **3.12 and 3.14 skip the method form for an imported name.** `NULL|self` is that method form: it
  pushes the function and `self` separately, so no bound-method object is built.
- **Why the compiler does this.** Most imported names are modules, such as `os` or `struct`, and a
  module's attribute is fastest through the plain form, which specializes to `LOAD_ATTR_MODULE`. The
  compiler sees only the name, not the object, so it cannot tell that `HEADER` is a `Struct`.
- **The cost at run time.** The plain `LOAD_ATTR` looks `pack` up on `Struct`'s type and builds a new
  bound-method object, which the call uses and then frees. `HEADER.size` is a second plain lookup.
- **Neither ever specialized.** After 10,000 calls, record 009's bytecode still showed plain
  `LOAD_ATTR`.
- **Measured:** `H.pack(5)` costs 100.7 ns through the imported name and 73.9 ns through an assigned
  one.

`PACK` sidesteps all of this. The bound method is built once, and the loop reads it with
`LOAD_GLOBAL_MODULE`, a dictionary read at a cached index.

Elsewhere in `dagrun/`, the only method call on an imported name that is not a module's function is
`traceback.format_exc()`, on the error path. In `ipc.py`, `HEADER.pack` is called where `HEADER` is
assigned, so it gets the method form.

## Why the alias is safe: one object, two names

```python
>>> buf = bytearray(); alias = buf
>>> alias += b"abc"
>>> buf, alias is buf
(bytearray(b'abc'), True)
```

`+=` on a mutable sequence extends it in place, and `__iadd__` returns the same object, so rebinding
`alias` to the result changes nothing. On `bytes`, which is immutable, `+=` builds a new object and
rebinds only the local. `self.pending` would then miss the append, and `write()` would have to store
the result back on every row, as the old code did.

## Seeded bugs

All five are caught by the existing tests, among them the test of the practical baseline
([015](015-writer-benchmark.md)), which compares whole segments:

| Seeded bug | Caught by |
| --- | --- |
| The local is not reloaded after `flush()` | both segment tests: rows after each block are lost |
| `FIT` forgets the header: `BLOCK` instead of `BLOCK - HEADER.size` | the block-length checks and the baseline comparison |
| `>=` instead of `>` | the first block's exact length, 65,536 |
| The header says one byte more than the record | the records read back, and the baseline comparison |
| The local is a copy, `bytearray(self.pending)`, not an alias | all three tests: no record reaches the segment |

## What it gained

From [perf record 010](../perf/010-faster-block-write.md):

- **Time:** 381.0 and 382.8 ms for 2,176,388 rows, 175 ns a row, against 520.9 and 520.2 ms before.
- **In the same process:** 1.37–1.46× faster across eight processes, median 1.40×.
- **Instructions:** a row that fits runs 27, against 37.
- **Gaps:** 1.12–1.13× the fastest CPython loop, down from 1.54×, and 7.5–7.6× the C ideal, down from
  10.2×.
- **Spread between processes:** 1.9%, down from 5.3%.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shm tests.test_bench_shm -v
python3 work/dis_write_a038f44.py          # the 27-instruction path, no generic LOAD_ATTR
python3 work/imported_call.py              # the compiler's choice, on this Python
taskset -c 3 python3 -m bench.shm          # about 380 ms against about 340 ms
```

## How it fits the project

- **The third hot-path fix.** It follows per-block line reading ([003](003-block-reads.md)) and the
  reused receive buffer ([006](006-reused-receive-buffer.md)). As there, a perf record found the
  cause before any code changed, and the following record measured the effect.
- **A rule for later code:** in a loop that runs per record, never call a method through an imported
  name that is not a module; bind the method once.
- **Next in milestone 2:** the reader, which maps one block and returns its records.

## A question to reason through

The alias works because a `bytearray` is mutable. Suppose the block were kept as `bytes` instead, and
`write()` did `pending = pending + PACK(n) + record` and then `self.pending = pending`. How many bytes
would be copied while one 64 KiB block fills with 1,280 rows of 47 bytes, compared with the `bytearray`
version? What does that make the cost of one row grow with?
