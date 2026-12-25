"""Executes one workflow run from start to finish.

Called by the Celery task (server edition) and by the local worker process.
Runs the DAG defined by the workflow's nodes. A node starts as soon as every node
feeding it has finished, whatever the rest of the workflow is doing, so separate
flows and branches never wait for each other. ``MAX_NODES`` run at the same time.

Uses **hash-based execution caching** — if a node's inputs haven't changed
since the execution that produced its current artifact, it is not re-executed.

A node only runs once every node feeding it has completed; otherwise it is
marked ``skipped``, so a failure never leads to results built on old artifacts.

Node and run status is written to the DB via repository sync methods.
"""

import logging
import os
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

from app.core import catalog
from app.core.config import settings
from app.core.ports import without_subflow_ports
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.workflow import WorkflowRunRepository, WorkflowStepRepository
from app.engine.cancellation import RunCancelled, enter_run, raise_if_cancelled, raise_if_run_over
from app.engine.compute import device_of, use_device
from app.engine.connections import missing_inputs, wrong_inputs
from app.engine.dag import (
    ReadyQueue,
    build_dag,
    compute_node_hash,
    find_downstream,
    find_parents,
    result_is_lost,
)
from app.engine.outcome import outcome
from app.engine.recompute import execution_inputs, file_fingerprint, recompute_reason
from app.engine.repositories.execution import EnginePersistence

logger = logging.getLogger(__name__)

# These exist for their side effect, so an unchanged input is no reason to skip them.
_UNCACHED_TYPES = {"save_node"}

# How many nodes run at the same time. Each holds its own copy of its data in memory, and
# many models use several cores by themselves.
MAX_NODES = min(4, os.cpu_count() or 1)

# Only one node of these types runs at a time. Dropout draws from PyTorch's global random
# numbers, so two networks training together would change each other's results, and they
# would have to share the memory of one GPU.
_ONE_AT_A_TIME = {"fit_net"}


