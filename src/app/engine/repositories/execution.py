"""EnginePersistence — sync persistence layer for engine execution.

Runs inside the Celery worker process. Handles .pkl file I/O and DB updates
during workflow execution. Replaces NodeSaver, NodeLoader, NodeDataExtractor
with static methods on a single class.

All methods are sync and use ``get_sync_session()`` from ``db.py``.
"""

import base64
import logging
import os
import uuid
from io import BytesIO

import joblib

from app.core.ids import new_id, parse_id
from app.core.paths import is_within, safe_join
from app.engine.cancellation import raise_if_run_over
from app.engine.configs.const_ import SAVING_DIR
from app.engine.configs.ports import Input, resolve_output
from app.engine.exceptions import DataLoadError
from app.engine.preview import build_preview
from app.engine.utils import NodeNameHandler

from .db import NodeModel, get_sync_session

logger = logging.getLogger(__name__)

OLD_NETWORK = (
    "This network was made by an older version of AI-NO, with TensorFlow. "
    "Run the whole workflow again to build it with PyTorch"
)


def _load_problem(error: Exception) -> str:
    missing = (getattr(error, "name", None) or "").split(".")[0]
    if missing in ("keras", "tensorflow"):
        return OLD_NETWORK
    return f"Error loading node data: {error}"


