# Explanation 044: folding partials by key

**Commit explained:** `e812b46` "Fold partials by key on the map side" (commit 116).
- **`dagrun/combine.py`, 41 lines, is new:** `bound` and `CombineBuffer`.
- **`tests/test_combine.py` is new.**

## Why it exists

**Milestone 3 asks the engine to "combine SUM, COUNT, MIN and MAX on the map side".**

**DESIGN.md's reference job counts rows per path.** Each row becomes a pair such as `("/api/orders", 1)`.
- **Without a combiner, every pair crosses the shuffle:** one per row, 44.6 million for the 2 GiB log.
- **The log has only 300 distinct paths** (`cut -d, -f3 | gnusort -u | wc -l`).
- **With a combiner, a map task holds one running count per path** and sends at most 300 pairs, however
  many rows it reads.

**This is the map-side half.**
- It folds pairs into partial aggregates, called partials.
- It writes them as runs the reduce can merge.

**The next commit bounds its memory.** Later ones fold the runs again on the reduce side.

**DESIGN.md chose a hash map that folds each pair as it arrives,** as Spark's `reduceByKey` does.
- Hadoop instead buffers every pair and combines a sorted buffer only when it spills.
- With 300 keys, the hash map never fills.

## A concrete input, traced

```python
buffer = CombineBuffer("work/m0", 4, operator.add)
buffer.extend([(b"/api/orders", 5), (b"/api/users/3", 2), (b"/api/orders", 9)])
buffer.spill()
```

**1. `extend` reads the three pairs** (`work/combine-trace-e812b46.txt`):

| Pair | `key in entries`? | What happens | `entries` after |
| --- | --- | --- | --- |
| `(b"/api/orders", 5)` | no | stored as it is | `{b"/api/orders": 5}` |
| `(b"/api/users/3", 2)` | no | stored | `{b"/api/orders": 5, b"/api/users/3": 2}` |
| `(b"/api/orders", 9)` | yes | `operator.add(5, 9)` replaces the partial | `{b"/api/orders": 14, b"/api/users/3": 2}` |

**2. `spill` sorts each key into a partition by CRC-32:**

```
crc32(b'/api/orders')  =   316,262,606 = 0x12d9c8ce; % 4 = 2
crc32(b'/api/users/3') = 4,270,626,360 = 0xfe8c9638; % 4 = 0
```

`parts` becomes `[[b"/api/users/3"], [], [b"/api/orders"], []]`.

**3. It writes one run for each partition that has keys,** in partition order. Each run is named by
how many runs came before it.

| Run | Partition | Holds | File |
| --- | --- | --- | --- |
| `m0-0` | 0 | `[(b"/api/users/3", 2)]` | 43 bytes |
| `m0-1` | 2 | `[(b"/api/orders", 14)]` | 43 bytes |

**The 43 bytes of `m0-1` follow explanation 035's run format:**

```
23 00 00 00                    the block's compressed length: 0x23 = 35
78 01 8b 66 64 ... 05 a3       35 bytes of zlib: header 78 01 (level 1), data, Adler-32 checksum
00 00 00 00                    END
```

**The marshalled block is 31 bytes,** and it grew to 35 when compressed.
- **The block:** 5 for the list, 5 for the tuple, 5 + 11 for the key, 5 for the int.
- **Why it grew:** zlib adds a 2-byte header and a 4-byte checksum, which outweigh what it saves on so
  few bytes. Real spills are thousands of pairs, and record 028 saw 9.5×.

**4. `entries.clear()` empties the dict,** so `buffer.entries` is `{}`. `buffer.runs` is
`[(0, ".../m0-0", 43), (2, ".../m0-1", 43)]`.

## The code, line by line

```python
def bound(pair):
    """At least a pair's marshalled length less PREFIX, if its partial is a float or an int below 2**60."""
    return len(pair[0]) + 18  # 5 bytes for the tuple, 5 for the key's header, 5 to 13 for the partial
```

**`cuts` needs each record's marshalled length less `PREFIX`** (explanation 043).

**A partial's length depends on its value:**

| Partial | Marshal record | Bytes |
| --- | --- | --- |
| An int that fits in 32 bits | `'i'` | 5 |
| A float | `'g'` | 9 |
| A larger int | `'l'`, a 4-byte digit count, then 2 bytes per 15-bit digit | up to 13 below 2⁶⁰, since that is four digits |

**So 5 + 5 + 13 = 18 covers every partial a 64-bit counter or sum would hold.**

**Why a bound rather than an exact length:**
- **Overestimating is safe for runs:** blocks just come out a little smaller.
- **An exact length would need a type test per pair.** `cuts` already spends 31% of a run's write time
  calling `size` (record 028).
- **For `(b"/api/orders", 14)`, `bound` says 29 where 21 is exact.** A block of such pairs holds
  1,927 instead of 2,520, about 24% fewer, at no risk.