def _listed(names: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def run_workflow_job(
    run_id: str, project_id: str, workflow_id: str, changed_node_ids: list[str]
) -> dict:
    """Execute the nodes of a workflow, each as soon as its inputs are ready.

    * Empty *changed_node_ids* → runs every node that has not completed
      (pending, failed or skipped) plus its downstream dependents.
    * A completed node whose result file is gone runs again when this run needs it.
    * Specific IDs → runs those nodes + downstream dependents, and first whatever
      they need that has not completed.  Other nodes that use what ran go back to
      ``"pending"``: their results are out of date.

    Nodes run in the threads of a ``ThreadPoolExecutor``, at most ``MAX_NODES`` at a
    time.  Each thread creates its own sync DB session.  Nodes connected in a circle
    never become ready: they are ``skipped`` once nothing else is left to run.

    Node status is set to ``running`` / ``completed`` / ``failed`` / ``skipped``
    in real time.  Cancelling the run stops it before the next node (or training
    batch); nodes that did not finish go back to ``pending``.
    Hash-based caching skips nodes whose inputs haven't changed.

    The process is killed at ``RUN_TIME_LIMIT`` without a chance to
    record anything, so the run fails itself shortly before that.

    Raises if the run itself broke (it is then marked ``failed``); a failing node
    only affects the nodes after it.
    """
    # Taken first: the clock is already running during the slow import below.
    limit = settings.RUN_TIME_LIMIT
    deadline = time.monotonic() + limit - min(30, limit * 0.1)

    from app.services.node_service import NODE_CLASS_REGISTRY

    try:
        use_device(device_of(project_id))
        # ── Sequential setup ──────────────────────────────────────────
        if not WorkflowRunRepository.sync_start(run_id):
            WorkflowRunRepository.sync_finish(run_id, "cancelled")  # settle "cancelling"
            logger.info("Workflow run %s was cancelled or already finished", run_id)
            return {"status": "not_started", "run_id": run_id}

        nodes = NodeRepository.sync_get_by_workflow(project_id, workflow_id)
        # What was added since the run was asked for waits for the next one.
        included = WorkflowRunRepository.sync_node_ids(run_id)
        nodes = [n for n in nodes if n.id in included]
        # A subflow stands for the nodes in it, and is not run itself.
        frames = {n.id for n in nodes if n.node_name == catalog.SUBFLOW_FRAME}
        nodes = [n for n in nodes if n.id not in frames]
        if changed_node_ids:
            chosen = frames.intersection(changed_node_ids)
            changed_node_ids = [i for i in changed_node_ids if i not in frames]
            changed_node_ids += [n.id for n in nodes if n.parent_id in chosen]

        dag = build_dag(nodes)
        node_map = {n.id: n for n in nodes}

        names = {n.id: _title(n) for n in nodes}
        # A result depends on what arrives, not on a subflow's inputs and outputs on the way, so it
        # also stays when nodes are made into a subflow.
        subflow_ports = {
            n.id: n for n in nodes if n.node_name in (catalog.SUBFLOW_INPUT, catalog.SUBFLOW_OUTPUT)
        }

        parents = find_parents(dag)
        needed = set(node_map)
        if changed_node_ids:
            needed &= find_downstream(parents, find_downstream(dag, changed_node_ids))
        unfinished = {
            n.id for n in nodes if n.id in needed and (n.status != "completed" or result_is_lost(n))
        }
        outdated = find_downstream(dag, {*changed_node_ids, *unfinished}) & node_map.keys()
        NodeRepository.sync_reset_status_batch(outdated)
        subset = outdated & needed
        WorkflowRunRepository.sync_set_to_run(run_id, len(subset))

        # ── Parallel execution ────────────────────────────────────────
        error_count = 0
        cancelled = False
        # Nodes outside the subset keep their earlier outcome and artifact.
        completed = {n.id for n in nodes if n.id not in subset and n.status == "completed"}
        parent_hashes: dict[str, str] = {
            nid: (node_map[nid].payload or {}).get("exec_hash", "") for nid in completed
        }

        def refusal(node) -> tuple[str, str] | None:
            """The status and reason of a node that cannot run."""
            blockers = sorted(parents[node.id] - completed)
            if blockers:
                waiting = ", ".join(names[b] for b in blockers)
                return "skipped", f"Skipped: upstream did not complete: {waiting}"
            if node.type not in NODE_CLASS_REGISTRY:
                return "failed", f"Unknown node '{node.node_name}'"
            missing = missing_inputs(node.node_name, node.in_ports, node.params)
            if missing:
                # An input of a subflow goes by the name on its card.
                if node.parent_id and node.node_name == catalog.SUBFLOW_INPUT:
                    missing = [_title(node)]
                return "failed", f"Connect {_listed(missing)} before running it"
            wrong = wrong_inputs(node, node_map, project_id)
            return ("failed", wrong) if wrong else None

        def start(node) -> Future:
            arriving = without_subflow_ports(node.in_ports, subflow_ports)
            fingerprint = file_fingerprint(project_id, node.params or {})
            return executor.submit(
                _execute_node,
                node_id=node.id,
                node_type=node.type,
                node_name=node.node_name,
                params=dict(node.params or {}),
                project_id=project_id,
                workflow_id=workflow_id,
                in_ports=node.in_ports or {},
                run_id=run_id,
                payload=node.payload or {},
                node_hash=compute_node_hash(
                    node_name=node.node_name,
                    params=node.params or {},
                    in_ports=arriving,
                    parent_hashes=parent_hashes,
                    node_id=node.id,
                    fingerprint=fingerprint,
                ),
                inputs=execution_inputs(node, arriving, parent_hashes, fingerprint),
                parent_names=names,
            )

        queue = ReadyQueue(dag, [n.id for n in nodes if n.id in subset])
        running: dict[Future, str] = {}

        with ThreadPoolExecutor(max_workers=MAX_NODES) as executor:
            while True:
                while not cancelled and len(running) < MAX_NODES:
                    busy = {node_map[nid].type for nid in running.values()} & _ONE_AT_A_TIME
                    node_id = queue.take(lambda nid: node_map[nid].type not in busy)
                    if node_id is None:
                        break
                    if time.monotonic() >= deadline:
                        return _time_out(run_id, limit, list(running.values()))
                    if WorkflowRunRepository.sync_is_cancelled(run_id):
                        cancelled = True
                        break
                    node = node_map[node_id]
                    refused = refusal(node)
                    if refused:
                        _record_not_run(run_id, node, *refused)
                        error_count += 1
                        queue.finish(node_id)
                    else:
                        running[start(node)] = node_id

                if not running:
                    break
                done, _ = wait(
                    running,
                    timeout=max(0, deadline - time.monotonic()),
                    return_when=FIRST_COMPLETED,
                )
                if not done:
                    # Recorded here, before leaving the block waits for the threads.
                    return _time_out(run_id, limit, list(running.values()))
                for future in done:
                    node_id = running.pop(future)
                    try:
                        success, node_hash = future.result()
                    except RunCancelled:
                        cancelled = True
                        continue
                    except Exception:
                        logger.exception("Thread failed for node %s", node_id)
                        success = False
                    if success:
                        completed.add(node_id)
                        parent_hashes[node_id] = node_hash
                    else:
                        error_count += 1
                    queue.finish(node_id)

        # What is left depends on itself.
        for node_id in [] if cancelled else queue.unreached():
            node = node_map[node_id]
            _record_not_run(run_id, node, *refusal(node))
            error_count += 1

        # ── Sequential finalization ───────────────────────────────────
        final_status = "completed" if error_count == 0 else "completed_with_errors"
        ran = completed & subset
        made = outcome(
            [n for n in NodeRepository.sync_get_by_workflow(project_id, workflow_id) if n.id in ran]
        )
        final_status = WorkflowRunRepository.sync_finish(
            run_id, "cancelled" if cancelled else final_status, result={"scores": made}
        )

        logger.info("Workflow run %s — %s (%d errors)", run_id, final_status, error_count)
        return {"status": final_status, "run_id": run_id}

    except Exception as exc:
        logger.exception("Workflow run %s failed entirely", run_id)
        if WorkflowRunRepository.sync_finish(run_id, "failed", error=str(exc)) == "cancelled":
            return {"status": "cancelled", "run_id": run_id}
        raise


def _time_out(run_id: str, limit: int, unfinished: list[str]) -> dict:
    """Fail a run that is about to hit the task time limit."""
    reason = f"The run exceeded the time limit of {limit} seconds"
    status = WorkflowRunRepository.sync_finish(run_id, "failed", error=reason)
    if status == "failed":
        for node_id in unfinished:
            WorkflowStepRepository.sync_update(run_id, node_id, "failed", error=reason)
            NodeRepository.sync_set_status(node_id, "failed")
    logger.warning("Workflow run %s — %s", run_id, reason)
    return {"status": status, "run_id": run_id}


def _title(node) -> str:
    return catalog.title(node.node_name, (node.gui_meta or {}).get("displayed_name"))


def _record_not_run(run_id: str, node, status: str, reason: str) -> None:
    """Record a step for a node that was never executed in this run."""
    WorkflowStepRepository.sync_create(run_id, node.id, node.type)
    WorkflowStepRepository.sync_update(run_id, node.id, status, error=reason)
    NodeRepository.sync_set_status(node.id, status)


# ── Per-node execution (runs inside a thread) ─────────────────────────────


def _execute_node(
    *,
    node_id: str,
    node_type: str,
    node_name: str,
    params: dict,
    project_id: str,
    workflow_id: str,
    in_ports: dict,
    run_id: str,
    payload: dict,
    node_hash: str,
    inputs: dict,
    parent_names: dict[str, str],
) -> tuple[bool, str]:
    """Execute a single node in its own thread + session.

    Returns (success, hash) where *hash* is the content-addressable hash
    used for cache lookups (or the cached hash on hit).
    """
    from app.services.node_service import NodeService

    enter_run(run_id, node_id)
    raise_if_cancelled()

    # ── Cache lookup ────────────────────────────────────────────────
    # Only valid while the artifact on disk is the one this hash produced: every
    # execution of a node overwrites the same file.
    artifact = payload.get("node_data")
    artifact_is_current = (
        node_type not in _UNCACHED_TYPES
        and payload.get("exec_hash") == node_hash
        and artifact
        and os.path.exists(artifact)
    )
    cached = EnginePersistence.cache_lookup(project_id, node_hash) if artifact_is_current else None
    if cached is not None:
        NodeRepository.sync_set_status(node_id, "completed")
        WorkflowStepRepository.sync_create(run_id, node_id, node_type)
        # ``reused`` tells the UI that this step took the result of an earlier run.
        WorkflowStepRepository.sync_update(
            run_id, node_id, "completed", result={**cached, "reused": True}
        )
        return True, node_hash

    # ── Fresh execution ─────────────────────────────────────────────
    reason = recompute_reason(payload, inputs, parent_names, always=node_type in _UNCACHED_TYPES)
    NodeRepository.sync_set_exec_hash(node_id, None)
    NodeRepository.sync_set_status(node_id, "running")
    WorkflowStepRepository.sync_create(run_id, node_id, node_type, starts=True)
    started = time.monotonic()

    data = dict(params)
    data.update(
        project_id=project_id,
        workflow_id=workflow_id,
        node_id=node_id,
        node_name=node_name,
        in_ports=in_ports,
    )

    try:
        result = NodeService.execute_node(node_type, data)
        raise_if_run_over()
        success = bool(result and not result.get("error"))
        step_status = "completed" if success else "failed"
    except RunCancelled:
        # Once the run is over, its nodes may already belong to a newer run.
        if WorkflowRunRepository.sync_get_status(run_id) == "cancelling":
            WorkflowStepRepository.sync_update(run_id, node_id, "cancelled")
            NodeRepository.sync_set_status(node_id, "pending")
        raise
    except Exception as e:
        result = {"message": f"Error: {e}", "error": True}
        success = False
        step_status = "failed"

    # ── Store in cache on success ───────────────────────────────────
    if success:
        NodeRepository.sync_set_exec_hash(
            node_id, node_hash, inputs, seconds=round(time.monotonic() - started, 2)
        )
        EnginePersistence.cache_store(
            project_id=project_id,
            node_id=node_id,
            node_hash=node_hash,
            result=result,
            workflow_id=workflow_id,
        )
        EnginePersistence.cache_evict_lru(project_id, node_id, keep=10)

    # ── Update DB status ────────────────────────────────────────────
    WorkflowStepRepository.sync_update(
        run_id,
        node_id,
        step_status,
        error=(result or {}).get("message") if not success else None,
        # Added after caching: it is about this run, not about the result.
        result={**(result or {}), "reason": reason} if reason else result,
    )
    NodeRepository.sync_set_status(node_id, step_status)

    return success, node_hash
