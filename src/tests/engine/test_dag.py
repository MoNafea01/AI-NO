"""Tests for app.engine.dag — pure DAG helper functions."""

from unittest.mock import MagicMock

from app.engine.dag import (
    ReadyQueue,
    build_dag,
    compute_node_hash,
    extract_node_ids,
    find_downstream,
    topological_sort,
)


class TestExtractNodeIds:
    def test_empty_ports(self):
        assert extract_node_ids({}) == []
        assert extract_node_ids(None) == []

    def test_port_refs(self):
        ports = {"X": "a:out", "y": "b:out"}
        assert extract_node_ids(ports) == ["a", "b"]

    def test_ids_are_normalised(self):
        node_id = "0192f0c1-2b3a-7c4d-8e5f-000000000001"
        assert extract_node_ids({"X": f"{node_id.upper()}:out"}) == [node_id]


class TestBuildDag:
    def _make_node(self, node_id, *parents):
        node = MagicMock()
        node.id = node_id
        node.in_ports = {f"p{i}": f"{p}:out" for i, p in enumerate(parents)}
        return node

    def test_simple_chain(self):
        n1 = self._make_node("1")
        n2 = self._make_node("2", "1")
        n3 = self._make_node("3", "2")
        dag = build_dag([n1, n2, n3])
        assert dag == {"1": {"2"}, "2": {"3"}, "3": set()}

    def test_diamond(self):
        n1 = self._make_node("1")
        n2 = self._make_node("2", "1")
        n3 = self._make_node("3", "1")
        n4 = self._make_node("4", "2", "3")
        dag = build_dag([n1, n2, n3, n4])
        assert dag["1"] == {"2", "3"}
        assert dag["2"] == {"4"}
        assert dag["3"] == {"4"}
        assert dag["4"] == set()

    def test_self_reference_ignored(self):
        n1 = self._make_node("1", "1")
        dag = build_dag([n1])
        assert dag["1"] == set()

    def test_external_reference_ignored(self):
        n1 = self._make_node("1", "99")
        dag = build_dag([n1])
        assert dag["1"] == set()


class TestFindDownstream:
    def test_linear_chain(self):
        dag = {1: {2}, 2: {3}, 3: set()}
        assert find_downstream(dag, [1]) == {1, 2, 3}

    def test_diamond(self):
        dag = {1: {2, 3}, 2: {4}, 3: {4}, 4: set()}
        assert find_downstream(dag, [1]) == {1, 2, 3, 4}

    def test_partial_downstream(self):
        dag = {1: {2}, 2: {3}, 3: set()}
        assert find_downstream(dag, [2]) == {2, 3}

    def test_no_downstream(self):
        dag = {1: {2}, 2: set()}
        assert find_downstream(dag, []) == set()


class TestTopologicalSort:
    def test_linear_chain(self):
        dag = {1: {2}, 2: {3}, 3: set()}
        result = topological_sort(dag, {1, 2, 3})
        assert result.index(1) < result.index(2) < result.index(3)

    def test_diamond(self):
        dag = {1: {2, 3}, 2: {4}, 3: {4}, 4: set()}
        result = topological_sort(dag, {1, 2, 3, 4})
        assert result.index(1) < result.index(2)
        assert result.index(1) < result.index(3)
        assert result.index(2) < result.index(4)
        assert result.index(3) < result.index(4)

    def test_independent_nodes(self):
        dag = {1: set(), 2: set(), 3: set()}
        result = topological_sort(dag, {1, 2, 3})
        assert set(result) == {1, 2, 3}

    def test_cycle_detection(self):
        dag = {1: {2}, 2: {1}}
        result = topological_sort(dag, {1, 2})
        assert set(result) == {1, 2}


class TestReadyQueue:
    def test_a_node_is_ready_when_all_before_it_finished(self):
        queue = ReadyQueue({1: {3}, 2: {3}, 3: set()}, [1, 2, 3])
        assert (queue.take(), queue.take(), queue.take()) == (1, 2, None)
        queue.finish(2)
        assert queue.take() is None
        queue.finish(1)
        assert queue.take() == 3
        assert queue.unreached() == []

    def test_a_short_branch_does_not_hold_back_a_long_one(self):
        queue = ReadyQueue({1: set(), 2: {3}, 3: {4}, 4: set()}, [1, 2, 3, 4])
        assert (queue.take(), queue.take()) == (1, 2)
        queue.finish(2)
        assert queue.take() == 3  # while 1 still runs
        queue.finish(3)
        assert queue.take() == 4

    def test_nodes_outside_the_run_are_not_waited_for(self):
        queue = ReadyQueue({1: {2}, 2: {3}, 3: set()}, [2])
        assert queue.take() == 2
        queue.finish(2)
        assert queue.take() is None

    def test_a_node_held_back_keeps_its_place(self):
        queue = ReadyQueue({1: set(), 2: set()}, [1, 2])
        assert queue.take(lambda n: n != 1) == 2
        assert queue.take(lambda n: n != 1) is None
        assert queue.take() == 1

    def test_a_cycle_and_what_follows_it_are_never_reached(self):
        queue = ReadyQueue({1: {2}, 2: {3}, 3: {2, 4}, 4: set()}, [1, 2, 3, 4])
        assert queue.take() == 1
        queue.finish(1)
        assert queue.take() is None
        assert queue.unreached() == [2, 3, 4]


class TestComputeNodeHash:
    def _hash(self, params=None, parent_hashes=None, **overrides):
        """Helper to call the current compute_node_hash signature."""
        return compute_node_hash(
            node_name=overrides.get("node_name", "test_node"),
            params=params or {},
            in_ports=overrides.get("in_ports", {}),
            parent_hashes=parent_hashes or {},
        )

    def test_deterministic(self):
        h1 = self._hash({"a": 1}, {"10": "hash1"})
        h2 = self._hash({"a": 1}, {"10": "hash1"})
        assert h1 == h2

    def test_different_params(self):
        h1 = self._hash({"a": 1})
        h2 = self._hash({"a": 2})
        assert h1 != h2

    def test_different_parents(self):
        h1 = self._hash(
            in_ports={"Data": "10:out"},
            parent_hashes={"10": "hash1"},
        )
        h2 = self._hash(
            in_ports={"Data": "10:out"},
            parent_hashes={"10": "hash2"},
        )
        assert h1 != h2

    def test_different_type(self):
        h1 = self._hash({"a": 1}, node_name="type_a")
        h2 = self._hash({"a": 1}, node_name="type_b")
        assert h1 != h2

    def test_different_topology(self):
        h1 = self._hash(in_ports={"Data": "1:out"})
        h2 = self._hash(in_ports={"Data": "2:out"})
        assert h1 != h2

    def test_returns_sha256(self):
        h = self._hash()
        assert len(h) == 64
