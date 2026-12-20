from app.core.ids import new_id


class NodeNameHandler:
    """Handles naming and ID extraction from paths."""

    @staticmethod
    def handle_name(path=None):
        """Split ``<name>_<id>.<extension>`` into its name and id."""
        if not path:
            raise ValueError("Path must be provided.")
        name, _, node_id = path.split("/")[-1].split("\\")[-1].split(".")[0].rpartition("_")
        return (name, node_id) if name else (node_id, "")


class PayloadBuilder:
    """Constructs payloads for saving and response."""

    @staticmethod
    def build_payload(message, node_data, node_name, **kwargs):
        payload = {
            "message": message,
            "node_id": new_id(),
            "node_name": node_name,
            "node_data": node_data,
            "task": "custom",
        }
        payload.update(kwargs)
        return payload


def as_rows(data):
    """Flatten each row of images and the like: scikit-learn only reads tables."""
    return data.reshape(len(data), -1) if getattr(data, "ndim", 0) > 2 else data


def model_input(model, data):
    """The data in the form ``model`` reads; only networks take images as they are."""
    return data if hasattr(model, "layers") else as_rows(data)
