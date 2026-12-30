# b03ccdc · Record the perf of the coordinator's cleanup

Does a 7.4–7.5 ms cleanup for 1,000 segments guarantee every SIGTERM completes that quickly?

Chapter 062 · [Reading order](INDEX.md) · `b03ccdc0db7e7679bda63a3ce3a6f0d98612b698`  
Parent `8411049c2a5e218c01fc6e6eaa93bd0aaed1e3ce` · [Delete a coordinator's segments however it ends](061-8411049c2a5e.md)

## Interpret the comparison

Time begins with a signal and ends when the parent can reap the coordinator. The 1,000 unlinks account for most of this interval. A direct call to the cleanup function omits part of that protocol.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 574 records the decision and the checks available at this point.

> **Record the perf of the coordinator's cleanup.** A coordinator inside `owned()` holds 1,000
> segments of 64 KiB and gets `SIGTERM`. 7.4–7.5 ms after the `kill`, it has been reaped and its
> segments are gone. That is 1.08–1.10× the cheapest Python, a handler that deletes and exits, and
> about 1.2× the ideal of 6.2 ms (an estimate).
> - Ctrl-C costs the same.
> - After `SIGKILL`, the next startup's sweep takes 7.6–7.7 ms.
> - Entering and leaving `owned()` costs 9 µs.
>
> Finding: a signal that lands just before a blocking call is handled only when the call ends.
> - It hit 2 of 28 `SIGTERM` timings in a first run.
> - It hit 101–116 of 200 trials when the child blocks in `time.sleep` on another CPU, but only 1
>   of 200 when it blocks in `epoll_wait`.
>
> Decision: keep `owned()`, and give milestone 3's event loop a `signal.set_wakeup_fd` socket. The
> résumé gains a bullet on segment cleanup. Perf: [014](../../perf/014-owned-cleanup.md).

## Reading the measurements

The ledger records these workloads and comparisons. The ideal column includes models of the necessary work. Each practical figure uses the control named in its record.

| Measured code | Input and operation | Observed | Ideal or estimate | Practical | Record |
|---|---|---|---|---|---|
| [`8411049`](061-8411049c2a5e.md) | `SIGTERM` to a coordinator holding 1,000 segments of 64 KiB, until it is reaped and they are gone, CPU 3 | 7.38–7.48 ms | about 6.2 ms (est.) | 6.83–6.84 ms | [014](../../perf/014-owned-cleanup.md) |

## Boundary to check

Count surviving names separately from the exit status. A signal handler cannot catch SIGKILL, so the next startup still needs a sweep.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `perf/014-owned-cleanup.md` — Historical measurement · [014-owned-cleanup](../../perf/014-owned-cleanup.md). Added lines 1–123.
- `PROGRESS.md` — Decision and evidence for entry 62 at line 574. Child lines 26–31, 574–588, 621.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv 'b03ccdc0db7e7679bda63a3ce3a6f0d98612b698:perf/014-owned-cleanup.md' | nl -ba | sed -n '11,15p'
```

~~~~text
  11  ## Results
  12
  13  From `kill` until the child is reaped and its segments are gone, for run 1 / run 2:
  14
  15  | Case | Median [range] | Ideal (estimate) | Practical | Ours ÷ practical | Ours ÷ ideal |
~~~~

**Next in the history** · [Explain the coordinator's cleanup](063-632dcd62a66b.md).

## Predict and transfer

1. Does a 7.4–7.5 ms cleanup for 1,000 segments guarantee every SIGTERM completes that quickly?
2. How could a selector react to such a signal?

### Answer key

1. No. The report identifies a race just before a blocking call. Python may defer the handler until control returns, delaying cleanup despite fast unlinking.
2. A wakeup descriptor can make a pending signal readable to the event loop. It requires registration, draining and careful descriptor cleanup.

<!-- project-explain: b03ccdc0db7e7679bda63a3ce3a6f0d98612b698 -->
