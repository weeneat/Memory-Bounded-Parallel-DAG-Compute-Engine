# Explanation 063: spilling a stage's pairs by hash partition

**Commit explained:** `4650f00` "Spill a stage's pairs by hash partition" (commit 172).
- **`dagrun/shuffle.py`** gains `HELD`, `KEY` and `ShuffleBuffer`.
- **`tests/test_shuffle.py`** gains `ShuffleBufferTest` and a `block_sizes` helper.

## Why it exists

**A stage that ends in a hash shuffle must hand its output to the next stage's tasks, cut by key.**
The reference job's first stage, for example, gives `(path, 1)` pairs for the `group_by_key` after it.

**DESIGN's step 3:**
- the worker holds its map output;
- when the buffer reaches 80% of its budget, it sorts by key and writes one compressed run per reduce
  partition.

**Each reduce task then merges its partition's runs from every map task** (the next commit).

**The aggregate job's `PairBuffer` does this for `bytes` keys** (explanation 049). A plan's keys can be
any type `place` accepts (explanation 062). So this buffer charges and places pairs differently. It
leaves `PairBuffer`, whose speed milestone 3's records measured, as it was.

## A concrete input, traced

**Six pairs, four partitions, and a budget whose limit holds the first four**
(`work/shufflebuffer-trace-4650f00.txt`):

```
budget 883, limit 706; HELD 96
('/api/orders', 1)       getsizeof key 52 + value 28 + 96 = 176; held 0 + 176 = 176
('/api/users/3', 1)      getsizeof key 53 + value 28 + 96 = 177; held 176 + 177 = 353
('/api/orders', 2)       getsizeof key 52 + value 28 + 96 = 176; held 353 + 176 = 529
('/api/items/0', 1)      getsizeof key 53 + value 28 + 96 = 177; held 529 + 177 = 706
('/api/users/3', 2)      getsizeof key 53 + value 28 + 96 = 177; held 706 + 177 = 883 > limit
   spill: 4 pairs held, charged 706 of a limit of 706
      partition 0: [('/api/users/3', 1)]; guess 22
      partition 1: [('/api/items/0', 1)]; guess 22
      partition 2: [('/api/orders', 1), ('/api/orders', 2)]; guess 21
('/api/orders', 3)       getsizeof key 52 + value 28 + 96 = 176; held 177 + 176 = 353
   spill: 2 pairs held, charged 353 of a limit of 706
      partition 0: [('/api/users/3', 2)]; guess 22
      partition 2: [('/api/orders', 3)]; guess 21
run s1t0-0: partition 0, 43 bytes, [('/api/users/3', 1)]
run s1t0-1: partition 1, 43 bytes, [('/api/items/0', 1)]
run s1t0-2: partition 2, 44 bytes, [('/api/orders', 1), ('/api/orders', 2)]
run s1t0-3: partition 0, 43 bytes, [('/api/users/3', 2)]
run s1t0-4: partition 2, 43 bytes, [('/api/orders', 3)]
```

**Step by step:**
1. **The first four pairs fit exactly:** 706 of a limit of 706.
2. **The fifth would make 883, so the buffer spills the four first.** It cuts them by `place` into
   partitions 0, 1 and 2, sorts each, and writes three runs.
3. **The fifth and sixth are then held,** and the last `spill()` writes them as two more runs.

**Partition 2's first run holds `/api/orders` with 1, then 2,** the order they came in. Partition 0's
`/api/users/3` appears in two runs, one per spill. The reduce task merges them, in run order.

## The code, line by line

```python
import collections
import operator
from sys import getsizeof

from dagrun.shm import PREFIX, VERSION, cuts
```

- **`getsizeof` is imported by name.** `extend` calls it twice a pair, and a module global saves the
  attribute lookup that `sys.getsizeof` would cost each time.
- **`PREFIX` is the 5 bytes marshal writes before each record:** a type byte and a 4-byte count or
  length (explanation 029).

```python
# What a held pair costs beyond its key's and its value's own sizes: the pair, 64 bytes as allocated,
# 8-byte slots in the held list, a partition's list and a sort's keys, and the allocator's rounding
HELD = 96
KEY = operator.itemgetter(0)
```

