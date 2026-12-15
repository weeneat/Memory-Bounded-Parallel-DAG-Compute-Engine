import collections
import csv
import operator
import os
import tempfile
import unittest

from dagrun.dag import SUM, Dataset, Node, describe, fuse, order, run_local, stages


class OrderTest(unittest.TestCase):
    def test_every_node_comes_once_after_all_of_its_parents(self):
        read = Node("read_csv", path="log.csv")
        left, right = Node("map", [read]), Node("filter", [read])
        both = Node("join", [left, right])
        nodes = order(Node("write", [both, read]))
        self.assertEqual(len(nodes), 5)
        self.assertEqual(nodes[0], read)
        self.assertEqual(nodes[-1].op, "write")
        for i, node in enumerate(nodes):
            self.assertTrue(all(nodes.index(parent) < i for parent in node.parents), node)

    def test_a_cycle_is_rejected_with_each_node_followed_by_one_that_reads_it(self):
        a = Node("map")
        b = Node("filter", [a])
        c = Node("map", [b])
        a.parents.append(c)  # a reads c, which reads b, which reads a
        with self.assertRaises(ValueError) as caught:
            order(Node("write", [c]))
        named = {repr(node): node for node in (a, b, c)}
        cycle = [named[name] for name in str(caught.exception).removeprefix("cycle: ").split(" -> ")]
        self.assertEqual((len(cycle), cycle[0], set(cycle)), (4, cycle[-1], {a, b, c}))
        self.assertTrue(all(x in y.parents for x, y in zip(cycle, cycle[1:])))

    def test_a_node_that_reads_itself_is_a_cycle(self):
        node = Node("map")
        node.parents.append(node)
        with self.assertRaisesRegex(ValueError, rf"^cycle: {node!r} -> {node!r}$"):
            order(node)

    def test_a_chain_deeper_than_the_recursion_limit_is_ordered(self):
        node = Node("read_csv")
        for _ in range(5_000):
            node = Node("map", [node])
        self.assertEqual([n.op for n in order(node)], ["read_csv"] + ["map"] * 5_000)


class DatasetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "access.csv")
        statuses = (200, 404, 500, 503)  # half are errors; paths' error counts are 2, 2, 4, 8, 16, 32 and 36
        self.rows = [f"2026-12-07T10:00:{i % 60:02d}Z,GET,/api/items/{i.bit_length()},{statuses[i % 4]},"
                     f"{i % 97}" for i in range(200)]
        with open(self.path, "w") as f:
            f.write("\n".join(self.rows) + "\n\n")  # an empty last line is skipped
        self.columns = ("ts", "method", "path", "status", "ms")

    def test_read_filter_map_and_sort_by_give_what_plain_python_gives(self):
        calls = []
        errors = (Dataset.read_csv(self.path, self.columns)
                  .filter(lambda r: calls.append(r) or r.status.startswith("50"))
                  .map(lambda r: (r.path, int(r.ms)))
                  .sort_by(lambda kv: (-kv[1], kv[0])))
        self.assertEqual((calls, errors.node.op, errors.node.parents[0].op), ([], "sort_by", "map"))  # lazy
        fields = [row.split(",") for row in self.rows]
        kept = [(f[2], int(f[4])) for f in fields if f[3].startswith("50")]
        expected = sorted(kept, key=lambda kv: (-kv[1], kv[0]))
        self.assertEqual(errors.collect(), expected)  # on 4 workers, whose filters append to their own calls
        self.assertEqual((errors.collect(workers=0), len(calls)), (expected, 200))  # here: each row once
        rows = Dataset.read_csv(self.path, self.columns)
        first = rows.collect()[0]  # a Row pickled by a worker comes back as this process's class
        self.assertEqual((first.path, first.status, first._fields), ("/api/items/0", "200", self.columns))
        self.assertIs(type(first), rows.node.args["row"])

    def test_collect_and_write_run_on_workers_and_spill_beside_the_data_leaving_nothing_there(self):
        here = os.path.dirname(self.path)
        before, rows = sorted(os.listdir(here)), Dataset.read_csv(self.path, self.columns)
        seen = rows.map(lambda r: [name[:13] for name in os.listdir(here)]).collect(workers=0)  # mid-run
        self.assertIn("dagrun-spill-", seen[0])
        job = rows.map(lambda r: (os.getpid(), 1)).group_by_key().map(lambda kv: (kv[0],))  # spills pairs
        job.write(os.path.join(here, "pids.csv"))  # one line for each pid that ran a map task
        with open(os.path.join(here, "pids.csv")) as f:
            pids = {int(line) for line in f}
        self.assertEqual((len(pids), os.getpid() in pids), (4, False))  # 4 tasks, one on each worker
        self.assertEqual(sorted(os.listdir(here)), sorted(before + ["pids.csv"]))  # no spill directory left

    def test_group_by_key_and_reduce_count_errors_per_path_as_the_reference_job_does(self):
        job = (Dataset.read_csv(self.path, self.columns).filter(lambda r: r.status.startswith("5"))
               .map(lambda r: (r.path, 1)).group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))
        fields = [row.split(",") for row in self.rows]
        counts = collections.Counter(f[2] for f in fields if f[3].startswith("5"))
        self.assertEqual(job.collect(), sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
        self.assertEqual(sorted(counts.values()), [2, 2, 4, 8, 16, 32, 36])

    def test_a_group_keeps_its_values_in_order_and_reduce_folds_them_from_the_left(self):
        pairs = Dataset.read_csv(self.path, self.columns).map(lambda r: (r.path, int(r.ms)))
        groups = collections.defaultdict(list)
        for row in self.rows:
            groups[row.split(",")[2]].append(int(row.split(",")[4]))
        self.assertEqual(sorted(pairs.group_by_key().collect()), sorted(groups.items()))
        folded = [(path, ms[0] - sum(ms[1:])) for path, ms in groups.items()]  # (a - b) - c, not a - (b - c)
        self.assertEqual(sorted(pairs.group_by_key().reduce(operator.sub).collect()), sorted(folded))

    def test_join_pairs_every_left_value_with_every_right_value_of_the_same_key(self):
        rows = Dataset.read_csv(self.path, self.columns)
        errors = rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, r.status))
        slow = rows.filter(lambda r: int(r.ms) > 80).map(lambda r: (r.path, int(r.ms)))
        left, right = errors.collect(), slow.collect()
        nested = [(lk, (lv, rv)) for lk, lv in left for rk, rv in right if lk == rk]  # every pair, compared
        self.assertEqual(sorted(errors.join(slow).collect()), sorted(nested))
        self.assertTrue(len(nested) > len(left) > len({k for k, _ in nested}) > 1)  # keys repeat; some drop

    def test_a_dataset_joined_with_itself_pairs_each_key_s_values_with_each_other(self):
        pairs = Dataset.read_csv(self.path, self.columns).filter(lambda r: r.ts.endswith("0Z")).map(
            lambda r: (r.path, int(r.ms)))
        counts = collections.Counter(k for k, _ in pairs.collect())
        joined = pairs.join(pairs).collect()
        self.assertEqual(sorted(counts.values()), [1, 1, 2, 3, 6, 7])
        self.assertEqual(len(joined), sum(n * n for n in counts.values()))
        self.assertTrue(all((k, (v, v)) in joined for k, v in pairs.collect()))

    def test_a_fused_stage_gives_what_run_local_gives_reading_one_record_at_a_time(self):
        rows = Dataset.read_csv(self.path, self.columns)
        errors = rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, int(r.ms)))
        grouped = errors.group_by_key()  # a left fold by subtraction, so the values' order shows
        totals = grouped.reduce(operator.sub).map(lambda kv: (kv[0], -kv[1])).filter(lambda kv: kv[1] > 99)
        first, second = stages(totals.node)
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(list(fuse(first)(lines)), run_local(errors.node))
        self.assertEqual(list(fuse(second)(run_local(grouped.node))), run_local(totals.node))
        read = []
        out = fuse(first)(read.append(line) or line for line in lines)  # notes each line as it is read
        self.assertEqual(next(out), run_local(errors.node)[0])
        self.assertEqual(read, lines[:3])  # rows 0 and 1 are not errors, so row 2 gives the first record

    def test_write_puts_the_reference_job_s_counts_in_a_file_one_line_each(self):
        out = os.path.join(os.path.dirname(self.path), "errors_by_path.csv")
        with open(out, "w") as f:
            f.write("a stale line, longer than the output\n" * 100)  # replaced, not appended to
        (Dataset.read_csv(self.path, self.columns).filter(lambda r: r.status.startswith("5"))
         .map(lambda r: (r.path, 1)).group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0]))
         .write(out))
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"/api/items/8,36\n/api/items/7,32\n/api/items/6,16\n/api/items/5,8\n"
                                       b"/api/items/4,4\n/api/items/2,2\n/api/items/3,2\n")

    def test_write_quotes_a_field_that_holds_a_comma_or_a_quote_so_csv_reads_it_back(self):
        out = os.path.join(os.path.dirname(self.path), "quoted.csv")
        rows = Dataset.read_csv(self.path, self.columns).filter(lambda r: r.path.endswith("/0"))  # row 0
        rows.map(lambda r: (f"{r.path},{r.method}", f'say "{r.status}"', int(r.ms))).write(out)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b'"/api/items/0,GET","say ""200""",0\n')
        with open(out, newline="") as f:
            self.assertEqual(list(csv.reader(f)), [["/api/items/0,GET", 'say "200"', "0"]])


