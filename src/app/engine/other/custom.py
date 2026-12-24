import os

from app.core import catalog
from app.core.config import settings
from app.core.paths import safe_join
from app.core.utils import get_clean_file_name

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..exceptions import DataLoadError, SavedNodeError, ValidationError
from ..repositories import formats, saved
from ..repositories.execution import EnginePersistence
from ..utils import PayloadBuilder


class Joiner(BaseNode):
    """Joins two or four datasets using port-based connections."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def execute(self):
        in_ports = self.in_ports or {}
        refs = [in_ports.get(str(i)) for i in range(1, 5)]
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

    def _finish(self, message, data, columns=None):
        payload = PayloadBuilder.build_payload(
            message,
            data,
            self.reported_task,
            node_type="custom",
            task=self.reported_task,
            node_id=self.node_id,
            project_id=self.project_id,
            columns=columns,
        )
        EnginePersistence.save_result(
            payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
        )
        payload.pop("node_data", None)
        self.payload = payload
        return payload


class SubflowPort(_SourceNode):
    """An input or output of a subflow: it hands over what is connected to it."""

    source_ports = ("Value",)
    reported_task = "subflow_port"

    def execute(self):
        data = EnginePersistence.load_output(self._source_ref(), self.project_id)
        return self._finish("Passed on", data)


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


def _file_name(wanted: str, node: dict, saver_id: str, format: str) -> str:
    """What the user called it, or the node's name and an ending of this saver's own.

    Without that ending, two savers of one node ("X" and "y") would share a file.
    """
    if formats.extension(wanted):  # the kind of result decides it
        wanted = os.path.splitext(wanted)[0]
    name = get_clean_file_name(wanted).strip("._")[:120]
    if not name:
        title = str(node.get("displayed_name") or node["node_name"])
        name = f"{get_clean_file_name(title).strip('._')[:110]}_{saver_id[-6:]}"
    return f"{name}.{format}"


class NodeSaver(_SourceNode):
    """Saves a copy of the connected node's result, to be loaded again by a ``node_loader``.

    ``level`` says where it can be seen, see ``repositories/saved.py``.  ``node_path`` is a
    folder: in the local edition any folder of the computer.  Otherwise the result is kept
    with ours, and the folder is only a part of its name.  The output is that path.
    """

    source_ports = ("Node", "Data")
    reported_task = "node_saver"

    def execute(self):
        source = saved.load_source(self._source_ref(), self.project_id)
        folder = str(self.params.get("node_path") or "saved").strip()
        wanted = str(self.params.get("file_name") or "").strip()
        name = _file_name(wanted, source[0], self.node_id, formats.format_of(source[1]))
        if _on_this_computer(folder):
            where = os.path.join(folder, name)
        else:
            base = os.path.join(SAVING_DIR, str(self.project_id))
            os.makedirs(base, exist_ok=True)
            path = safe_join(base, folder, name)
            where = os.path.relpath(path, os.path.realpath(base)).replace(os.sep, "/")
        title = os.path.splitext(name)[0]
        saved.save(
            self.project_id,
            self._source_ref(),
            title,
            level=str(self.params.get("level") or "workflow"),
            workflow_id=self.workflow_id,
            path=where,
            saver_id=self.node_id,
            source=source,
        )
        return self._finish(
            f"Saved to {where}" if saved.is_outside(where) else f"Saved as {title}", where
        )


class NodeLoader(_SourceNode):
    """Loads a saved result (``saved_id``) or a saved file (``node_path``)."""

    reported_task = "node_loader"

    def execute(self):
        node_path = str(self.params.get("node_path") or "")
        wanted = self.params.get("saved_id")
        if not wanted and not node_path:
            raise ValidationError(["Choose a saved result first"])
        row = saved.find(self.project_id, self.params)
        if wanted and row is None:
            raise SavedNodeError("The saved result was deleted. Choose another one")
        path = str(row.path or "") if row else node_path
        name = row.name if row else node_path
        if not _on_this_computer(path):
            if os.path.isabs(path):
                raise ValidationError(["This file is on another computer"])
            if row is None:
                safe_join(os.path.join(SAVING_DIR, str(self.project_id)), path)  # or it raises
        # Opening a joblib file runs the code in it: ours, or a file the user picked.
        file = saved.file_for(self.project_id, self.params)
        if not file or not os.path.isfile(file):
            raise DataLoadError(f"The file of {name} is missing")
        if formats.is_zip(file) or self.params.get("outputs"):
            return self._finish(f"Loaded {name}", *self._outputs(name, file))
        data, columns = formats.read_file(file)
        columns = (row and row.columns) or columns
        return self._finish(f"Loaded {name}", data, {"node": columns, "data": columns})

    def _outputs(self, name: str, file: str) -> tuple[dict, dict]:
        """The outputs of a node that were saved together, and the names of their columns."""
        shown = catalog.loaded_outputs(self.reported_task, self.params)
        found = {p["key"]: p for p in formats.read_outputs(file)} if formats.is_zip(file) else {}
        gone = [p["name"].replace("_", " ") for p in shown if p["key"] not in found]
        if gone or not shown:
            what = f" It no longer has {', '.join(gone)}." if gone else ""
            raise ValidationError(
                [f"The outputs of {name} are not those of this node.{what} Choose it again here"]
            )
        data = {f"0:{i}": found[p["key"]]["value"] for i, p in enumerate(shown)}
        return data, {p["key"]: found[p["key"]]["columns"] for p in shown}
