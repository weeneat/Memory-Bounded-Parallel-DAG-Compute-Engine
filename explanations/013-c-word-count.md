# Explanation 013: a word count in C, the ideal for the Python one

**Commit explained:** `0480349` "Record the perf of the word count" (commit 36). It added
`bench/wordcount.c`, the ideal for [011](011-word-count.md)'s word count, together with perf record
008.

## Why a C program

AGENTS.md asks every perf record for an ideal derived from this host's limits. For reading lines, the
limits were page-cache and memory bandwidth ([003](003-block-reads.md)). A word count is not limited
by bandwidth. Reading 256 MiB from the page cache takes about 28 ms, but counting 41 million words takes
far longer, because each word must be found, hashed and looked up. So the useful limit is what this
host does when that work runs without Python objects. `bench/wordcount.c` does the same work as
`count_range`: it splits on the same six whitespace bytes and counts each distinct word. Its time
becomes a new row in `perf/000-host-ceilings.md`.

## A concrete input, traced

`work/wordcount` on the 18-byte file `b"to be or\nnot to be"` prints `6 words, 4 distinct`.

```c
static int space(unsigned char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }  // \t\n\v\f\r
```

`bytes.split()` treats exactly these bytes as whitespace: space, and the five bytes 9–13 (`\t`, `\n`,
`\v`, `\f`, `\r`). One range check covers those five.

```c
for (;;) {
    while (p < end && space(*p)) p++;
    if (p == end) return words;
    const char *w = p;
    uint64_t h = 14695981039346656037u;  // FNV-1a over the word's bytes
    while (p < end && !space(*p)) h = (h ^ (unsigned char)*p++) * 1099511628211u;
    uint32_t len = p - w;
    struct slot *s = &table[h & (SLOTS - 1)];
    while (s->word && (s->len != len || memcmp(s->word, w, len)))  // linear probing
        s = s + 1 < table + SLOTS ? s + 1 : table;
    if (!s->word) *s = (struct slot){w, len, 0}, ++*distinct;
    s->count++, words++;
}
```

1. **`p` points at `t`.** No whitespace to skip, so `w` marks the word's start.
2. **FNV-1a hashes the word while scanning it.** For each byte, XOR it into `h`, then multiply by the
   FNV prime 1,099,511,628,211, letting the 64-bit result wrap. After `t`, `h` is `0xaf63e94c860202a3`.
   After `o`, it is `0x08c83907b56ac0a4`. The scan stops at the space, so `len` is 2.
3. **The slot is `h & (SLOTS - 1)`.** `SLOTS` is 2¹⁷ = 131,072, a power of two, so the AND keeps
   the low 17 bits and does the work of `%` without a division: slot 49,316. It is empty (`word` is
   NULL), so it stores a pointer to `to` *in the file*, its length 2 and count 0, and counts one
   distinct word. Then `count++` makes it 1.
4. **`be`, `or` and `not`** land in slots 117,056, 23,716 and 40,778, all empty: 4 distinct words.
5. **The second `to`** hashes to slot 49,316 again. That slot holds a word of the same length, and
   `memcmp` finds the same bytes, so its count becomes 2. The second `be` works the same way.
6. **At the end**, `words` is 6 and `distinct` is 4.

If two different words hash to one slot, the probe loop walks to the next slot, wrapping at the end,
until it finds the word or an empty slot. This is **linear probing**. With at most 50,000 words in
131,072 slots, at most 38% of slots are full, so probes stay short.

## The rest of the program

- **`mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, fd, 0)`** maps the file into the
  address space. The program reads the page cache's own pages, with no `read()` call copying them into
  a buffer. `MAP_POPULATE` fills in the page-table entries at once, so no timed access takes a page
  fault.
- **Keys point into the file.** A slot stores a pointer and a length instead of a copy of the word.
  Python cannot do that cheaply: each `bytes.split()` word is a new object with its own copy of the
  bytes, a 33-byte header and a reference count.
- **`static struct slot table[SLOTS]`**: 131,072 slots of 16 bytes, 2 MiB in all, zero-initialized
  in the BSS segment. `memset` clears it before every repetition, so each run starts empty. That costs
  about 0.3 ms per run (an estimate: 2 MiB at memcpy speed).
- **`(struct slot){w, len, 0}`** is a C99 compound literal, a temporary struct assigned in one
  statement. The comma operator joins it with `++*distinct`, so both run in the `if`.
- **The output line** gives words, distinct words, milliseconds, ns per word and GB/s for each of 7
  repetitions.

## What it measured

Perf record [008](../perf/008-word-count.md), on the 256 MiB Zipf text:

- **One core:** 717.6 ms [704.8–720.5] on CPU 3, **17.3 ns a word**. It found 41,436,000 words and
  43,327 distinct ones, exactly what Python's `Counter` holds. 43,327 words fill 33% of the 131,072
  slots.
- **Against Python:** `count_range` spends 115.1 ns a word on one core, **6.6×** as long. Its time goes
  to creating a `bytes` object per word (22.9 ns), and to hashing it and updating a dict of Python
  objects (91.5 ns). C hashes while it scans, keeps no object per word and adds 1 in place.
- **Four copies at once:** each counted a quarter of the words in 297.0 ms at 2.9 GHz. That is 2.4×
  faster than one core: the clock fell from 4.6 GHz, but C needed only 2% more cycles per copy than
  when alone. Python with the same vocabulary needed 38% more, because its four `Counter`s overflow
  the shared L3.
- **For scale:** reading the file from the page cache would take 27.7 ms. So even C spends 26× longer
  counting than reading: a word count is bound by the work per word, not by bandwidth.

## How to verify it yourself

```sh
gcc -O2 -Wall -Wextra -o work/wordcount bench/wordcount.c
printf 'to be or\nnot to be' > /tmp/tobe.txt && work/wordcount /tmp/tobe.txt
taskset -c 2 work/wordcount work/text-256MiB-seed7.txt
python3 -c "
import os; from dagrun.wordcount import count_range; p = 'work/text-256MiB-seed7.txt'
c = count_range((p, 0, os.path.getsize(p))); print(sum(c.values()), len(c))"
```

The last command counts block by block, as a worker does, and must print the same totals as the C
program: words, then distinct words.

## How it fits the project

The C program is a yardstick, not part of the engine. Its time is a measured limit of this host for
this work, in the same way the C socket round trip ([005](005-round-trip-benchmarks.md)) and the C
fork ([008](008-worker-benchmarks.md)) are.

## A question to reason through

The C program keeps a pointer into the file for each distinct word, not a copy. What would break if it
read the file in 1 MiB `read()` calls into one reused buffer instead of mapping it?

**Answer, to check after trying:** every stored pointer would point into the buffer, and the next
`read()` overwrites the buffer. Each slot's key would silently change, so `memcmp` would compare
against the wrong bytes. The program would then need to copy each new distinct word into storage of
its own, an arena, and handle a word cut at the end of a 1 MiB chunk. Mapping avoids both: the whole
file stays addressable, and the kernel's page cache holds the bytes.