class StagesTest(unittest.TestCase):
    def setUp(self):
        self.rows = Dataset.read_csv("access.csv", ("ts", "method", "path", "status", "ms"))  # never read

    def test_the_reference_job_has_three_stages_cut_at_group_by_key_and_sort_by(self):
        job = (self.rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, 1))
               .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))
        plan = stages(job.node)
        self.assertEqual([repr(s) for s in plan],
                         ["read_csv -> filter -> map", "group_by_key -> reduce", "sort_by"])
        self.assertEqual([s.parents for s in plan], [[], [plan[0]], [plan[1]]])
        self.assertEqual([s.shuffle for s in plan], ["hash", job.node, None])  # ranges of the sort_by key
        self.assertEqual(job.explain(), "stage 1: read_csv -> filter -> map, hash shuffle\n"
                                        "stage 2: group_by_key -> reduce, reads stage 1, range shuffle\n"
                                        "stage 3: sort_by, reads stage 2")

    def test_a_node_read_through_two_shuffles_is_computed_once_for_each(self):
        x = self.rows.map(lambda r: (r.path, int(r.ms)))
        by_ms = x.sort_by(lambda kv: kv[1])
        plan = stages(x.group_by_key().join(by_ms).node)
        self.assertEqual([repr(s) for s in plan],
                         ["read_csv -> map", "group_by_key", "read_csv -> map", "sort_by", "join"])
        self.assertEqual([[plan.index(p) for p in s.parents] for s in plan], [[], [0], [], [2], [1, 3]])
        self.assertEqual([s.shuffle for s in plan], ["hash", "hash", by_ms.node, "hash", None])
        self.assertIs(plan[0].nodes[1], plan[2].nodes[1])  # one node, run in two stages
        self.assertEqual(describe(plan).splitlines()[3:], ["stage 4: sort_by, reads stage 3, hash shuffle",
                                                           "stage 5: join, reads stage 2 and stage 4"])

    def test_a_long_chain_of_narrow_nodes_is_one_stage_in_running_order(self):
        chain = [self.rows]
        for _ in range(5_000):
            chain.append(chain[-1].map(len))
        (stage,) = stages(chain[-1].node)
        self.assertEqual(stage.nodes, [d.node for d in chain])

    def test_a_self_join_reads_one_stage_twice_and_a_cycle_is_rejected(self):
        x = self.rows.map(lambda r: (r.path, int(r.ms)))
        first, join = stages(x.join(x).node)
        self.assertEqual((join.parents, first.shuffle), ([first, first], "hash"))
        node = Node("map", [self.rows.node])
        node.parents.append(node)
        with self.assertRaisesRegex(ValueError, "^cycle: "):
            stages(node)
