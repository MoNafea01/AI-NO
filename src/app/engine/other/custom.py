import os

import joblib

from app.core.config import settings
from app.core.paths import safe_join
from app.core.utils import get_clean_file_name

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..connections import output_kind
from ..exceptions import DataLoadError, ValidationError
from ..repositories import saved
from ..repositories.execution import EnginePersistence, write_pickle
from ..utils import PayloadBuilder


class Joiner(BaseNode):
    """Joins two or four datasets using port-based connections."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def execute(self):
        in_ports = self.in_ports or {}
        refs = [in_ports.get(str(i)) or in_ports.get(f"data_{i}") for i in range(1, 5)]
        positions = [index for index, ref in enumerate(refs, start=1) if ref]
        selected = [refs[index - 1] for index in positions]
        self.data = [EnginePersistence.load_port(ref, self.project_id) for ref in selected]

        err = None
        if positions not in ([1, 2], [1, 2, 3, 4]):
            err = "Connect either two or four datasets to the Joiner."
        elif any(isinstance(item, str) or item is None for item in self.data):
            err = "Failed to load joined data. Please check the connected port refs."

        self.payload = self.join(err)
        return self.payload

    def join(self, err=None):
        if err:
            return err
        try:
            joined_data = tuple(self.data)
            payload = PayloadBuilder.build_payload(
                "joined_data",
                joined_data,
                "joiner",
                node_type="custom",
                task="join",
                node_id=self.node_id,
                project_id=self.project_id,
                in_ports=self.in_ports,
                out_ports=self.out_ports,
                displayed_name=self.displayed_name,
                location_x=self.location_x,
                location_y=self.location_y,
            )

            EnginePersistence.save_result(
                payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error joining data: {e}"


class Splitter(BaseNode):
    """Splits a two- or four-part joined value into individual outputs.

    Stores port-keyed results as ``0:0`` through ``0:3`` when available.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def execute(self):
        in_ports = self.in_ports or {}
        data_ref = in_ports.get("data")
        self.data = EnginePersistence.load_port(data_ref, self.project_id) if data_ref else None

        err = None
        if self.data is None:
            err = "Failed to load data. Please check the provided port ref."
        elif isinstance(self.data, str):
            err = "Failed to load data. Please check the provided ID."

        self.payload = self._build_payload(err)
        return self.payload

    def _build_payload(self, err=None):
        if err:
            return err
        try:
            if not isinstance(self.data, tuple | list) or len(self.data) not in (2, 4):
                return "Splitter needs a joined result containing either two or four datasets."
            port_data = {f"0:{index}": part for index, part in enumerate(self.data)}

            payload = PayloadBuilder.build_payload(
                "data",
                port_data,
                "splitter",
                node_type="custom",
                task="split",
                node_id=self.node_id,
                project_id=self.project_id,
                in_ports=self.in_ports,
                out_ports=self.out_ports,
                displayed_name=self.displayed_name,
                location_x=self.location_x,
                location_y=self.location_y,
            )

            EnginePersistence.save_result(
                payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error splitting data: {e}"

    def __str__(self):
        return f"data: {self.payload}"


class _SourceNode(BaseNode):
    """Base for nodes that save whatever node is connected to them, or load it back."""

    source_ports: tuple[str, ...] = ()
    reported_task = "custom"

    def _source_ref(self) -> str:
        for port in self.source_ports:
            if self.in_ports.get(port):
                return self.in_ports[port]
        raise ValidationError(["Nothing is connected to this node"])

    def _finish(self, message, data):
        payload = PayloadBuilder.build_payload(
            message,
            data,
            self.reported_task,
            node_type="custom",
            task=self.reported_task,
            node_id=self.node_id,
            project_id=self.project_id,
        )
        EnginePersistence.save_result(
            payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
        )
        payload.pop("node_data", None)
        self.payload = payload
        return payload


class NodeTemplateSaver(_SourceNode):
    """Saves the connected node as a reusable template of the project's owner."""

    source_ports = ("node", "data", "architecture")
    # Must differ from "save_template", which save_result stores under a fixed name.
    reported_task = "template_saver"

    def execute(self):
        from ..repositories.templates import save_template

        name = self.params.get("name")
        template_id = save_template(
            self.project_id, self._source_ref(), name, self.params.get("description", "")
        )
        return self._finish(f"Saved as template '{name}'", template_id)


def _on_this_computer(path: str) -> bool:
    """A full path chosen by the user of the local edition, whose computer this is.

    The server edition only ever uses paths inside the project's own directory.
    """
    if not settings.is_local:
        return False
    # Checked first: on Linux and macOS a Windows network address is not a full path.
    if path.startswith(("\\\\", "//")):
        # An imported project could name a file on someone else's server, and opening
        # a saved result runs the code in it.
        raise ValidationError(["Choose a folder on this computer, not a network address"])
    return os.path.isabs(path)


def _file_name(wanted: str, node: dict, saver_id: str) -> str:
    """What the user called it, or the node's name and an ending of this saver's own.

    Without that ending, two savers of one node ("X" and "y") would share a file.
    """
    name = get_clean_file_name(wanted.removesuffix(".pkl")).strip("._")[:120]
    if not name:
        title = str(node.get("displayed_name") or node["node_name"])
        name = f"{get_clean_file_name(title).strip('._')[:110]}_{saver_id[-6:]}"
    return f"{name}.pkl"


class NodeSaver(_SourceNode):
    """Saves a copy of the connected node's result, to be loaded again by a ``node_loader``.

    ``node_path`` is a folder: in the local edition any folder of the computer, otherwise
    (and by default) one inside the project's directory.  The output is the file's path,
    which is what a ``node_loader`` takes as ``node_path``: full on this computer, and
    relative to the project's directory otherwise.
    """

    source_ports = ("Node", "Data")
    reported_task = "node_saver"

    def execute(self):
        from ..repositories.templates import load_source

        node, data = load_source(self._source_ref(), self.project_id)
        folder = str(self.params.get("node_path") or "saved").strip()
        name = _file_name(str(self.params.get("file_name") or "").strip(), node, self.node_id)
        if _on_this_computer(folder):
            where = path = os.path.join(folder, name)
        else:
            base = os.path.join(SAVING_DIR, str(self.project_id))
            os.makedirs(base, exist_ok=True)
            path = safe_join(base, folder, name)
            where = os.path.relpath(path, os.path.realpath(base)).replace(os.sep, "/")
        write_pickle(data, path)
        saved.record(
            self.project_id,
            path=where,
            kind="model" if self.in_ports.get("Node") else "data",
            name=os.path.splitext(name)[0],
            node_name=node["node_name"],
            port_type=output_kind(
                self.project_id,
                node["node_name"],
                node["params"],
                self._source_ref().partition(":")[2],
            ),
        )
        return self._finish(f"Saved to {where}", where)


class NodeTemplateLoader(_SourceNode):
    """Loads a template (``template_id``) or a file saved in the project (``node_path``)."""

    reported_task = "node_loader"

    def execute(self):
        from ..repositories.templates import load_template

        template_id = self.params.get("template_id")
        node_path = self.params.get("node_path")
        if template_id:
            return self._finish("Template loaded", load_template(self.project_id, template_id))
        if not node_path:
            raise ValidationError(["Choose a template or a saved node first"])
        if _on_this_computer(str(node_path)):
            if not os.path.isfile(node_path):
                raise DataLoadError(f"File not found: {node_path}")
            # Opening a pickle runs the code in it: the user picked a file of their own.
            return self._finish(f"Loaded from {node_path}", joblib.load(node_path))
        path = safe_join(os.path.join(SAVING_DIR, str(self.project_id)), str(node_path))
        data = EnginePersistence._load_data_by_path(path, self.project_id)
        if data is None:
            raise DataLoadError(f"Saved node not found: {node_path}")
        return self._finish(f"Loaded from {node_path}", data)
