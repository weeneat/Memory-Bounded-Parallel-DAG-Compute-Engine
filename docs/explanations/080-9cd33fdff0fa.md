# 9cd33fd · Record the whole-list writer

Writing the sample now takes roughly 111 ms. Does the observed queue comparison isolate transport costs?

Chapter 080 · [Reading order](INDEX.md) · `9cd33fdff0fa359f7606883dbe1a4ff563918a85`  
Parent `9ac34142a44e3a6923b9c0996208791fe25e0f5d` · [Write whole lists of records](079-9ac34142a44e.md)

## Interpret the comparison

Whole-list writes bring packing close to the practical comparator. The pipeline over five passes now has room to overlap production and consumption. The queue still uses its own batching policy at this revision.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 835 records the decision and the checks available at this point.

> **Record the whole-list writer.** `perf/018-whole-lists.md` measures `9ac3414`.
> - Writing takes 110.8–111.9 ms, 2.62–2.64× faster than `b3f5872`'s writer in the same process.
>   That is the practical, since slicing each block once gains nothing, and 2.16–2.19× the C ideal.
> - The 51 ns a row splits into `cuts` 20, the second slice 2, `marshal.dumps` 15 and the kernel 14.
> - Against `ebd4160` in one process, writing is 3.5–3.6× faster and reading 5.7–5.8×. These
>   replace the résumé's 239 → 175 ns a row.
> - The descriptor transfer now takes 0.180 s at 97.9 MiB and 0.616–0.621 s at 489.6 MiB, at 1.06×
>   and 1.01× the `pread` prototype. It beats the committed queue: 1.28–1.29× and 1.96–2.01× on wall
>   time, and 1.80–1.85× on CPU.
> - Against a queue cut the same way, the 97.9 MiB wall times tie, so `bench/transfer.py`'s queue
>   gets those cuts before milestone 2's result is recorded.
>
> The README's benchmark list now describes `bench.shm` as it has been since commit 71, and adds
> `bench.transfer`.

## Reading the measurements

The ledger records these workloads and comparisons. The ideal column includes models of the necessary work. Each practical figure uses the control named in its record.

| Measured code | Input and operation | Observed | Ideal or estimate | Practical | Record |
|---|---|---|---|---|---|
| [`9ac3414`](079-9ac34142a44e.md) | Pack the 2,176,388 log rows into blocks as whole lists, one core | 110.8–111.9 ms; 2.62–2.64× `b3f5872`, 3.5–3.6× `ebd4160` in the same process | 51.2 ms | 111.1–111.2 ms | [018](../../perf/018-whole-lists.md) |
| [`9ac3414`](079-9ac34142a44e.md) | Move 97.9 MiB of log rows by descriptor, CPUs 2 and 3; queue alongside | 0.180 s, CPU 0.18 s; queue 0.230–0.233 s, CPU 0.33 s | 76.2 ms | 0.169 s | [018](../../perf/018-whole-lists.md) |
| [`9ac3414`](079-9ac34142a44e.md) | The same five times, 489.6 MiB | 0.616–0.621 s, CPU 0.96 s; queue 1.217–1.238 s, CPU 1.73–1.75 s | 281.0 ms | 0.605 s | [018](../../perf/018-whole-lists.md) |

## Boundary to check

Repeat with identical cuts on both paths. Otherwise speed attributed to IPC might come from a different number of Python calls.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `README.md` — Entry point for users and reproduction instructions. Child lines 56–57 · parent lines 56.
- `perf/018-whole-lists.md` — Historical measurement · [018-whole-lists](../../perf/018-whole-lists.md). Added lines 1–166.
- `PROGRESS.md` — Decision and evidence for entry 80 at line 835. Child lines 19–22, 835–848, 887–889 · parent lines 19–20.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv '9cd33fdff0fa359f7606883dbe1a4ff563918a85:perf/018-whole-lists.md' | nl -ba | sed -n '24,28p'
```

~~~~text
  24  ## Results
  25
  26  **Writers, one process, CPU 3.** Seven interleaved calls each:
  27
  28  | | Run 1 | Run 2 |
~~~~

**Next in the history** · [Explain the whole-list writer](081-0ab7793c4da0.md).

## Predict and transfer

1. Writing the sample now takes roughly 111 ms. Does the observed queue comparison isolate transport costs?
2. Would timing only the serializer settle the comparison?

### Answer key

1. The new writer cuts entire lists efficiently, while the committed queue still walks every row in Python. A prototype using identical cuts erased the smaller transfer's wall-time advantage.
2. Serialization omits producer overlap, queue feeding and consumer work. Keep equal batches and measure the full transfer.

<!-- project-explain: 9cd33fdff0fa359f7606883dbe1a4ff563918a85 -->