**`HELD` adds up the memory a pair takes besides its key and value:**
- **The pair itself.** `getsizeof(("a", 1))` is 64 in CPython 3.14.
  - The header is 32 bytes: a reference count, a type pointer, a size, and the tuple's cached hash.
    The hash field is new in 3.14.0 alpha 7, gh-131525.
  - Two item pointers add 16, making 48.
  - `getsizeof` adds the 16-byte header the garbage collector keeps in front of every tuple.
- **A pointer in the held list,** 8 bytes.
- **While spilling, a pointer in its partition's list, and one in the array of keys that `list.sort`
  builds when given `key=`:** 16 more.
- **8 for the allocator's rounding.**

That makes 64 + 8 + 16 + 8 = 96.

**`KEY` is `operator.itemgetter(0)`:** a C callable that returns `pair[0]`. As a sort key it costs no
Python frame per item, unlike `lambda pair: pair[0]`.

```python
class ShuffleBuffer:
    """A stage task's (key, value) pairs, held until they would pass 80% of budget bytes, then spilled as
    one run per hash partition, sorted by key, stably, so that equal keys keep the order they came in.
    With one partition no key is hashed."""

    def __init__(self, prefix, budget, partitions):
        self.prefix, self.limit, self.partitions = prefix, budget * 4 // 5, partitions
        self.pairs, self.held, self.runs = [], 0, []  # runs: (partition, path, size), in spill order
```

**`limit` is 80% of the budget, as in every buffer here.** The other 20% covers what the charge
misses: the spill's own blocks being marshalled and compressed, and the reader's work.

**`runs` collects one `(partition, path, size)` per run written.** The task returns it to the
coordinator, which gives each reduce task its partition's paths.

```python
    def extend(self, pairs):
        """Hold each pair, first spilling if it would take the charge past the limit. A key or value is
        charged its own size, not that of the objects it holds."""
        for pair in pairs:
            cost = getsizeof(pair[0]) + getsizeof(pair[1]) + HELD
            if self.held + cost > self.limit and self.pairs:
                self.spill()
            self.pairs.append(pair)
            self.held += cost
```

**`getsizeof` gives an object's own size in bytes.**
- For a `str`, that includes its characters: 41 bytes of header, then one byte each for ASCII. So
  `'/api/orders'` is 52.
- For a small `int`, it is 28.
- For a container it is shallow: a tuple's size counts its pointers, not what they point to. The
  docstring says so.
  - A value that is itself a tuple of strings is charged less than it holds.
  - The reference job's values are `int`s, so its charge is close.

**`and self.pairs` stops an empty buffer from spilling.** A single pair larger than the limit is held
anyway, and spills alone with the next.

**`extend` takes any iterable,** so a stage's lazy output streams through it one pair at a time.

```python
    def spill(self):
        """Write the pairs held as sorted runs, one per partition that has any, and drop them."""
        parts = collections.defaultdict(list)
        for pair in self.pairs:
            parts[place(pair[0], self.partitions) if self.partitions > 1 else 0].append(pair)
        self.pairs, self.held = [], 0
```

**`collections.defaultdict(list)` makes an empty list the first time a partition is used,** so a
partition with no pairs gets no list and no run.

**With one partition every pair goes to partition 0,** and `place` is not called. A range shuffle (a
later commit) cuts by key range when the data is read, so it writes one partition.

**`self.pairs, self.held = [], 0` drops the held list.** The partition lists still point at the pairs,
so nothing is freed yet. Only the held list's slots go.

```python
        for partition, pairs in sorted(parts.items()):
            pairs.sort(key=KEY)
            guess = len(marshal.dumps(pairs[0], VERSION)) - PREFIX  # blocks cut as if all were this size
            path = f"{self.prefix}-{len(self.runs)}"
            self.runs.append((partition, path, write_run(path, pairs, lambda pair: guess)))
```

**`sorted(parts.items())` writes partitions in number order,** so `runs` is the same however the pairs
arrived.

