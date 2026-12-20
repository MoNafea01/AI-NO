import os

from app.core.paths import safe_join

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..exceptions import DataLoadError, ValidationError
from ..repositories.execution import EnginePersistence, write_pickle
from ..utils import PayloadBuilder


class Joiner(BaseNode):
    """Joins two datasets using port-based connections."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def execute(self):
        in_ports = self.in_ports or {}
        ref_1 = in_ports.get("1") or in_ports.get("data_1")
        ref_2 = in_ports.get("2") or in_ports.get("data_2")

        self.data_1 = EnginePersistence.load_port(ref_1, self.project_id) if ref_1 else None
        self.data_2 = EnginePersistence.load_port(ref_2, self.project_id) if ref_2 else None

        err = None
        if self.data_1 is None or self.data_2 is None:
            err = "Failed to load data. Please check the provided port refs."
        elif any(isinstance(i, str) for i in [self.data_1, self.data_2]):
            err = "Failed to load Nodes (data_1, data_2) at least one of them."

        self.payload = self.join(err)
        return self.payload

    def join(self, err=None):
        if err:
            return err
        try:
            joined_data = (self.data_1, self.data_2)
            payload = PayloadBuilder.build_payload(
                "joined_data",
                joined_data,
                "joiner",
                node_type="custom",
                task="join",
                node_id=self.node_id,
                project_id=self.project_id,
                component_id=self.component_id,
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
    """Splits data into two parts.

    Stores port-keyed results: {"0:0": part1, "0:1": part2}.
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
            out1, out2 = self.data

            port_data = {"0:0": out1, "0:1": out2}

            payload = PayloadBuilder.build_payload(
                "data",
                port_data,
                "splitter",
                node_type="custom",
                task="split",
                node_id=self.node_id,
                project_id=self.project_id,
                component_id=self.component_id,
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


class NodeSaver(_SourceNode):
    """Saves a copy of the connected node's result inside the project's directory.

    The output is the file's path relative to that directory, which is what a
    ``node_loader`` takes as ``node_path``.
    """

    source_ports = ("Node", "Data")
    reported_task = "node_saver"

    def execute(self):
        from ..repositories.templates import load_source

        node, data = load_source(self._source_ref(), self.project_id)
        base = os.path.join(SAVING_DIR, str(self.project_id))
        os.makedirs(base, exist_ok=True)
        folder = str(self.params.get("node_path") or "saved")
        path = safe_join(base, folder, f"{node['node_name']}_{self.node_id}.pkl")
        write_pickle(data, path)
        relative = os.path.relpath(path, os.path.realpath(base)).replace(os.sep, "/")
        return self._finish(f"Saved to {relative}", relative)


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
        path = safe_join(os.path.join(SAVING_DIR, str(self.project_id)), str(node_path))
        data = EnginePersistence._load_data_by_path(path, self.project_id)
        if data is None:
            raise DataLoadError(f"Saved node not found: {node_path}")
        return self._finish(f"Loaded from {node_path}", data)
