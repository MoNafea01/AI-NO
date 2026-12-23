"""Pure helper functions for DAG-based workflow execution.

These are shared between the async ``WorkflowExecutor`` and the runner.
No database access — pure data transformations only.
"""

import hashlib
import json
import logging
import os
from collections import deque
from collections.abc import Callable

from app.core.catalog import SUBFLOW_FRAME
from app.core.ports import ref_node_id

logger = logging.getLogger(__name__)


def extract_node_ids(ports) -> list[str]:
    """Extract the node ids a node's ports refer to."""
    return [ref_node_id(ref) for ref in (ports or {}).values()]


def build_dag(nodes: list) -> dict[str, set[str]]:
    """Map each node id to its children, from what is connected to each node's inputs."""
    existing = {n.id for n in nodes}
    dag: dict[str, set[str]] = {n.id: set() for n in nodes}
    for n in nodes:
        for parent_id in extract_node_ids(n.in_ports):
            if parent_id in existing and parent_id != n.id:
                dag[parent_id].add(n.id)
    return dag


def result_is_lost(node) -> bool:
    """Whether a completed node's file was deleted from outside."""
    path = (node.payload or {}).get("node_data")
    return node.status == "completed" and bool(path) and not os.path.exists(path)


def flows_to_run(nodes: list, changed_node_ids: list[str]) -> set[str]:
    """The nodes of every flow that a run is about: all that are connected to a node it starts from.

    A subflow's frame is one of them if a node in it is.
    """
    frames = {n.id for n in nodes if n.node_name == SUBFLOW_FRAME}
    steps = [n for n in nodes if n.id not in frames]
    changed = set(changed_node_ids)
    if changed:
        start = [n.id for n in steps if n.id in changed or n.parent_id in changed]
    else:
        start = [n.id for n in steps if n.status != "completed" or result_is_lost(n)]
    dag = build_dag(steps)
    parents = find_parents(dag)
    found = find_downstream({nid: dag[nid] | parents[nid] for nid in dag}, start)
    return found | {n.parent_id for n in steps if n.id in found and n.parent_id}


def find_parents(dag: dict[str, set[str]]) -> dict[str, set[str]]:
    """Invert a parent → children map into a child → parents map."""
    parents: dict[str, set[str]] = {nid: set() for nid in dag}
    for parent, children in dag.items():
        for child in children:
            parents[child].add(parent)
    return parents


def find_downstream(dag: dict[str, set[str]], start_ids: list[str]) -> set[str]:
    visited = set(start_ids)
    queue = deque(start_ids)
    while queue:
        nid = queue.popleft()
        for child in dag.get(nid, set()):
            if child not in visited:
                visited.add(child)
                queue.append(child)
    return visited


def topological_sort(dag: dict[str, set[str]], subset: set[str]) -> list[str]:
    in_degree: dict[str, int] = {nid: 0 for nid in subset}
    for src in subset:
        for dst in dag.get(src, set()):
            if dst in subset:
                in_degree[dst] = in_degree.get(dst, 0) + 1
    queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
    ordered = []
    while queue:
        nid = queue.popleft()
        ordered.append(nid)
        for dst in dag.get(nid, set()):
            if dst in subset:
                in_degree[dst] -= 1
                if in_degree[dst] == 0:
                    queue.append(dst)
    if len(ordered) != len(subset):
        missing = subset - set(ordered)
        logger.warning("Cycle detected among %s — appending remaining", missing)
        ordered.extend(missing - set(ordered))
    return ordered


class ReadyQueue:
    """Hands out nodes once every node before them, among those to run, has finished.

    Finished means that it ran, failed or was skipped: a node with several nodes before
    it is only looked at when the outcome of all of them is known.
    """

    def __init__(self, dag: dict[str, set[str]], node_ids: list[str]):
        self._dag = dag
        self._waiting_for = dict.fromkeys(node_ids, 0)
        for node_id in node_ids:
            for child in dag[node_id]:
                if child in self._waiting_for:
                    self._waiting_for[child] += 1
        self._ready = [nid for nid in node_ids if not self._waiting_for[nid]]
        for node_id in self._ready:
            del self._waiting_for[node_id]

    def take(self, may_run: Callable[[str], bool] = lambda _: True) -> str | None:
        """The next ready node that ``may_run`` accepts; the others keep their place."""
        for node_id in self._ready:
            if may_run(node_id):
                self._ready.remove(node_id)
                return node_id
        return None

    def finish(self, node_id: str) -> None:
        """Make ready whatever was only waiting for this node."""
        for child in self._dag[node_id]:
            if child in self._waiting_for:
                self._waiting_for[child] -= 1
                if not self._waiting_for[child]:
                    del self._waiting_for[child]
                    self._ready.append(child)

    def unreached(self) -> list[str]:
        """Nodes still waiting. When all the others have finished: a cycle and what follows it."""
        return list(self._waiting_for)


# Part of every hash: raise it when nodes start giving other results for the same inputs.
# 2: networks moved from TensorFlow to PyTorch.
# 3: what loads a table keeps the names of its columns.
ENGINE_VERSION = 3


def compute_node_hash(
    node_name: str,
    params: dict,
    in_ports: dict,
    parent_hashes: dict[str, str],
    node_id: str | None = None,
    fingerprint: str = "",
) -> str:
    """Compute content-addressable hash for a node's execution inputs.

    Includes everything that affects output: node_name, params,
    topology (ports), and parent content hashes.  Changing any of these
    produces a different hash, invalidating the cache for this node and
    all its downstream dependents.

    ``node_id`` keeps two identical nodes apart (each owns its own artifact);
    ``fingerprint`` covers external inputs such as a dataset file's version.
    """
    parent_hash_list = []
    for parent_id in extract_node_ids(in_ports):
        if parent_id in parent_hashes:
            parent_hash_list.append(parent_hashes[parent_id])
    parent_hash_list.sort()

    content = {
        "engine": ENGINE_VERSION,
        "node_name": node_name,
        "params": params or {},
        "in_ports": in_ports or {},
        "parent_hashes": parent_hash_list,
        "node_id": node_id,
        "fingerprint": fingerprint,
    }
    content_json = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(content_json.encode("utf-8")).hexdigest()


__all__ = [
    "build_dag",
    "extract_node_ids",
    "find_downstream",
    "find_parents",
    "topological_sort",
    "ReadyQueue",
    "compute_node_hash",
]
