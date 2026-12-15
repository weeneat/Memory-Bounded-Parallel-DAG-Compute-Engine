import functools
import operator
import os
import tempfile
import unittest

from dagrun.dag import Dataset, run_local, stages
from dagrun.execute import work
from dagrun.lineage import Run
from dagrun.scheduler import Pool, TaskFailed


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where, path = tmp.name, os.path.join(tmp.name, "kv.csv")
        with open(path, "w") as f:
            f.writelines(f"k{i % 13},{i}\n" for i in range(3000))
        self.rows = Dataset.read_csv(path, ("key", "value"))

    def start(self, sink):
        plan = stages(sink.node)
        pool = Pool(functools.partial(work, plan, pack=True), 2)
        self.addCleanup(pool.close)  # reaps the workers even when the test fails
        return Run(plan, self.where, 1 << 12, 3, 4, pool)

    def test_a_run_gives_run_local_s_records_and_spills_each_attempt_under_its_own_prefix(self):
        sums = self.rows.map(lambda r: (r.key, int(r.value))).group_by_key().reduce(operator.add)
        job = sums.sort_by(lambda kv: kv[1])  # sums differ, so run_local's order is the only right one
        self.assertEqual(self.start(job).records(), run_local(job.node))
        spilled = {name.split("-")[0] for name in os.listdir(self.where) if name.startswith("s")}
        self.assertEqual(spilled, {f"s0t{t}a{t}" for t in range(3)} | {f"s1t{q}a{q + 3}" for q in range(4)})

    def test_a_failed_attempt_fails_the_run(self):
        run = self.start(self.rows.map(lambda r: 1 // (int(r.value) - 2000)))
        with self.assertRaisesRegex(TaskFailed, r"(?s)^attempt \d+ failed:.*ZeroDivisionError"):
            run.records()
