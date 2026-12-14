# Explanation 062: placing keys in hash partitions

**Commit explained:** `200ce94` "Place keys in hash partitions the same in every process" (commit 169).
- **`dagrun/shuffle.py`** gains `place`.
- **`tests/test_shuffle.py`** gains `PlaceTest`.

## Why it exists

**This is the first piece of running a plan's stages on workers.**
- A stage that ends in a hash shuffle, such as the reference job's `read_csv → filter → map`, runs as
  one map task per byte range.
- Each task cuts its output by key into partitions, one per reduce task.
- `group_by_key` needs every value of a key in one reduce task. So every map task must send a key to the
  same partition.

**The aggregate job already does this for `bytes` keys, with `zlib.crc32(key) % partitions`**
(explanation 044). A plan's keys can be `str`, `int`, `float` or tuples, so they need turning into bytes
first.

## A concrete input, traced

**`work/place-trace-200ce94.txt`, for four partitions:**

```
'/api/orders'        str() '/api/orders'          bytes b'/api/orders'             crc32  316262606 = 0x12d9c8ce; % 4 = 2   (str() returned the key itself)
'/api/users/3'       str() '/api/users/3'         bytes b'/api/users/3'            crc32 4270626360 = 0xfe8c9638; % 4 = 0   (str() returned the key itself)
7                    str() '7'                    bytes b'7'                       crc32 1790921346 = 0x6abf4a82; % 4 = 2
2.5                  str() '2.5'                  bytes b'2.5'                     crc32 2233083363 = 0x851a25e3; % 4 = 3
('/api/users', 1)    str() "('/api/users', 1)"    bytes b"('/api/users', 1)"       crc32 2932692563 = 0xaecd5653; % 4 = 3
b'raw'               str() "b'raw'"               bytes b"b'raw'"                  crc32 3393744828 = 0xca486fbc; % 4 = 0
hash(key) % 4 with PYTHONHASHSEED=1: [3, 0, 2, 3, 1, 2, 1, 2]
hash(key) % 4 with PYTHONHASHSEED=2: [3, 1, 2, 3, 1, 2, 3, 2]
place(key, 4) in this process:      [2, 0, 1, 2, 2, 3, 3, 0]
```

