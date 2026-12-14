# Explanation 065: sampling a range shuffle's keys as runs spill

**Commit explained:** `e2814eb` "Sample a range shuffle's keys as runs spill" (commit 178).
- **`dagrun/shuffle.py`** gives `ShuffleBuffer` an optional `stride` and a `sample`.
- **`tests/test_shuffle.py`** gains a test of the sample, and checks that a buffer without a stride keeps
  none.

## Why it exists

**A `sort_by` cuts its input by ranges of its sort key.**
- Each task sorts one range.
- Concatenating the tasks' outputs in range order gives the whole sorted output.

**The ranges must hold about equal numbers of records,** or one task does most of the work.

**Nobody knows the keys' spread before the parent stage has run.** DESIGN's step 5 therefore has each
task report a seeded sample of its output's sort keys. The coordinator picks range bounds from the
samples, and gives each sort task one range.

**The external sort (explanation 039) sampled its input file before running.** Here the sort's input is
another stage's output, which does not exist until that stage runs. So the stage samples its own output
as it spills.

## A concrete input, traced

**The test's two spills, with a stride of 3** (`work/sample-trace-e2814eb.txt`). A `*` marks each
sampled position:

```
run 0, sorted: 0:(1, 'e')*  1:(3, 'b')  2:(3, 'd')  3:(3, 'g')*  4:(5, 'a')  5:(7, 'f')  6:(9, 'c')*
   sample gains [1, 3, 9]
run 1, sorted: 0:(2, 'i')*  1:(8, 'h')
   sample gains [2]
sample [1, 3, 9, 2]; sorted [1, 2, 3, 9]
2 ranges: bounds [3]: [(1, 'e'), (2, 'i')]; [(3, 'b'), (3, 'd'), (3, 'g'), (5, 'a'), (7, 'f'), (8, 'h'), (9, 'c')]
3 ranges: bounds [2, 3]: [(1, 'e')]; [(2, 'i')]; [(3, 'b'), (3, 'd'), (3, 'g'), (5, 'a'), (7, 'f'), (8, 'h'), (9, 'c')]
```

**Each run is sorted first, then every third pair from position 0 gives its key.** Run 0 gives 1, 3
and 9; run 1 gives 2.

**The last two lines preview the driver, a later commit.**
- It sorts the sample and takes bounds at its equal fractions.
- For two ranges that is `sorted_sample[4 × 1 // 2]`, the key 3.
- Range 0 then gets every pair with a key below 3; range 1 gets the rest.

**Nine pairs are far too few for an even split.** Record 048 split 348,218 pairs within 0.5% of even.

**All three pairs with key 3 land in one range.**
- A bound is a key, and a range holds every pair whose key is at least its lower bound and below its
  upper one.
- So equal keys never split.
- That keeps a sort's ties in one task, where the stable merge keeps them in their arrival order.

## The code, line by line

```python
    """... With a stride, every stride-th key of each run, from the first,
    joins a sample, from which a range shuffle picks its bounds."""

    def __init__(self, prefix, budget, partitions, stride=None):
        self.prefix, self.limit, self.partitions, self.stride = prefix, budget * 4 // 5, partitions, stride
        self.pairs, self.held, self.runs, self.sample = [], 0, [], []  # runs: (partition, path, size)
```

**`stride=None` keeps a hash shuffle's buffer as it was, with an empty sample.** The first test checks
that.

```python
        for partition, pairs in sorted(parts.items()):
            pairs.sort(key=KEY)
            if self.stride:
                self.sample += map(KEY, pairs[::self.stride])
```

**`pairs[::self.stride]` is a slice with a step.** It makes a new list of every `stride`-th pair,
starting at index 0: 1,024 pairs and a stride of 256 give the pairs at 0, 256, 512 and 768.

**`map(KEY, ...)` takes their keys.** `list += iterable` extends the sample from any iterable, here
the `map`.

**The sample comes after the sort, so a sampled key's position in its run says how many pairs lie
below it.**
- Each key stands for the `stride` pairs from it up to the next.
- Sampling before the sort, one seeded bug, would take keys in arrival order. For a stage's arbitrary
  output that is still a fair sample, but not a spread of quantiles.

**The sample's cost is a slice and a `map` per run,** nothing per pair. Record 048 could not measure
it apart from the noise: 0.37–0.66 ms on 193–230 ms.

## Why not reservoir sampling

**Reservoir sampling keeps a uniform random sample of k items from a stream of unknown length.** It
draws a random number for every item, and replaces a kept item with a falling probability.
- It needs a seeded `random.Random` per task, for runs that repeat exactly.
- It costs a draw per pair: the `randrange(i)` that the usual algorithm makes takes 129 ns here, by
  `timeit`.

**Slicing a sorted run costs nothing per pair, and repeats by itself:**
- the same pairs give the same runs;
- the same runs give the same sample.

## The limit: each run's first key

**Every run contributes its smallest key, at position 0.**
- With many small runs, those minimums stand for fewer than `stride` pairs each, so the sample leans to
  small keys.
- Record 048 found 38 runs of 348,218 pairs split 3.5% unevenly, against 0.5% with 2 runs.

**A sort with a hundred runs per task would lean further.** Starting each run's slice at a random
offset, or at `stride // 2`, would fix it; it has not been needed yet.

## The test

```python
buffer = ShuffleBuffer(self.prefix, 1 << 20, 1, stride=3)
buffer.extend([(5, "a"), (3, "b"), (9, "c"), (3, "d"), (1, "e"), (7, "f"), (3, "g")])
buffer.spill()
buffer.extend([(8, "h"), (2, "i")])
buffer.spill()
```

**It checks two things:**
- **The runs.** One partition, sorted by key, with ties in their arrival order: `b`, `d`, `g` for key 3.
- **The sample:** `[1, 3, 9, 2]`.

**Five seeded bugs, all caught:**
- sampling before the sort;
- sampling every key;
- starting at index `stride − 1`;
- sampling whole pairs instead of keys;
- sampling with no stride given.

**The first test now also checks that a buffer without a stride keeps an empty sample.** That catches
the last bug.

## How to verify it yourself

```sh
python3 -m unittest tests.test_shuffle.ShuffleBufferTest -v
CODE=work/code-e2814eb python3 work/sample_trace_e2814eb.py     # the trace above
python3 -c "print(list(range(10))[::3])"                        # [0, 3, 6, 9]
```

## How it fits the project

**A range shuffle's map side now writes sorted runs and reports a sample.**

**Next, the reduce side reads runs:**
- groups for `group_by_key`;
- merged pairs for `join`;
- one key range for `sort_by`.

**Then the driver turns samples into bounds.**

## Questions to reason through

1. With a stride of 256, how many keys does a task that writes 10 million pairs report? What does that
   cost to send to the coordinator, if a key is a 60-byte tuple?
2. Why must a bound be a key that some pair has, or at least one comparable with all of them? What would
   go wrong with bounds from another stage's sample?
3. Equal keys never split across ranges. Give an input where that makes one range far larger than the
   rest, whatever the sample. What could a sort do about it?
