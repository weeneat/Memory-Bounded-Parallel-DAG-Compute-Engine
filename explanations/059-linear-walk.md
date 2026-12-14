# Explanation 059: walking a narrow chain in linear time

**Commit explained:** `1b83275` "Walk a narrow chain in linear time" (commit 160).
- **`dagrun/dag.py`** changes three lines of `stages`.
- **`tests/test_dag.py`** gains a test of a 5,000-node chain.

## Why it exists

**Record 040 found `stages`'s narrow walk quadratic.**
- Each step put the parent at the front of the list, with `nodes.insert(0, parent)`.
- A chain of n narrow nodes moved about n²/2 pointers.
- At 20,001 nodes, the walk took 33.9 ms; four times fewer nodes took 16 times less.

**Real plans are short, so this was a defect, not a bottleneck.** Its fix is three lines.

## A concrete input, traced

**The chain `read_csv → map → filter → map`, cut from its tail `map#4`** (`work/walk-trace-1b83275.txt`).

**Before, each parent was inserted at the front:**

```
[filter#3, map#4]                        pointers moved so far: 1
[map#2, filter#3, map#4]                 pointers moved so far: 3
[read_csv#1, map#2, filter#3, map#4]     pointers moved so far: 6
```

**After, each parent is appended at the end, and the list is reversed once:**

```
[map#4, filter#3]
[map#4, filter#3, map#2]
[map#4, filter#3, map#2, read_csv#1]
reversed: [read_csv#1, map#2, filter#3, map#4]  (len // 2 = 2 swaps)
```

**Both give the same stage.** The old way moved 1 + 2 + 3 pointers. For n nodes that is
n(n − 1)/2, so 200 million for 20,000. The new way moves none while walking, and makes n/2 swaps at the
end.

## The code, line by line

```python
            nodes = [tail]
            while nodes[-1].op not in WIDE and nodes[-1].parents:  # a narrow node has one parent
                nodes.append(nodes[-1].parents[0])
            nodes.reverse()  # walked back from the tail, so turned into running order once, not per node
            head = nodes[0]
```

**`nodes[-1]` is the last item,** the node the walk has reached. Before, the walk read `nodes[0]`, since
it grew at the front.

**Why `append` is cheap and `insert(0, …)` is not.**
- **A CPython list is a header and a separate array of pointers to its items.**
- **`insert(0, x)` must open slot 0.** It moves every pointer one slot along with `memmove`, so each
  insert costs time in proportion to the list's length.
- **`append(x)` writes into the next free slot.**
  - When the array is full, CPython allocates a larger one with room to spare and copies the pointers
    across.
  - The trace shows a list's room grow from 4 to 8, 16, 24 and 32 pointers, about an eighth more each
    time, plus a constant.
  - Since the copies grow with the size, their total is a constant times the final size. Each append
    costs O(1) amortized.

**`list.reverse()` reverses in place.** It swaps the first and last pointers, then the second and
second-last, and so on: n/2 swaps, and no new list. `nodes[::-1]` would make a reversed copy instead.

**`head = nodes[0]` is unchanged.** After the reverse, the head is first again.

## The test

**`test_a_long_chain_of_narrow_nodes_is_one_stage_in_running_order`** builds `read_csv` and 5,000 `map`s,
keeping each `Dataset` in a list. It checks that `stages` gives exactly one stage, whose nodes are the
5,000 maps' nodes in the order they were built.

**`(stage,) = stages(...)` unpacks a one-item sequence.** It raises `ValueError` if there are zero or
several stages, so the unpacking is itself a check.

**The test checks order, not speed.**
- The old quadratic walk passes it too, slowly.
- A timing test would fail on a busy machine, so the speed is checked by a perf record instead.

**Two seeded bugs, both caught:**
- not reversing, which leaves the tail first;
- reversing twice.

## Cost

**Record 042 ran record 040's probe on the old and new code in turn, twice each.**
- **On a 20,001-node chain, `stages` fell from 70.5–71.0 ms to 37.9 ms.** That is about `order` alone;
  the walk now takes about 66 ns a node.
- **The reference job is unchanged, at 16.1–16.4 µs,** since its narrow chains are at most three nodes.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
CODE=work/code-1b83275 python3 work/walk_trace_1b83275.py      # the trace above
python3 -m timeit -s "a = []" "a.insert(0, 1)"                 # slows down as a grows
python3 -m timeit -s "a = []" "a.append(1)"                    # stays flat
```

## How it fits the project

**`stages` is now linear in the plan's size, apart from `graphlib`'s constant.**

**Next is fusing each stage's narrow nodes into one function per record,** then running the stages.

## Questions to reason through

1. `collections.deque` has an `appendleft` that costs O(1). Would `deque` have been a better fix than
   append and reverse here? What would `Stage.nodes` then be, and what would its users need?
2. Explain from the trace's capacities why 32 appends make only five allocations. How many would a
   million appends make, roughly, if each growth adds about an eighth?
3. The old walk's tests all passed, because it was correct. What kind of check would have caught its
   quadratic cost before record 040 did?
