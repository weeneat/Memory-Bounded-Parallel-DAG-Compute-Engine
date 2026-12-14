import unittest

from dagrun.dag import Node, order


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
