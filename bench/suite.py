"""One acceptance pass. A missing summary means the suite did not finish."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from bench.harness import machine_state
from bench.sort import GNU


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--small", action="store_true", help="16 MiB log, full IPC comparison")
    size = "16" if parser.parse_args().small else "2048"
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) < 4:
        parser.error("need four available CPUs")
    if "GNU coreutils" not in subprocess.check_output([GNU[0], "--version"], text=True):
        parser.error("need GNU sort")
    Path("work").mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir="work", prefix=f"accept-{size}-"))
    cpu = next(x for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name"))
    print(out, cpu, machine_state(), flush=True)
    report = dict(machine=machine_state(), cpu=cpu, cpus=cpus, MiB=int(size))
    jobs = {"sort": [size, "1"], "aggregate": [size, "1"], "transfer": [], "scaling": [str(out), size]}
    for job, args in jobs.items():
        os.sched_setaffinity(0, cpus[:2] if job == "transfer" else cpus)
        command = [sys.executable, "-u", "-m", "bench." + job, *args]
        with (out / (job + ".txt")).open("w") as log:
            subprocess.run(command, check=True, stdout=log)
        lines = (out / (job + ".txt")).read_text().splitlines()
        print(*lines, sep="\n", flush=True)
        report[job] = dict(command=command, output=lines)
    (out / "summary.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