**`list.sort` is stable: items that compare equal keep their order.**
- `key=KEY` compares keys only.
- So a key's values stay in the order the stage produced them: file order, for a stage that reads a
  file.
- `run_local`'s `group_by_key` keeps that order too (explanation 054), and the reduce side keeps it
  across runs. So a fold that is not commutative, like `operator.sub`, gives the same result here.

**`write_run` (explanation 035) cuts the pairs into blocks of about 64 KiB.**
- It needs each pair's marshalled length, less `PREFIX`, and asks for it through `size`.
- Marshalling every pair to measure it would cost as much as writing it.
- So the buffer marshals the first pair and assumes all are that size. In the trace, a
  `('/api/orders', n)` pair is 26 bytes:
  - 5 for the tuple;
  - 16 for the `str`: a type byte, 4 bytes of length and 11 characters;
  - 5 for the `int`.

  Less `PREFIX`, the guess is 21.

**`lambda pair: guess` returns the guess for any pair.** `write_run` calls it right away, so the
lambda sees this partition's `guess`, not a later one.

**`marshal.dumps` also fails early for a record marshal cannot write, such as a namedtuple `Row`:**
`ValueError: unmarshallable object`. Records that cross a shuffle must be `str`, `bytes`, `int`,
`float`, or tuples, lists and dicts of them.

## The tests

**`test_pairs_spill_by_hash_partition_sorted_by_key_in_the_order_they_came`:**
- **The input:** 10,000 pairs with 300 keys of one length. Each key's values fall, `-i`, as they come.
- **One charge for every pair:** the test collects the costs into a set and checks that one value
  remains.
- **A budget that holds exactly 1,000 pairs.**
- **Exact spills:** there must be ten spills of four runs, 40 in all.
- **Each run's pairs are those of its thousand,** in its partition, sorted by key only. A sort by the
  whole pair would put `-999` before `-1` and fail.

**`test_the_charge_bounds_the_memory_the_buffer_holds_and_spills` runs 100,000 pairs, made as they
arrive, under `tracemalloc` with an 8 MiB budget.**
- **The peak must stay under 8 MiB.** It was 6.18 MiB.
- **`tracemalloc` counts the bytes each allocation asked for:** 161 a pair here, held. The charge is
  57 + 28 + 96 = 181.
- **Every block but the last must be within one pair (31 bytes) of 64 KiB, and none over.**
  - A guess ten times too small made each run one 290 KB block.
  - A guess twice too big made half-full blocks.
- **A first version checked only the blocks before the last,** and let the too-small guess through,
  since each run was then one block.

**Eight seeded bugs, all caught:**
- sorting by the whole pair;
- never spilling early;
- not charging the value;
- not resetting the charge;
- partitions in the order first seen;
- the two wrong guesses;
- keeping the pairs after a spill.

## Cost

**Record 046, the reference job's 99,375 map output pairs into 4 partitions:** 73.07 ms.
- **Against the practical:** 1.76× an inline partition, sort and `write_run` that writes the same runs.
- **Against the ideal:** 7.1× an estimated 10.3 ms.
- **Most of the gap is the per-pair charge,** 24.81 ms. The next commit charges in batches.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.ShuffleBufferTest -v
CODE=work/code-4650f00 python3 work/shufflebuffer_trace_4650f00.py      # the trace above
python3 -c "import sys; print(sys.getsizeof(('a', 1)), sys.getsizeof('/api/orders'))"   # 64 52
```

## How it fits the project

**A stage's map task can now write its output for a hash shuffle.** Next:
1. **Charging in batches.**
2. **Reading:** a reduce task merges its partition's runs from every map task, groups each key's
   values, or joins two sides.
3. **Then the tasks and the driver that runs the stages.**

## Questions to reason through

1. A pair whose value is a tuple of five 50-character strings is charged 64 + 80 + 96 = 240 bytes. About
   how much does it really hold? What happens to a task's peak memory if all its pairs look like that?
2. Why is the sort stable by key, rather than by key and then value? Which reduce would give a different
   answer if values were sorted?
3. The guess comes from each run's first pair. Give a run whose blocks would come out far larger than
   64 KiB, and say what that costs the reduce task that merges it.
