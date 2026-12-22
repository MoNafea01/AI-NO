from app.core.ports import ref_node_id

from ..repositories.execution import EnginePersistence
from .base_layer import BaseLayer
from .network import Layer, Network


class SequentialNet(BaseLayer):
    """Handles sequential model creation using port-based connections."""

    def __init__(
        self,
        name: str = None,
        path: str = None,
        cur_id=None,
        **kwargs,
    ):
        self._raw_name = name
        self._raw_path = path
        self._project_id = kwargs.get("project_id")
        self.cur_id = cur_id
        self.random_state = kwargs.pop("random_state", 42)
        self._err = None
        super().__init__(**kwargs)

    def execute(self):
        self.name, self.layer_path = self.load_args(self._raw_name, self._raw_path)

        in_ports = self.in_ports or {}
        layer_ref = in_ports.get("layer")
        if layer_ref:
            self.layer = ref_node_id(layer_ref)
        else:
            self.layer = None

        self.layers, self.layers_names, self.prev_node = self.get_layers(self._project_id)
        if self.layers == []:
            self._err = "No layers found in the model or there is an incorrect layer id."
        else:
            self._validate_network()
        return super().execute()

    def _validate_network(self):
        """Every part must be a layer, and the first one the Input layer."""
        for position, layer in enumerate(self.layers, start=1):
            if not isinstance(layer, Layer):
                self._err = (
                    f"Layer {position} of the network has no usable result. "
                    "Run the whole workflow again"
                )
                return
        if self.layers[0].kind != "Input":
            self._err = f"Network must start with an Input layer, got {self.layers[0].kind}"

    def get_layers(self, project_id):
        cur_id = self.layer
        if not self.layer:
            return [], [], None

        layers_ids = [cur_id]
        while True:
            success, cur_node = EnginePersistence.load_node_meta(cur_id, project_id=project_id)
            if not success:
                return [], [], None
            task = cur_node.get("task")
            if task != "nn":
                return [], [], None

            in_ports = cur_node.get("in_ports", {})
            layer_ref = in_ports.get("layer")
            if layer_ref:
                cur_id = ref_node_id(layer_ref)
            else:
                break
            layers_ids.append(cur_id)
        layers = [
            EnginePersistence.load_data(layer_id, project_id=project_id) for layer_id in layers_ids
        ][::-1]
        layers_names = [getattr(layer, "name", "") for layer in layers]
        return layers, layers_names, layers_ids[0]

    @property
    def layer_class(self):
        return Network

    @property
    def layer_name(self):
        return self.gen_name()

    def gen_name(self):
        return f"sequential_model_{self.cur_id}"

    def get_params(self):
        return {"random_state": self.random_state}

    def layer_params(self):
        return {"layers": self.layers, "seed": self.random_state}

    def payload_configs(self):
        return {
            "message": "Sequential model created",
            "node_name": "sequential_model",
            "node_type": "nn_model",
            "in_ports": self.in_ports,
            "out_ports": self.out_ports,
            "location_x": self.location_x,
            "location_y": self.location_y,
            "displayed_name": self.displayed_name,
        }