def write_pickle(data, path: str) -> None:
    """Write-then-rename, so a crash never leaves a half-written artifact."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # A short name: ids make artifact paths long, and Windows limits them to 260 characters.
    tmp_path = os.path.join(os.path.dirname(path), f".{uuid.uuid4().hex[:12]}.tmp")
    try:
        joblib.dump(data, tmp_path)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


class EnginePersistence:
    """Sync persistence for engine execution (Celery worker)."""

    # ── Save ──────────────────────────────────────────────────────────────

    @staticmethod
    def save_result(
        o_payload: dict, path: str = None, to_db: bool = True, to_path: bool = True
    ) -> dict:
        """Save a node payload to filesystem (.pkl) and database.

        Replaces ``NodeSaver.__call__()``.

        For a node that already exists only ``payload`` is written: its name,
        type, params, ports and position belong to the editor, and executing a
        node must never change them.

        :param o_payload: Full node payload dict (node_id, node_name, node_data, ...).
        :param path: Directory to save .pkl file to.
        :param to_db: Whether to upsert the DB record.
        :param to_path: Whether to write .pkl to disk.
        :returns: Result dict with saved metadata.
        """
        if not isinstance(o_payload, dict):
            raise ValueError("Payload must be a dictionary.")
        raise_if_run_over()
        payload = o_payload  # only read below, so no copy of (possibly large) node data

        message = payload.get("message", "Done")
        node_id = payload.get("node_id")
        node_name = payload.get("node_name")
        params = payload.get("params", {})
        node = payload.get("node_data")
        task = payload.get("task", "general")
        node_type = payload.get("node_type", "general")
        workflow_id = payload.get("workflow_id")
        component_id = payload.get("component_id")
        project_id = payload.get("project_id")
        location_x = payload.get("location_x", 0.0)
        location_y = payload.get("location_y", 0.0)
        in_ports = payload.get("in_ports") or {}
        out_ports = payload.get("out_ports") or {}
        displayed_name = payload.get("displayed_name", "default")

        # ── Save to file system ──
        save_path = None
        if path and to_path:
            file_name = (
                f"{node_name}.pkl" if task == "save_template" else f"{node_name}_{node_id}.pkl"
            )
            # Create the directory first: on Windows a path can resolve differently
            # before and after it exists, and parallel nodes share this one.
            os.makedirs(path, exist_ok=True)
            save_path = safe_join(path, file_name)
            write_pickle(node, save_path)

        if save_path:
            save_path = os.path.abspath(save_path)

        # ── Save to database ──
        if to_db and node_id and project_id:
            with get_sync_session() as session:
                existing = (
                    session.query(NodeModel).filter_by(id=node_id, project_id=project_id).first()
                )
                payload_content = {
                    "message": message,
                    "node_data": save_path,
                    "preview": build_preview(node) if save_path else [],
                }
                gui_meta = {
                    "location_x": location_x,
                    "location_y": location_y,
                    "displayed_name": displayed_name,
                }
                if existing:
                    existing.payload = payload_content
                else:
                    new_node = NodeModel(
                        id=node_id,
                        node_name=node_name,
                        payload=payload_content,
                        params=params,
                        task=task,
                        type=node_type,
                        project_id=project_id,
                        workflow_id=workflow_id,
                        component_id=component_id,
                        out_ports=out_ports,
                        in_ports=in_ports,
                        gui_meta=gui_meta,
                    )
                    session.add(new_node)
                session.commit()

        return {
            "message": f"Node {node_name} saved.",
            "node_id": node_id,
            "node_name": "node_saver",
            "node_data": save_path,
            "params": {},
            "task": "save",
            "node_type": "saver",
            "project_id": project_id,
            "component_id": component_id,
            "location_x": location_x,
            "location_y": location_y,
            "in_ports": in_ports,
            "out_ports": out_ports,
            "displayed_name": displayed_name,
        }

    # ── Load data (deserialized .pkl) ────────────────────────────────────

    @staticmethod
    def load_data(*args, project_id=None):
        """Load deserialized node data from one or more references.

        Replaces ``NodeDataExtractor()(*args, project_id=project_id)``.

        Accepts str (node_id), dict (with ``node_id`` key), or str (file path).
        Returns a single value if one arg, or a list if multiple args.
        """
        results = []
        for arg in args:
            if isinstance(arg, dict):
                node_id = arg.get("node_id")
                data = EnginePersistence._load_data_by_id(node_id, project_id)
                results.append(data if data is not None else "Node not found.")
            elif isinstance(arg, str):
                if parse_id(arg):
                    data = EnginePersistence._load_data_by_id(arg, project_id)
                else:
                    data = EnginePersistence._load_data_by_path(arg, project_id)
                results.append(data if data is not None else "Node not found.")
            else:
                results.append(arg)

        if len(results) == 1:
            return results[0]
        return results

    @staticmethod
    def _load_data_by_id(node_id: str, project_id: str = None):
        """Load deserialized .pkl data by node ID."""
        try:
            with get_sync_session() as session:
                entry = (
                    session.query(NodeModel).filter_by(id=node_id, project_id=project_id).first()
                )
                if not entry:
                    return None
                pld = entry.payload or {}
                node_path = pld.get("node_data")
                if node_path and os.path.exists(str(node_path)):
                    return joblib.load(node_path)
                return None
        except Exception:
            return None

    @staticmethod
    def _load_data_by_path(path: str, project_id: str = None):
        """Load deserialized .pkl data from a file path.

        Unpickling runs arbitrary code, so only files the engine itself wrote —
        those in this project's artifact directory — are ever opened.
        """
        try:
            if project_id is None or not is_within(
                os.path.join(SAVING_DIR, str(project_id)), str(path)
            ):
                logger.warning("Refused to load artifact outside project %s", project_id)
                return None
            if path and os.path.exists(str(path)):
                return joblib.load(path)
            return None
        except Exception:
            return None

    # ── Load node metadata (no .pkl) ─────────────────────────────────────

    @staticmethod
    def load_node_meta(node_id, project_id=None) -> tuple:
        """Load node metadata dict from DB (no .pkl deserialization).

        Replaces ``NodeLoader()(node_id, project_id=project_id)``.

        :returns: (True, payload_dict) or (False, error_message).
        """
        if not parse_id(node_id):
            return False, "node_id is not a valid id."

        try:
            with get_sync_session() as session:
                entry = (
                    session.query(NodeModel).filter_by(id=node_id, project_id=project_id).first()
                )
                if not entry:
                    return False, f"Node {node_id} not found in project {project_id}."

                gui = entry.gui_meta or {}
                pld = entry.payload or {}
                payload = {
                    "node_id": entry.id,
                    "node_name": entry.node_name,
                    "params": entry.params or {},
                    "task": entry.task or "general",
                    "node_type": entry.type or "general",
                    "project_id": entry.project_id,
                    "message": pld.get("message", ""),
                    "component_id": gui.get("component_id"),
                    "location_x": gui.get("location_x", 0.0),
                    "location_y": gui.get("location_y", 0.0),
                    "displayed_name": gui.get("displayed_name", ""),
                    "in_ports": entry.in_ports or {},
                    "out_ports": entry.out_ports or {},
                }
                return True, payload

        except Exception as e:
            return False, f"Error loading node: {e}"

    # ── Load node data (metadata + deserialized .pkl) ────────────────────

    @staticmethod
    def load_node_data(
        node_id=None,
        project_id=None,
        path=None,
        return_serialized=False,
        return_path=False,
    ) -> tuple:
        """Load full node payload: metadata from DB + deserialized .pkl.

        Replaces ``NodeLoader(from_db=True/False)(...)``.

        :returns: (True, payload_dict) or (False, error_message).
        """
        if not (node_id or path):
            return False, "Either (node_id and project_id) or path must be provided."

        try:
            # ── Load from path ──
            if path:
                try:
                    node_data = joblib.load(path)
                    node_name, nid = NodeNameHandler.handle_name(path)
                    payload = EnginePersistence._build_path_payload(
                        node_data, node_name, nid, project_id, path
                    )
                    return True, payload
                except Exception as e:
                    return False, f"Error loading node from path: {e}"

            # ── Load from database ──
            with get_sync_session() as session:
                entry = (
                    session.query(NodeModel).filter_by(id=node_id, project_id=project_id).first()
                )
                if not entry:
                    return False, f"Node {node_id} not found in project {project_id}."

                gui = entry.gui_meta or {}
                pld = entry.payload or {}
                node_path = pld.get("node_data")
                node_data = None
                try:
                    if node_path and os.path.exists(node_path):
                        node_data = joblib.load(node_path)
                except Exception as e:
                    return False, _load_problem(e)

                payload = {
                    "node_id": entry.id,
                    "node_name": entry.node_name,
                    "params": entry.params or {},
                    "task": entry.task or "general",
                    "node_type": entry.type or "general",
                    "project_id": entry.project_id,
                    "message": pld.get("message", ""),
                    "component_id": gui.get("component_id"),
                    "location_x": gui.get("location_x", 0.0),
                    "location_y": gui.get("location_y", 0.0),
                    "displayed_name": gui.get("displayed_name", ""),
                    "in_ports": entry.in_ports or {},
                    "out_ports": entry.out_ports or {},
                }

                if return_path:
                    node_data = node_path

                if return_serialized:
                    if node_path and os.path.exists(str(node_path)):
                        with open(node_path, "rb") as f:
                            raw = f.read()
                    else:
                        buf = BytesIO()
                        joblib.dump(node_data, buf)
                        buf.seek(0)
                        raw = buf.read()
                    node_data = base64.b64encode(raw).decode()

                payload["node_data"] = node_data
                return True, payload

        except Exception as e:
            return False, f"Error loading node: {e}"

    @staticmethod
    def _build_path_payload(node_data, name, node_id, project_id, path):
        """Build a payload dict when loading from a file path."""
        return {
            "message": f"Node Loaded: {name}",
            "node_name": "node_loader",
            "node_id": new_id(),
            "node_data": node_data,
            "params": {},
            "task": "load_node",
            "node_type": "loader",
            "project_id": project_id,
            "in_ports": {},
            "out_ports": {},
        }

    # ── Serialize for output ──────────────────────────────────────────────

    @staticmethod
    def load_serialized(payload: dict, project_id: str = None) -> str:
        """Re-serialize payload node_data to base64 string.

        Replaces ``NodeDataExtractor(return_serialized=True)(payload, ...)``.
        """
        if isinstance(payload, dict):
            node_data = payload.get("node_data")
        else:
            node_data = payload

        if node_data is None:
            return None

        buf = BytesIO()
        joblib.dump(node_data, buf)
        buf.seek(0)
        raw = buf.read()
        return base64.b64encode(raw).decode()

    # ── Port-based data loading ──────────────────────────────────────────

    @staticmethod
    def load_port(port_ref: str, project_id: str = None):
        """Load the output named by 'node_id:group_idx:port_idx'.

        Returns an error message (``str``) if it cannot be loaded.
        """
        if not port_ref:
            return None
        try:
            return EnginePersistence.load_output(port_ref, project_id)
        except DataLoadError as e:
            return f"Failed to load port {port_ref}: {e}"

    @staticmethod
    def load_output(port_ref: str, project_id: str = None):
        """Like :meth:`load_port`, but raises ``DataLoadError``.

        ``"node_id"`` alone returns the node's whole result.  An output the node
        does not have is an error, never a stand-in: handing over something else
        would silently produce wrong results downstream.
        """
        node_id, _, port = str(port_ref).partition(":")
        success, node = EnginePersistence.load_node_data(node_id=node_id, project_id=project_id)
        if not success:
            raise DataLoadError(str(node))
        data = node["node_data"]
        if not port or data is None:
            return data

        keyed = isinstance(data, dict) and "0:0" in data
        if keyed and port in data:
            return data[port]
        source = resolve_output(node["node_type"], port)
        if isinstance(source, Input):
            upstream = node["in_ports"].get(source.name)
            if not upstream:
                raise DataLoadError(f"input '{source.name}' is not connected")
            return EnginePersistence.load_output(upstream, project_id)
        if source is None or (keyed and not all(k in data for k in source.keys)):
            raise DataLoadError(f"{node['node_name']} has no output {port}")
        if not keyed:
            return data
        values = tuple(data[k] for k in source.keys)
        return values if len(values) > 1 else values[0]

    # ── Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def delete_node_files(node_id: str, project_id: str = None):
        """Delete .pkl files for a node."""
        try:
            with get_sync_session() as session:
                node = session.query(NodeModel).filter_by(id=node_id, project_id=project_id).first()
                if node:
                    pld = node.payload or {}
                    node_path = pld.get("node_data")
                    if node_path and os.path.exists(node_path):
                        os.remove(node_path)
        except Exception:
            logger.exception("Failed to delete .pkl files for node %s", node_id)

    # ── Execution Cache ──────────────────────────────────────────────────

    @staticmethod
    def cache_lookup(project_id: str, node_hash: str) -> dict | None:
        """Look up cached result by project + hash. Returns result dict or None."""
        from app.db.sql.repositories.execution_cache import ExecutionCacheRepository

        return ExecutionCacheRepository.sync_lookup(project_id, node_hash)

    @staticmethod
    def cache_store(
        project_id: str,
        node_id: str,
        node_hash: str,
        result: dict,
        workflow_id: str = None,
    ):
        """Store or update a cache entry."""
        from app.db.sql.repositories.execution_cache import ExecutionCacheRepository

        ExecutionCacheRepository.sync_store(project_id, node_id, node_hash, result, workflow_id)

    @staticmethod
    def cache_evict_lru(project_id: str, node_id: str, keep: int = 10):
        """Keep only the most recent ``keep`` cache entries per (project_id, node_id)."""
        from app.db.sql.repositories.execution_cache import ExecutionCacheRepository

        ExecutionCacheRepository.sync_evict_lru(project_id, node_id, keep)

    @staticmethod
    def cache_invalidate_workflow(workflow_id: str) -> int:
        """Delete all cache entries for a workflow. Returns count deleted."""
        from app.db.sql.repositories.execution_cache import ExecutionCacheRepository

        return ExecutionCacheRepository.sync_invalidate_workflow(workflow_id)
