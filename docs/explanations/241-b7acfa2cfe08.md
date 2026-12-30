# b7acfa2 · Verify exact transfer sizes and portable sort digests (W6-04)

A file contains abc and def on consecutive lines. How can an IPC comparison transfer exactly five payload bytes?

Chapter 241 · [Reading order](INDEX.md) · `b7acfa2cfe0861185cad3be8300d83c1ad4c32b8`  
Parent `95d1969b23349b5b1b22710812774d19237b195b` · [docs: measure and explain W6-03 (W6-03-notes)](240-95d1969b2334.md)

## Follow the change

Read a little more than the payload target to account for separators. Pop whole rows from the end while the surplus permits and trim just the remaining excess. Validate each transfer. Streaming digest updates replace the newer file_digest dependency, and the CLI allows a single sort or aggregate pass.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 2293 records the decision and the checks available at this point.

> **W6-04 · Verify exact transfer sizes and portable sort digests.** Trim the last IPC row to count payload bytes exactly. Stream SHA-256 on Python 3.10 and allow one acceptance iteration.
> Verified 115 tests and the sorted oracle in [073](../../perf/073-payload.md).
> No new résumé performance claim from five short runs.

## What the paired run measures

Record [073-payload](../../perf/073-payload.md) lines 17–20 covers the precommit tree. Five pairs on 350,000 seeded rows use four workers, a 16 MiB buffer each and no address cap. Each run compares the 300 sorted totals with a specialized byte parser and four Counters. Both paths include pool lifetime.

DAG median 83.286 [82.181–89.481], practical median 45.273 [43.155–45.817]. Times are milliseconds with minimum and maximum in brackets. A scan alone at 17.7 GB/s would take an estimated 0.953 ms for 16,863,029 bytes. The DAG took 87.4× that floor and 1.84× the practical (+38.013 ms). This comparison includes the whole clean job. It cannot isolate the cost of this change.

## Boundary to check

For abc and def, a target of five bytes keeps abc and de. Six retains both complete rows and seven raises. Counting delivered rows and producer payload size is weaker than validating every byte received.

## Where to read the diff

- `bench/aggregate.py` — Workload or measuring code. Child lines 35 · parent lines 35.
- `bench/sort.py` — Workload or measuring code · `digest` (17–24). Child lines 6, 14, 20–22, 42 · parent lines 13, 19, 39.
- `bench/transfer.py` — Workload or measuring code · `payload` (111–122). Child lines 111–124, 128–129, 135–136 · parent lines 114.
- `tests/test_bench_transfer.py` — Regression cases · `test_payload_stops_at_the_exact_byte_count` (140–148). Child lines 137–148.
- `perf/073-payload.md` — Historical measurement · [073-payload](../../perf/073-payload.md). Added lines 1–22.
- `PROGRESS.md` — Decision and evidence for entry 241 at line 2293. Child lines 2293–2295.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv 'b7acfa2cfe0861185cad3be8300d83c1ad4c32b8:bench/transfer.py' | nl -ba | sed -n '115,121p'
```

~~~~text
 115      extra = sum(map(len, rows)) - size
 116      if extra < 0:
 117          raise ValueError("not enough payload")
 118      while rows and len(rows[-1]) <= extra:
 119          extra -= len(rows.pop())
 120      if extra:
 121          rows[-1] = rows[-1][:-extra]
~~~~

## What would catch a regression?

`tests/test_bench_transfer.py` line 148

A source shorter than the requested payload must be rejected. Silently timing fewer bytes would inflate the reported throughput.

```python
self.assertRaises(ValueError, payload, f.name, 7)
```

## Hindsight

The driver now transfers exactly the requested payload bytes. [Chapter 242](242-04b1b83232f5.md) records the paired measurements and distinguishes producer plus consumer CPU from elapsed time.

For a line-by-line example, see [walkthrough 090](../../explanations/090-payload.md) in the original series.

**Next in the history** · [docs: measure and explain W6-04 (W6-04-notes)](242-04b1b83232f5.md).

## Predict and transfer

1. A file contains abc and def on consecutive lines. How can an IPC comparison transfer exactly five payload bytes?
2. Could a damaged row with unchanged length still pass?

### Answer key

1. The new loader removes separators and trims the final row to de. It checks the producer's payload size and received row count before publishing throughput.
2. Yes. These checks detect missing volume. A content digest would detect more corruption at an additional computational cost.

<!-- project-explain: b7acfa2cfe0861185cad3be8300d83c1ad4c32b8 -->
