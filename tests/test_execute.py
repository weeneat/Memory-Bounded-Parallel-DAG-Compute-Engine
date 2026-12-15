import operator
import os
import tempfile
import unittest

from dagrun.dag import Dataset, run_local, stages
from dagrun.execute import run_task
from dagrun.splits import split_ranges


class RunTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where, self.path = tmp.name, os.path.join(tmp.name, "access.csv")
        statuses = (200, 404, 500, 503)
        rows = [f"2026-12-07T10:00:{i % 60:02d}Z,GET,/api/items/{i * 7 % 13},{statuses[i % 4]},{i % 97}"
                for i in range(9000)]
        with open(self.path, "w") as f:
            f.write("\n".join(rows) + "\n\n")  # an empty last line is skipped
        self.rows = Dataset.read_csv(self.path, ("ts", "method", "path", "status", "ms"))

    def test_tasks_over_the_file_s_ranges_give_run_local_s_records_in_its_order(self):
        job = self.rows.filter(lambda r: r.status == "404").map(lambda r: r.ms)
        (stage,) = stages(job.node)  # it ends the plan, so each task returns its records
        ours = [record for task in split_ranges(self.path, 3)
                for record in run_task(stage, task, None, None, 3)]
        self.assertEqual((ours, len(ours)), (run_local(job.node), 2250))

    def test_a_task_spills_by_partition_and_each_partition_s_task_groups_its_runs(self):
        job = self.rows.map(lambda r: (r.path, int(r.ms))).group_by_key().reduce(operator.sub)
        first, second = stages(job.node)
        runs = run_task(first, (0, os.path.getsize(self.path)), f"{self.where}/s0t0", 1 << 14, 3)
        self.assertEqual((sorted({p for p, _, _ in runs}), len(runs)), ([0, 1, 2], 27))  # 9 spills of 1,024
        ours = [record for q in range(3)  # each partition's runs in spill order, so values keep their order
                for record in run_task(second, [path for p, path, _ in runs if p == q], None, None, 3)]
        self.assertEqual(sorted(ours), sorted(run_local(job.node)))  # a - b - c folds in the order they came
