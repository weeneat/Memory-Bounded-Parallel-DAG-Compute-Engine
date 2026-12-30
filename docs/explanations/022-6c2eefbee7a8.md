# 6c2eefb · Explain the input splits

The midpoint of an eight-byte file is already a line start. Why does the walkthrough inspect byte 3?

Chapter 022 · [Reading order](INDEX.md) · `6c2eefbee7a8d0353fbdeede91933f5793d0e4c7`  
Parent `740f83772fb973cab41ff52512151a6110c93b3a` · [Explain every commit](021-740f83772fb9.md)

## What the new walkthrough makes visible

The executable behavior comes from [Split input files into newline-aligned byte ranges](003-966160714763.md). This commit adds a [worked example](../../explanations/001-input-splits.md) to the original series. The line references below use its first version.

Manual 001, lines 144–150, counts two `pread` calls for the ten-byte unterminated line. The empty second read confirms EOF and eliminates the proposed cut at 6. A longer line spanning multiple reads needs more probes.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 182 records the decision and the checks available at this point.

> **Explain the input splits.** `explanations/README.md` maps each commit to its explanation, and
> `explanations/001-input-splits.md` walks through commit 3 from `split_ranges` on an 8-byte file.
> Each worked example, including the question's answer, was run against the code.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `explanations/001-input-splits.md` — New worked example · [001-input-splits](../../explanations/001-input-splits.md). Added lines 1–150.
- `PROGRESS.md` — Decision and evidence for entry 22 at line 182. Child lines 182–184.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Added lines 1–36.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv '6c2eefbee7a8d0353fbdeede91933f5793d0e4c7:explanations/001-input-splits.md' | nl -ba | sed -n '144,148p'
```

~~~~text
 144  What does `split_ranges` return for a 10-byte file holding `b"abcdefghij"`, with no newline, when
 145  asked for 3 pieces? How many `pread` calls does it make?
 146
 147  **Answer, to check after trying:** the cut at 3 searches from byte 2 and finds no newline. The first
 148  `pread` returns `b"cdefghij"` and the second returns `b""`, so the cut moves to 10, the end of the file.
~~~~

**Next in the history** · [Explain the benchmark harness](023-9b533da70ab3.md).

## Predict and transfer

1. The midpoint of an eight-byte file is already a line start. Why does the walkthrough inspect byte 3?
2. Would checking only concatenated bytes catch that imbalance?

### Answer key

1. A newline immediately before offset 4 proves the cut is valid. Starting the search at 4 could skip a complete line and unbalance the tasks.
2. No. Two adjacent ranges can reconstruct the input with the wrong cut. Check the expected boundary separately.

<!-- project-explain: 6c2eefbee7a8d0353fbdeede91933f5793d0e4c7 -->