```python
class CombineBuffer:
    """A map task's partials by key, folded as pairs arrive by an associative and commutative fold, such
    as operator.add, min or max."""

    def __init__(self, prefix, partitions, fold):
        self.prefix, self.partitions, self.fold = prefix, partitions, fold
        self.entries, self.runs = {}, []  # runs: (partition, path, size), in spill order
```

**A fold takes two partials and returns their combination.**
- **COUNT and SUM both fold with `operator.add`.** COUNT's map side sends 1 for each row.
- **MIN and MAX fold with the builtins `min` and `max`.**

**Why associative and commutative?** A key's values are folded in pieces:
- some in one spill, some in another;
- some in map task 0, some in map task 3.

The reduce then folds those partials. The answer must not depend on where the pieces were cut.
- `(a + b) + c == a + (b + c)` and `min(a, b) == min(b, a)`, so these folds qualify.
- **"Keep the last value" does not.** Its answer would depend on which spill came last.

**Float addition is not exactly associative.** `(0.1 + 0.2) + 0.3` differs from `0.1 + (0.2 + 0.3)` in
the last bit. So DESIGN.md also fixes the order: the reduce folds equal keys in (map task, run) order,
and the same input then always gives the same bits.

**`runs` keeps `(partition, path, size)` in spill order,** as `SpillBuffer`'s does (explanation 037).

```python
    def extend(self, pairs):
        """Fold each (key, value) into its key's partial."""
        entries, fold = self.entries, self.fold
        for key, value in pairs:
            if key in entries:
                entries[key] = fold(entries[key], value)
                continue
            entries[key] = value
```

**`entries, fold = self.entries, self.fold` copies two attributes into local variables once.**
- Inside the loop each is then a `LOAD_FAST_BORROW`, a slot in the frame.
- The alternative is a `LOAD_ATTR` per row through the instance's dict.

**`dis` shows the fold costs three hash-table operations** (an excerpt):

```
 25 CONTAINS_OP                  in           key in entries
 26 BINARY_OP                    []           entries[key]
 26 CALL                                      fold(..., value)
 26 STORE_SUBSCR                              entries[key] = ...
```

- **The key's hash is computed only once.** A bytes object caches its hash: hashing 200 MiB took
  59.7 ms the first time and 0.001 ms the second.
- **Each operation still probes the table.**

**A `try`/`except KeyError` version would probe twice.** But a `KeyError` raised inside a fold would
then be taken for a new key, so a broken fold would silently lose values. Record 029 measures the
difference.

**`continue` skips the store of the first value.** Storing that value as it is is what makes the fold
work.
- **SUM and COUNT:** the first value is the start.
- **MIN and MAX:** the first value is the smallest and largest seen so far.

No identity element such as 0 or infinity is needed.

```python
    def spill(self):
        """Write the partials, sorted by key, as one run per hash partition, and drop them. A map task
        calls it once more at its end; with nothing held, it writes nothing."""
        entries, parts = self.entries, [[] for _ in range(self.partitions)]
        for key in entries:  # crc32, unlike hash(), is the same in every process; a key costs 8 bytes here
            parts[zlib.crc32(key) % self.partitions].append(key)
```

**Why not `hash(key)`?**
- Since Python 3.3, `hash()` of str and bytes is salted with a random seed per interpreter, so
  attackers cannot choose keys that collide (`PYTHONHASHSEED`).
- Three fresh interpreters gave `hash(b"/api/orders") % 4` as 1, 2 and 1. `crc32` gave 2 each time.

**Forked workers share their parent's seed, but that is not enough.**
- A rerun of the job could place a key differently.
- So could a recomputed attempt after a failure, in milestone 5.

Then two attempts' outputs would hold different keys.

**`zlib.crc32` is the standard CRC-32,** the same function on every machine and in every version.

**`[[] for _ in range(...)]` makes separate lists.** `[[]] * 4` would put the same list in all four
slots.

**Only keys go into the partition lists,** 8 bytes each: a pointer to the key the dict already holds.

```python
        for partition, keys in enumerate(parts):
            if keys:  # one partition's pairs exist at a time
                keys.sort()
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, [(k, entries[k]) for k in keys], bound)))
        entries.clear()
```

**The `(key, partial)` tuples are built one partition at a time.**
- **The list comprehension is an argument,** so the list is freed as soon as `write_run` returns,
  before the next partition's is built.
- **Building every pair at once with `entries.items()` was the first draft.** At the spill it cost
  75–78 bytes an entry on top of the dict; this way costs 28–36 (`work/entry-probe.txt` and
  `work/entry-probe-keys-first.txt`).
- **The difference is a tuple, 64 bytes by `sys.getsizeof`,** for three of every four entries.

**`keys.sort()` sorts bytes, so it compares keys directly.**
- The keys in a dict differ, so the order is complete.
- The runs come out sorted, as `merge_runs` needs.

**`if keys:` skips empty partitions.** A run with no pairs would cost a file and an open reader for
nothing.

