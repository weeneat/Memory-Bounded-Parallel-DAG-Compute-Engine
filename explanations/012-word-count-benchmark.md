# Explanation 012: seeded Zipf text and the word-count benchmark

**Commit explained:** `27a97df` "Benchmark the word count on seeded Zipf text" (commit 34). It added
`make_text` to `bench/harness.py`, a test for it, and `bench/wordcount.py`. Its results are in perf
record 008.

## Why a new input

The access log from [002](002-benchmark-harness.md) separates fields with commas and has no spaces, so
each line would be a single "word". A word count needs text whose words repeat the way real words do.
In natural language, the word of rank *r* occurs with frequency roughly proportional to 1/*r*:
**Zipf's law**. The most common word occurs twice as often as the second, three times as often as the
third, and so on. That skew matters for the engine: a few keys are very hot, most are rare, and later
milestones must partition such keys across workers.

## A concrete input, traced: `make_text(path, 1 MiB)`

```python
def make_text(path, size, seed=7):
    if os.path.exists(path) and os.path.getsize(path) >= size:
        return
    rng = random.Random(seed)
    letters = "abcdefghijklmnopqrstuvwxyz"
    vocab = ["".join(rng.choices(letters, k=rng.randint(2, 9))) for _ in range(50_000)]
    weights = list(itertools.accumulate(1 / r for r in range(1, len(vocab) + 1)))  # Zipf: 1 / rank
    with open(path, "wb") as f:
        while f.tell() < size:
            words = rng.choices(vocab, cum_weights=weights, k=12_000)
            lines = (" ".join(words[i:i + 12]) for i in range(0, len(words), 12))
            f.write(("\n".join(lines) + "\n").encode())
```

1. **The vocabulary:** 50,000 random lowercase words. `rng.randint(2, 9)` includes both ends, so the
   lengths run from 2 to 9 letters, 5.5 on average. Vocabulary position 0 has rank 1, the most common.
   Random words can repeat, mostly the short ones: there are only 26² = 676 two-letter words. Repeats
   simply merge their counts.
2. **The weights:** `itertools.accumulate` turns 1/1, 1/2, 1/3, … into running sums: 1, 1.5, 1.833, ….
   The last sum is the harmonic number H(50,000) ≈ ln 50,000 + 0.5772 ≈ 11.40. With `cum_weights`,
   `choices` draws a random number below 11.40 and finds its word by binary search. Passing plain
   `weights` would make `choices` recompute all 50,000 sums on every call.
3. **One batch:** `rng.choices(..., k=12_000)` draws 12,000 words. The generator expression slices
   them into 1,000 lines of 12 and joins each line with spaces. `"\n".join(lines) + "\n"` ends every
   line, and `.encode()` turns the string into bytes. One batch is about 78 KB.
4. **The loop:** `f.tell()` is the file's current size, counting buffered bytes. The loop writes
   batches until it reaches `size`. For 1 MiB that took 14 batches, 1,088,995 bytes and 168,000 words,
   in 0.084 s.
5. **The result is Zipf-shaped.** The three most common words occurred 14,662, 7,446 and 4,984 times,
   close to 1 : ½ : ⅓. The top word's share, 14,662 ÷ 168,000 = 8.7%, matches 1 ÷ H(50,000) = 8.8%.
   23,278 distinct words appeared in 1 MiB, an average of 6.48 bytes per word.

The new test generates 100,000 bytes twice with seed 7. It checks that the two files are identical,
end with a newline, hold only lowercase letters, spaces and newlines, and have 12 words on every line.

## `bench/wordcount.py`, line by line

```python
def free_running(path, n):  # n forks that each count one range and exit: no messages, no merge
    ranges = split_ranges(path, n)
    for start, end in ranges:
        if os.fork() == 0:
            try:
                count_range((path, start, end))
            finally:
                os._exit(0)
    for _ in ranges:
        os.wait()
```

- **The practical for n workers.** Each child counts its range exactly as a worker would, then exits
  without sending its `Counter` anywhere. `word_count` minus `free_running` is therefore the cost of
  everything else: forking the pool, sending tasks, pickling and unpickling the `Counter`s, and
  merging them.
- **`try`/`finally: os._exit(0)`** is the same guard as in `start_worker` ([007](007-forked-workers.md)).
  Even if counting raised, the child could never return into the benchmark loop.
- **`os.wait()`** reaps any one child. Calling it once per range reaps them all.

```python
make_text(PATH, 256 * MiB)
size = os.path.getsize(PATH)
words = sum(count_range((PATH, 0, size)).values())  # also warms the page cache
print(f"{machine_state()}\ninput {PATH}: {size} bytes, {words} words")
runs = [("in-process", lambda: count_range((PATH, 0, size)))] + [
    (f"{fn.__name__}({n})", lambda fn=fn, n=n: fn(PATH, n))
    for n in (1, 2, 4) for fn in (free_running, word_count)]
for label, fn in runs:
    bench(label, fn, 7, size)  # the perf record divides each median by the word count
```

- **The 256 MiB text** is generated once into `work/`, about 22 s at the rate measured above. Later runs
  reuse it.
- **Counting once before timing** gives the total word count, used for ns per word. It also loads the
  file into the page cache, so no timed call reads the disk.
- **The order of `runs`:** in-process first, then `free_running(1)`, `word_count(1)`,
  `free_running(2)`, … Each pair runs close together in time, so a drift in the machine's state
  affects both alike.
- **`fn.__name__`** is the function's name, so labels read `free_running(2)` and `word_count(2)`.
- **`taskset -c 1-5`** (in the docstring) limits every process to CPUs 1–5, five different physical
  cores here. `word_count` forks its own pool, so its workers cannot be pinned one by one as in
  [010](010-pool-benchmarks.md). The coordinator sleeps in `epoll_wait` while the workers count, so
  the busy processes still get a core each.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_harness -v
taskset -c 1-5 python3 -m bench.wordcount
```

## How it fits the project

Zipf text is the reference input from here on. The external sort and the shuffle will meet the same
skew: one word holds almost 9% of all records, so whichever partition owns it is the biggest.

## A question to reason through

Why does `runs` build its functions as `lambda fn=fn, n=n: fn(PATH, n)` rather than
`lambda: fn(PATH, n)`? What would the benchmark time without the default arguments?

**Answer, to check after trying:** a lambda looks up the names it uses when it is *called*, not when it
is created: Python closures bind late. All six lambdas would share the comprehension's variables `fn`
and `n`. By the time `bench` calls them, the comprehension has finished, and those variables hold their
last values, `word_count` and 4. Every run labelled `free_running(1)` … `word_count(4)` would then time
`word_count(PATH, 4)`. Default argument values are evaluated once, when each lambda is created, so each
lambda keeps its own pair.
