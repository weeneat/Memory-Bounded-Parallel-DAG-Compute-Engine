# dbe8ffb · Explain the stages on workers

A child successfully computes a runtime-created Row. Can its reply still fail?

Chapter 198 · [Reading order](INDEX.md) · `dbe8ffbb084ae216683ceedace49d91166d71e2a`  
Parent `cd9986ff560ec65d29a08abfce3360454fae50fd` · [Measure the stages on workers](197-cd9986ff560e.md)

## What the new walkthrough makes visible

The executable behavior comes from [Run each stage's tasks on forked workers](196-4028ff7dfb80.md). This commit adds a [worked example](../../explanations/071-stages-on-workers.md) to the original series. The line references below use its first version.

Manual 071, lines 30–40. Compare 138-byte source messages with a 348-byte reducer message listing two files. Sending metadata still costs more as run counts grow. These small requests cannot establish performance at high fan-in.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 1982 records the decision and the checks available at this point.

> **Explain the stages on workers.** `explanations/071-stages-on-workers.md` traces the six-row job on
> 2 workers, printing each task message and its pickled size, the pid that runs each task and each
> stage's results, then a failing job's `TaskFailed` with no child left. It covers:
> - why a task names its stage by number;
> - `functools.partial`;
> - one pool for the whole job;
> - how `close` ends idle and busy workers, with SIGPIPE ignored;
> - the cap;
> - what must pickle;
> - a pitfall the trace met: a forked child inherits unflushed stdout buffers.

This revision changes documents only. Any execution results above are historical observations. It adds no executable test.

## Where to read the diff

- `explanations/071-stages-on-workers.md` — New worked example · [071-stages-on-workers](../../explanations/071-stages-on-workers.md). Added lines 1–263.
- `PROGRESS.md` — Decision and evidence for entry 198 at line 1982. Child lines 1982–1991.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Child lines 211–212.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv 'dbe8ffbb084ae216683ceedace49d91166d71e2a:explanations/071-stages-on-workers.md' | nl -ba | sed -n '30,34p'
```

~~~~text
  30  coordinator pid 2605954
  31    send (0, (0, (0, 57), 's0t0', 1048576, 2)): 138 bytes pickled
  32    send (1, (0, (57, 114), 's0t1', 1048576, 2)): 138 bytes pickled
  33      pid 2605958 runs s0t0
  34      pid 2605957 runs s0t1
~~~~

**Next in the history** · [Run collect and write on forked workers](199-45b62f0582e0.md).

## Predict and transfer

1. A child successfully computes a runtime-created Row. Can its reply still fail?
2. What if that same row is converted into a plain tuple?

### Answer key

1. The walkthrough distinguishes inherited execution from serialized replies. The callable survived fork, but pickle needs a way to find the returned class in the coordinator.
2. Pickle can transport it, though field names disappear unless the protocol carries the schema separately.

<!-- project-explain: dbe8ffbb084ae216683ceedace49d91166d71e2a -->
