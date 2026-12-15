import operator
import os
import tempfile
import unittest

from dagrun.dag import SUM, Dataset, run_local, stages
from dagrun.execute import run_stages, run_task
from dagrun.splits import split_ranges


class ExecuteTest(unittest.TestCase):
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
        runs, sample = run_task(first, (0, os.path.getsize(self.path)), f"{self.where}/s0t0", 1 << 14, 3)
        written = sorted({p for p, _, _ in runs})
        self.assertEqual((written, len(runs), sample), ([0, 1, 2], 27, []))  # 9 spills; no sample, no sort
        ours = [record for q in range(3)  # each partition's runs in spill order, so values keep their order
                for record in run_task(second, [path for p, path, _ in runs if p == q], None, None, 3)]
        self.assertEqual(sorted(ours), sorted(run_local(job.node)))  # a - b - c folds in the order they came

    def run_both(self, job):  # in a new directory: 3 tasks a stage, 4 partitions and a 16 KiB budget
        self.spilled = tempfile.mkdtemp(dir=self.where)
        return run_stages(job.node, self.spilled, 1 << 14, 3, 4), run_local(job.node)

    def test_a_plan_s_stages_run_in_order_and_give_run_local_s_records(self):
        ours, local = self.run_both(self.rows.filter(lambda r: r.status == "404").map(lambda r: r.ms))
        self.assertEqual((ours, len(ours)), (local, 2250))  # one stage: its tasks' records in file order
        pairs = self.rows.map(lambda r: (r.path, int(r.ms)))
        for job in (pairs.group_by_key(), pairs.group_by_key().reduce(operator.sub)):
            ours, local = self.run_both(job)
            self.assertEqual(sorted(ours), sorted(local))  # by partition, then key, not first appearance
            names = {name[:4] for name in os.listdir(self.spilled)}  # stage 0's runs, by task
            self.assertEqual(sorted(names), ["s0t0", "s0t1", "s0t2"])

    def test_the_reference_job_and_a_sort_with_many_ties_give_run_local_s_order(self):
        job = (self.rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, 1))
               .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))
        ours, local = self.run_both(job)
        self.assertEqual((ours, sum(count for _, count in ours)), (local, 4500))  # sorted ranges, in order
        ours, local = self.run_both(self.rows.map(lambda r: (r.status, int(r.ms))).sort_by(lambda t: t[0]))
        self.assertEqual((ours, len(ours)), (local, 9000))  # 4 keys: ties keep the file's order
        none = self.rows.filter(lambda r: r.ms == "x").sort_by(lambda r: r.ms)  # an empty sample: one range
        self.assertEqual(self.run_both(none), ([], []))

    def test_a_task_before_a_sort_spills_its_keyed_records_to_one_partition_and_samples_them(self):
        first = stages(self.rows.map(lambda r: (r.status, int(r.ms))).sort_by(lambda t: t[0]).node)[0]
        runs, sample = run_task(first, (0, os.path.getsize(self.path)), f"{self.where}/s0t0", 1 << 14, 3)
        self.assertEqual(({p for p, _, _ in runs}, len(runs), len(sample)), ({0}, 9, 36))  # 4 keys a run

    def test_a_join_reads_each_partition_from_both_parents(self):
        counts = self.rows.map(lambda r: (r.path, 1)).group_by_key().reduce(SUM)
        errors = self.rows.filter(lambda r: r.status == "500").map(lambda r: (r.path, int(r.ms)))
        some = counts.filter(lambda kv: kv[0] < "/api/items/5")  # 8 of the 13 paths: 0 to 4 and 10 to 12
        ours, local = self.run_both(errors.join(some))
        self.assertEqual((sorted(ours), len(ours)), (sorted(local), 1385))
