from app.core.ids import new_id
from app.core.lazy import lazy

np, sklearn_utils = lazy("numpy"), lazy("sklearn.utils")
sklearn_exceptions = lazy("sklearn.exceptions")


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


def as_table(reader, data):
    """The data as ``reader`` takes it: most of scikit-learn wants even one column as a table."""
    data = as_rows(data)
    single = isinstance(data, np.ndarray) and data.ndim == 1
    wants_table = (
        hasattr(reader, "__sklearn_tags__")
        and sklearn_utils.get_tags(reader).input_tags.two_d_array
    )
    return data.reshape(-1, 1) if single and wants_table else data


def model_input(model, data):
    """The data in the form ``model`` reads; only networks take images as they are."""
    if not hasattr(model, "layers"):
        return as_table(model, data)
    if model.training is None:  # a file does not say so before it is opened
        raise sklearn_exceptions.NotFittedError(
            "This network is not trained yet. Train it with a Network Fitter first"
        )
    return data


def why_not(doing: str, used, error: Exception) -> str:
    """Why ``used``, a model or a preprocessor, could not be used."""
    if not isinstance(error, sklearn_exceptions.NotFittedError):
        return f"Error {doing}: {error}"
    if hasattr(used, "layers"):
        return str(error)
    if hasattr(used, "transform") and not hasattr(used, "predict"):
        return "This preprocessor is not fitted yet. Fit it with a Preprocessor Fitter first"
    return "This model is not trained yet. Train it with a Model Fitter first"
