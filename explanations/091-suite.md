Run `taskset -c 2-5 ./bench.sh --small`. The smoke pass writes
a 16 MiB job report under work/accept-16-… and tests both full IPC sizes.

## 4ee01bb · W6-05

The shell exits on errors or unset variables, changes to its own directory,
clears Python optimization so older assertions remain active and replaces
itself with the suite, forwarding quoted arguments. argparse accepts only
the small flag. Size strings match the child CLIs. Read the allowed CPU
mask and require four logical CPUs. Check GNU's version banner before
promising GNU equivalence.

Path creates work on a new checkout. tempfile makes a fresh results directory
for each pass. Read the CPU model from Linux procfs, print the location and
capture machine_state. The report records size and affinity. The jobs table
requests one sort and aggregate pass, the interleaved transfers of 090 and
the four trials from 089. Pin the transfer to two CPUs and restore four for
other jobs.

Build an argv list using this interpreter and unbuffered output. Redirect
stdout into each job's file. check=True propagates child failure. Reopen,
split, print and store its lines with the command. json.dumps indents the
combined report. Write it only after every child passed. The main guard
keeps importing this module harmless.

Try `./bench.sh --bad`. It should exit 2 before allocating a directory.
Why could a summary written before the last child exits be misleading?
