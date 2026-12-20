"""Pure helper functions for DAG-based workflow execution.

These are shared between the async ``WorkflowExecutor`` and the Celery task.
No database access — pure data transformations only.
"""

import hashlib
import json
import logging
from collections import deque

from app.core.ports import ref_node_id

logger = logging.getLogger(__name__)


def extract_node_ids(ports) -> list[str]:
    """Extract the node ids a node's ports refer to."""
    return [ref_node_id(ref) for ref in (ports or {}).values()]


def build_dag(nodes: list) -> dict[str, set[str]]:
    """Map each node id to its children, reading edges from both ends.

    An edge counts if either the source lists it in ``out_ports`` or the target
    lists it in ``in_ports``, since ``in_ports`` is what execution actually reads.
    """
    existing = {n.id for n in nodes}
    dag: dict[str, set[str]] = {n.id: set() for n in nodes}
    for n in nodes:
        for child_id in extract_node_ids(n.out_ports):
            if child_id in existing and child_id != n.id:
                dag[n.id].add(child_id)
        for parent_id in extract_node_ids(n.in_ports):
            if parent_id in existing and parent_id != n.id:
                dag[parent_id].add(n.id)
    return dag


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


def topological_levels(dag: dict[str, set[str]], subset: set[str]) -> list[list[str]]:
    """Return nodes grouped by topological depth for parallel execution.

    Each inner list is a "rank level" — all nodes whose predecessors have
    already completed.  Nodes within the same level can run concurrently.
    """
    in_degree: dict[str, int] = {nid: 0 for nid in subset}
    for src in subset:
        for dst in dag.get(src, set()):
            if dst in subset:
                in_degree[dst] += 1

    levels: list[list[str]] = []
    current = [nid for nid, deg in in_degree.items() if deg == 0]

    while current:
        levels.append(current)
        next_level = []
        for nid in current:
            for dst in dag.get(nid, set()):
                if dst in subset:
                    in_degree[dst] -= 1
                    if in_degree[dst] == 0:
                        next_level.append(dst)
        current = next_level

    remaining = [nid for nid in subset if in_degree.get(nid, 0) > 0]
    if remaining:
        logger.warning("Cycle detected among %s — executing as final level", remaining)
        levels.append(remaining)

    return levels


# Part of every hash: raise it when nodes start giving other results for the same inputs.
# 2: networks moved from TensorFlow to PyTorch.
_ENGINE_VERSION = 2


def compute_node_hash(
    node_name: str,
    params: dict,
    out_ports: dict,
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
        "engine": _ENGINE_VERSION,
        "node_name": node_name,
        "params": params or {},
        "out_ports": out_ports or {},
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
    "topological_levels",
    "compute_node_hash",
]