(The trace's eight keys also include `'/api/items/0'` and `-3`.)

**`/api/orders` goes to partition 2, as in DESIGN's walk through the reference job.** A `str` key encodes
to the same bytes the aggregate job hashes.

**The two `hash()` lines differ for `'/api/users/3'` and for the tuple.** Each line comes from a fresh
interpreter with its own seed. `place` gives one answer, whatever the seed.

## The code, line by line

```python
def place(key, partitions):
    """Return key's hash partition: crc32 of its str(), which, unlike hash(), is the same in every process
    and every run for keys of one type among str, bytes, int, float and tuples of them. A str is its own
    str(), so no copy is made of it, as repr() would make."""
    return zlib.crc32(str(key).encode()) % partitions
```

**`str(key)` turns the key into text.**
- For a `str`, `str()` returns the very same object. The trace marks those lines.
- An `int`, `float` or tuple gets its usual text: `'7'`, `'2.5'`, `"('/api/users', 1)"`.
- That text depends only on the value, so equal keys of one type give equal text in every process.

**`.encode()` turns the text into UTF-8 bytes,** since `crc32` reads bytes, not characters.

**`zlib.crc32` computes the CRC-32 checksum of those bytes.**
- It is the same checksum that zip files and Ethernet frames carry.
- In Python 3 the result is always an unsigned 32-bit number, 0 to 4,294,967,295.
- It is not a secure hash, but it spreads keys evenly, and it is fixed: the same bytes give the same
  number on any machine.

**`% partitions` maps that number onto `0 … partitions − 1`.**

## Why not `hash()`

**`hash()` of a `str` or `bytes` is randomized.**
- **Each interpreter picks a secret seed at startup,** unless the `PYTHONHASHSEED` environment variable
  fixes it, and hashes text with SipHash-1-3 keyed by that seed (`sys.hash_info.algorithm` is
  `siphash13`).
- **This defends dictionaries against inputs crafted to collide.**
- **The trace's `int` and `float` hashes did not change.** Numbers are not randomized: `hash(7)` is 7
  in every process.

**Forked workers would agree with each other.** A fork copies the coordinator's memory, seed included.

**Two separate runs would not.**
- Milestone 5 compares a run that loses workers to SIGKILL with a clean run, by SHA-256.
- A hash shuffle's output comes partition by partition, so a key in another partition comes out in
  another place.
- Every run must therefore cut the same way.

## Why not `repr()`

**`repr()` is just as fixed for these types,** and the first version of this commit used it. A seeded
bug that replaced it with `str()` survived, because both are correct.

**`repr()` of a `str` builds a new string with quotes,** and escapes any special characters. Record 045
measured the choice for a 14-character key:
- `str()`: 127.7 ns;
- `repr()`: 181.0 ns.

## The limit: keys of one type

**`1`, `1.0` and `True` are equal, and hash equally, so a `dict` treats them as one key.**
`run_local`'s `group_by_key` would put them in one group.

**`str()` gives `'1'`, `'1.0'` and `'True'`.** They may land in three partitions, as three groups.

**The docstring therefore asks for keys of one type.** The shuffle's sorted runs will need that anyway,
since keys of mixed types often cannot be compared.

**A key whose `str()` includes its memory address,** like a plain object's
`<K object at 0x7f…>`, would differ between processes. Such keys are out too.

## The test

```python
keys = [f"/api/items/{i}" for i in range(20)] + [7, -3, 2.5, ("/api/users", 1), b"raw"]
code = (f"from dagrun.shuffle import place; keys = {keys!r}\n"
        "print(([place(key, 4) for key in keys], [hash(key) % 4 for key in keys]))")
root, runs = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), []
for seed in ("1", "2"):  # a fresh interpreter each time, with its own seed for hash()
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True,
                         env={**os.environ, "PYTHONHASHSEED": seed}, check=True).stdout
    runs.append(ast.literal_eval(out))
```

**`subprocess.run` starts a new interpreter** with `python3 -c code`. It waits for it to exit, so no
process outlives the test.
- `cwd=root` runs it in the repository, so `import dagrun` finds the package.
- `env` copies this process's environment and sets `PYTHONHASHSEED`.
- `check=True` raises if the child fails.

**The child prints a tuple of two lists.** `ast.literal_eval` reads it back. It accepts only literals,
never runs code.

**A first version printed the two lists separated by a space.** `literal_eval` rejected that, since
`[…] […]` parses as indexing one list with the other.

```python
self.assertEqual(runs[0][0], runs[1][0])
self.assertEqual(runs[0][0], [place(key, 4) for key in keys])
self.assertEqual(sorted(set(runs[0][0])), [0, 1, 2, 3])  # all four partitions get keys
self.assertNotEqual(runs[0][1], runs[1][1])  # a str's hash() depends on the process's seed
```

1. **Both children, and this process, place every key the same.**
2. **All four partitions get keys,** so a `place` that returned one partition for everything fails.
3. **The children's `hash()`es differ.** That shows the test really ran under two seeds. For 20 path
   keys, two seeds agreeing everywhere has a chance of about 4⁻²⁰.

**Three seeded bugs, all caught:**
- `hash(key) % partitions`;
- `% 1`;
- `id(key) // 16 % partitions`, an address.

## Cost

**Record 045, on the reference job's 99,375 error paths:** 146.3 ns a key.
- 1.35× an inline `crc32(k.encode()) % 4`; the difference is the call and `str()`.
- 18.4× an estimated 7.9 ns in C.

**`int` keys cost 183.4 ns,** since `str()` builds a string for them.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.PlaceTest -v
CODE=work/code-200ce94 python3 work/place_trace_200ce94.py      # the trace above
for seed in 1 2; do PYTHONHASHSEED=$seed python3 -c "print(hash('/api/orders') % 4)"; done   # differ
python3 -c "import zlib; print(zlib.crc32(b'/api/orders') % 4)"    # 2, always
```

## How it fits the project

**Next, a shuffle buffer uses `place` to cut a task's `(key, value)` pairs into runs:**
- one run per partition;
- each sorted by key;
- equal keys in the order they came.

**Then reduce tasks merge each partition's runs and group them.**

## Questions to reason through

1. A plan groups by a key that is sometimes the `int` 200 and sometimes the `str` `"200"`. Where do the
   two land, and does `run_local` agree?
2. Why does it not matter for correctness that `crc32` is not a secure hash? What would an attacker who
   chose the input keys be able to do to a job?
3. With 4 partitions and 300 distinct paths, how evenly would you expect `place` to spread the keys? The
   reference job's paths are not equally frequent. What decides each reduce task's share of the work:
   keys or pairs?
