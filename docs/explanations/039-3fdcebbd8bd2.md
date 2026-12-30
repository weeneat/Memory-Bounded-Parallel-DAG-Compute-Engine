# 3fdcebb · Explain the block writer

How do writes of 19 and 65,528 bytes produce a 69,624-byte file?

Chapter 039 · [Reading order](INDEX.md) · `3fdcebbd8bd2870bd0aab5a350d770c938c14ab2`  
Parent `7abdb39eb6872dacd1da8f3f9d3782879dd7b954` · [Write records into /dev/shm blocks](038-7abdb39eb687.md)

## What the new walkthrough makes visible

The executable behavior comes from [Write records into /dev/shm blocks](038-7abdb39eb687.md). This commit adds a [worked example](../../explanations/014-block-writer.md) to the original series. The line references below use its first version.

Manual 014, lines 148–154, pairs two 32,764-byte rows with four-byte headers. They exactly fill 65,536 bytes. This catches premature flushing on equality but needs a separate case for a record too large to share a block.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 281 records the decision and the checks available at this point.

> **Explain the block writer.** `explanations/014-block-writer.md` traces commit 38 under `strace`:
> three records make two `pwrite`s, of 19 bytes at offset 0 and 65,528 at offset 4,096, and a
> 69,624-byte file in 17 pages whose unwritten gap reads as zeros. It covers `O_EXCL`, `O_CLOEXEC`,
> `pwrite`, Python's `%` with a negative left side, page-aligned `mmap` offsets, `bytearray`
> growth, and the nine seeded bugs.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `explanations/014-block-writer.md` — New worked example · [014-block-writer](../../explanations/014-block-writer.md). Added lines 1–218.
- `PROGRESS.md` — Decision and evidence for entry 39 at line 281. Child lines 281–285.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Child lines 52–53.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv '3fdcebbd8bd2870bd0aab5a350d770c938c14ab2:explanations/014-block-writer.md' | nl -ba | sed -n '148,152p'
```

~~~~text
 148    dead processes.
 149  - **`test_blocks_hold_whole_records_and_start_where_mmap_can_map`** writes:
 150    - two records of 32,764 bytes, which with their headers fill a block exactly: length 65,536;
 151    - a 131,072-byte record, alone in a block of 131,076;
 152    - a 65,526-byte record that leaves 6 bytes free, too few for the 4-byte record `b"four"` and its
~~~~

**Next in the history** · [Benchmark the block writer](040-f59cbbe09319.md).

## Predict and transfer

1. How do writes of 19 and 65,528 bytes produce a 69,624-byte file?
2. What if the first block ends exactly on a page boundary?

### Answer key

1. The trace places the second write at 4,096. Adding its length gives the final extent. The intervening 4,077 bytes read as zeros without a padding write.
2. The alignment adjustment is zero. Always adding a page would waste space and shift every subsequent descriptor.

<!-- project-explain: 3fdcebbd8bd2870bd0aab5a350d770c938c14ab2 -->
