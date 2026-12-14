# Explanation 011: the parallel word count, milestone 1

**Commit explained:** `c7cb421` "Count words in parallel" (commit 32). It added `dagrun/wordcount.py`,
with `count_range` and `word_count`, and `tests/test_wordcount.py`, whose test is milestone 1's check.

## The problem

Count how often each word occurs in a file, using several processes, and get exactly what one process
would get. Every earlier piece meets here:

- [001](001-input-splits.md): `split_ranges` cuts the file at line starts.
- [003](003-block-reads.md): `read_blocks` reads a range in blocks that end at line ends.
- [009](009-worker-pool.md): `Pool.map` runs one task per range on forked workers.
- [004](004-ipc-frames.md): framed pickles carry tasks and results.

## A concrete input, traced

The file holds the 18 bytes `b"to be or\nnot to be"`, with no final newline. Call `word_count(path, 2)`.

```python
def word_count(path, workers):
    pool = Pool(count_range, workers)
    try:
        total = collections.Counter()
        for counts in pool.map([(path, start, end) for start, end in split_ranges(path, workers)]):
            total.update(counts)
        return total
    finally:
        pool.close()
```

1. **`Pool(count_range, 2)`** forks two workers, each holding `count_range` as its handler.
2. **`split_ranges(path, 2)`** puts the even cut at byte 9. The byte before it, byte 8, is `\n`, so a line
   starts exactly there: the ranges are `[(0, 9), (9, 18)]`.
3. **`pool.map`** sends `(0, (path, 0, 9))` to one worker and `(1, (path, 9, 18))` to the other. Each
   task frame is 42 bytes here, and 61 for the benchmark's longer path, whatever the file's size:
   workers read the file themselves.
4. **In each worker**, `count_range` runs:

   ```python
   def count_range(task):
       path, start, end = task
       counts = collections.Counter()
       for block in read_blocks(path, start, end):  # each block ends a line, so no word is cut in two
           counts.update(block.split())
       return counts
   ```

   - **Range 0:** one block, `b"to be or\n"`. `split()` gives `[b"to", b"be", b"or"]`, so the count is
     `Counter({b"to": 1, b"be": 1, b"or": 1})`.
   - **Range 1:** one block, `b"not to be"`, gives `Counter({b"not": 1, b"to": 1, b"be": 1})`.

   Each worker pickles its `Counter` and sends it back. A `Counter` pickles as the class plus a plain
   dict, so this one is 67 bytes.
5. **`total.update(counts)`** runs for each reply, in task order. The result is
   `Counter({b"to": 2, b"be": 2, b"or": 1, b"not": 1})`, exactly `Counter(data.split())`.
6. **`finally: pool.close()`** closes both sockets and reaps both workers, whether or not `map` raised.

## The Python behind each line

- **`bytes.split()` with no argument** splits on runs of ASCII whitespace: space, `\t`, `\n`, `\r`,
  `\x0b` and `\x0c`. Leading, trailing and repeated whitespace never produce empty words.
  `split(b" ")` would split only on single spaces: `b"or\nnot"` would come out as one word, and two
  spaces in a row would give `b""`. One of the seeded bugs does exactly that.
- **`Counter.update` with a list** calls `_count_elements`, a C function that adds 1 per element to
  the dict. The Python loop runs once per block, about 20,000 words of a 128 KiB block, and never once
  per word.
- **`Counter.update` with another `Counter`** adds counts. The standard library's source shows two
  paths. If `total` is empty, it calls `dict.update`, which runs in C. Otherwise it loops in Python:
  `for elem, count in iterable.items(): self[elem] = count + self_get(elem, 0)`. So the first merge
  is fast, and each later one costs a Python iteration per distinct word.
- **Words stay `bytes`.** Decoding to `str` would copy every block once more. It would also change what
  a word is, because `str.split()` also splits on Unicode whitespace such as a non-breaking space.
- **`try`/`finally`** guarantees `pool.close()`. If a task fails, `map` raises `TaskFailed` or
  `EOFError`, and the workers are still reaped before the exception reaches the caller.

## Why no word is ever counted in pieces

A word could be cut in two places, and the code rules out both:

1. **Between two ranges.** Every range starts at a line start: `split_ranges` moves each even cut
   forward past the next `\n`. A line boundary is whitespace, so it is also a word boundary.
2. **Between two blocks of one range.** Every block except a range's last ends just after a `\n`
   ([003](003-block-reads.md)). A range's last block ends where the next range begins, a line start,
   or at the end of the file.

The test proves case 1 matters:

```python
HALF = b"gamma delta\n" * 30_000
DATA = HALF + b"longword" * 2_000 + b"\n" + HALF[:-1]
...
middle = len(DATA) // 2
self.assertTrue(DATA[middle - 1:middle + 1].isalpha())  # the cut for two workers is mid-word
```

- **The file** is 736,000 bytes. Its middle, byte 368,000, lies inside the 16,000-byte word
  `b"longwordlongword..."`, so the even cut for two workers really does split a word.
- **`HALF[:-1]`** drops the last newline, so the file ends in the middle of a line.
- **The loop** checks 1–4 workers against `collections.Counter(DATA.split())`, one process over the
  whole file.
- **An empty file** gives an empty `Counter`.

## Seeded bugs

All five were caught:

1. **Even byte cuts instead of `split_ranges`.** The long word turns into two bogus words.
2. **`split(b" ")`.** Words absorb newlines.
3. **Keeping only the last worker's `Counter`.**
4. **Reading one byte past each range's end.** The first byte of the next range is counted twice.
5. **`set(block.split())`.** It counts each word once per block.

## How to verify it yourself

```sh
python3 -m unittest tests.test_wordcount -v
printf 'to be or\nnot to be' > /tmp/tobe.txt
python3 -c "from dagrun.wordcount import word_count; print(word_count('/tmp/tobe.txt', 2))"
```

The last command prints `Counter({b'to': 2, b'be': 2, b'or': 1, b'not': 1})`.

## How it fits the project

This completes **milestone 1**, the vertical slice: forked workers, framed messages, epoll, newline
splits, a parallel count and a merge. Milestone 2 replaces the pickled results with blocks in
`/dev/shm` and caps each worker's memory. Milestone 4 generalizes "split, map, merge" into stages of a
DAG. The next commits benchmark this word count against one process and against C.

## A question to reason through

Four workers each return a `Counter` with 50,000 distinct words. In what order does `total.update`
merge them, and which of the four merges are fast?

**Answer, to check after trying:** they merge in task order, because `map` returns results in task
order. The first `update` finds `total` empty and uses C's `dict.update`. The other three each loop
in Python over 50,000 items, 150,000 iterations in all. Measured on this host with 50,000-word
`Counter`s, the four merges took 18.9 ms. The first took only 0.31 ms, and each Python iteration
about 124 ns. It is small next to counting, but it grows with the vocabulary and the number of
workers.
