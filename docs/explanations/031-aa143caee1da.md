# aa143ca · Explain the pool benchmarks

Two workers handle 64 spins. Why measure coordinator CPU separately from elapsed time?

Chapter 031 · [Reading order](INDEX.md) · `aa143caee1da01646b6909723b55f14811939e64`  
Parent `91e88852925a08c298acc7b4bf536c66c6988a09` · [Explain the pool](030-91e88852925a.md)

## What the new walkthrough makes visible

The executable behavior comes from [Benchmark the pool on tiny and CPU-bound tasks](018-6535aafb098b.md). This commit adds a [worked example](../../explanations/010-pool-benchmarks.md) to the original series. The line references below use its first version.

Manual 010, lines 45–51, compares 64 one-spin requests against two requests of 32 spins each. This holds arithmetic fixed while changing dispatch count. It cannot establish how coarse tasks behave under uneven input sizes.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 215 records the decision and the checks available at this point.

> **Explain the pool benchmarks.** `explanations/010-pool-benchmarks.md` walks through commit 18: the
> two-worker round step by step, CPU pinning to separate physical cores, the coordinator's CPU per
> task and the C parent's 2.65 µs ideal, and the spin ideal from per-core clock speeds. Every code
> commit so far now has a walkthrough.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `explanations/010-pool-benchmarks.md` — New worked example · [010-pool-benchmarks](../../explanations/010-pool-benchmarks.md). Added lines 1–125.
- `PROGRESS.md` — Decision and evidence for entry 31 at line 215. Child lines 215–218.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Child lines 33, 45 · parent lines 33.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv 'aa143caee1da01646b6909723b55f14811939e64:explanations/010-pool-benchmarks.md' | nl -ba | sed -n '45,49p'
```

~~~~text
  45  5. **Spins:** `("spin", i, 64)` for `i` in 0–63 runs `range(i, 64, 64)`, which is exactly one spin. So
  46     `pool.map(spins)` is 64 tasks of about 5.3 ms, handed out one at a time: 185.4–186.1 ms with two
  47     workers.
  48  6. **Shares:** `("spin", w, 2)` for `w` in 0 and 1 runs `range(w, 64, 2)`, 32 spins each. That is one
  49     big task per worker, so the pool hands out work only once: 181.0–182.4 ms. The difference from step
~~~~

**Next in the history** · [Count words in parallel](032-c7cb421945b0.md).

## Predict and transfer

1. Two workers handle 64 spins. Why measure coordinator CPU separately from elapsed time?
2. What if the workers share one physical core?

### Answer key

1. The walkthrough shows how the parent can sleep while workers run. Its CPU time isolates dispatch effort that a wall timer includes alongside computation and waiting.
2. Sibling hardware threads share resources. The separate-core speed estimate would then overstate available execution capacity.

<!-- project-explain: aa143caee1da01646b6909723b55f14811939e64 -->