**The name counts runs, not partitions.**
- A second spill writes partition 2 again.
- Named by partition, it would reuse `m0-2`, and `write_run`'s `"xb"` mode would raise
  `FileExistsError`.
- **This seeded bug survived the first version of the tests.** The fold test now spills
  `/api/orders` twice.

**`entries.clear()` empties the dict in place.**
- It frees the table and drops the last reference to every key and partial.
- `extend` holds the same dict under its local name, so the next commit can spill in the middle of
  its loop.

**Why does a map task call `spill` at its end?**
- It writes what is still held.
- With nothing held, every partition list is empty, so it writes nothing.
- `SpillBuffer` has `finish` for that. Here `spill` does it alone, which kept the file to 41 lines.

## The tests

**`test_partials_fold_by_key_into_one_sorted_run_per_hash_partition`** folds seven pairs with each of
`operator.add`, `min` and `max`:

```python
[(0, [(b"/api/users/1", 7), (b"/api/users/3", users)]),   # crc32 % 4: 0
 (1, [(b"/api/items/2", 4)]),
 (2, [(b"/api/orders", orders)]),                         # DESIGN.md's example; 3 has no key
 (2, [(b"/api/orders", 1)])]                              # spilled again
```

- **`orders` is 17, 3 or 9,** and `users` 8, 2 or 6, from the values 5, 9, 3 and 2, 6.
- **Partition 0 checks the sort:** `/api/users/3` arrived before `/api/users/1`.
- **No run for partition 3 checks `if keys:`.**
- **The second `spill()` holds nothing and must write nothing,** which checks `entries.clear()`.
- **The last run is a key spilled a second time.** The reduce will fold 17 and 1.
- **Every recorded size must equal the file's.**

**`test_runs_are_cut_by_bound_which_is_at_least_a_pairs_marshalled_length`:**
- **The first check:** for 0, ±2³¹, −(2⁶⁰ − 1), 1.5, −∞ and `True`, `bound` is at least the
  marshalled length less `PREFIX`.
- **It is exact at 2⁶⁰ − 1,** the largest partial it promises to cover.
- **Then 20,000 pairs of 28 bytes:** 7-byte keys with values just above 2⁴⁰, a 3-digit `'l'` record.
  They go through one spill, and every block of the run must be at most 64 KiB.
- **With `len` instead of `bound`,** `cuts` would count 7 bytes a pair and pack 9,361 pairs, 262 KB,
  into the first block.

**Eleven seeded bugs were tried, and all are caught:**
- folding ignored, or the first value kept;
- `hash()` for `crc32`;
- unsorted runs, empty runs, entries kept after a spill;
- runs cut by `len`;
- `bound` 8 bytes short or 1 byte long;
- sizes not recorded;
- runs named by partition (caught after the fold test gained its second spill).

## How to verify it yourself

```sh
python3 -m unittest tests.test_combine -v
for i in 1 2 3; do python3 -c "import zlib; print(hash(b'/api/orders') % 4, zlib.crc32(b'/api/orders') % 4)"; done
python3 -c "
import operator, tempfile
from dagrun.combine import CombineBuffer
from dagrun.shuffle import read_run
with tempfile.TemporaryDirectory() as d:
    b = CombineBuffer(d + '/m0', 4, operator.add)
    b.extend([(b'/api/orders', 5), (b'/api/users/3', 2), (b'/api/orders', 9)])
    b.spill()
    print([(p, list(read_run(path))) for p, path, _ in b.runs])"
```

The last command should print `[(0, [(b'/api/users/3', 2)]), (2, [(b'/api/orders', 14)])]`.

## How it fits the project

- **Run files** are explanation 035's.
- **`write_run` takes a `size` for pairs** since explanation 043.
- **`CombineBuffer` mirrors `SpillBuffer`** (explanation 037), with two differences:
  - it folds instead of keeping every record;
  - it partitions by hash instead of by sampled ranges.

  A sort needs ranges, so that its partitions concatenate in order. An aggregate needs only that equal
  keys meet, and a hash needs no sampling pass.
- **The reduce side will merge these runs as `merge_runs` does** (explanation 038), then fold equal
  keys.

**Next:** charge each entry its measured memory and spill before 80% of the budget. Then come the
reduce's fold and the aggregate job.

## Questions to reason through

1. Suppose the fold were `lambda a, b: b`, "keep the latest". A key arrives with 4 in map task 0 and
   with 7 in map task 1, and task 0 spills twice. Which answers could the reduce give, and why do
   associativity and commutativity rule this fold out?
2. Partition lists hold keys rather than `(key, partial)` pairs. Where does each pair's tuple finally
   get built? For how long do the tuples of partition 0 and partition 2 coexist?
3. `bound` overestimates by 8 bytes for a small int. For 300 keys of 14–16 bytes, how many blocks
   does that cost a run? When would it start to matter?
