"""Opens the models that a user's computer sent: ``python -m server.opening <folder>``.

Nothing in them is trusted. No code in a skops file runs, but parts of scikit-learn follow the numbers in a model
without checking them, and a wrong one reads or writes memory it should not. So this checks them, and is a
process of its own, which can crash without the server. What it found good it writes again as AI-NO keeps it.

The folder has ``flow.json`` (see ``app/services/inference/sending.py``) and the files it names.
``result.json`` then has ``error``, a text for the user or null.
"""

import json
import logging
import math
import os
import sys
import zipfile

import numpy as np

from app.engine.configs.defaults import MODELS, PREPROCESSORS

logger = logging.getLogger(__name__)

RESULT = "result.json"
MOST = 1024**3  # bytes of a model when it is unpacked
_MOST_MEMORY = 6 * 1024**3
_MOST_VALUES = 10**8  # that one row can have inside a network

_WHOLE = {known["node"] for known in (*MODELS.values(), *PREPROCESSORS.values())}
_INSIDE = {"DecisionTreeClassifier", "DecisionTreeRegressor", "DummyClassifier", "DummyRegressor"}
_INSIDE |= {"LabelBinarizer"}
_TRUSTED = {"sklearn.tree._tree.Tree", "numpy.dtype"}
_TRUSTED |= {"scipy.sparse._csr.csr_matrix", "scipy.sparse._csr.csr_array"}
_HELPERS = ("sklearn._loss.", "_loss.", "sklearn.linear_model._sgd_fast.", "numpy.dtypes.")
_NEIGHBORS = ("KNeighborsClassifier", "KNeighborsRegressor")


class RefusedError(Exception):
    """Why it is not opened, for the user."""


def _need(right, what: str) -> None:
    if not right:
        raise RefusedError(f"it is damaged ({what})")


# ── What scikit-learn does not check ──


def _check_tree(model, tree) -> None:
    from sklearn.base import is_classifier

    nodes, count = tree.__getstate__()["nodes"], tree.node_count
    _need(count >= 1 and len(nodes) == count, "nodes of a tree")
    left, right, feature = nodes["left_child"], nodes["right_child"], nodes["feature"]
    here, is_leaf = np.arange(count), left == -1
    # Children come after their parent, so following them ends.
    inside = (left > here) & (left < count) & (right > here) & (right < count)
    _need(np.all(is_leaf | inside), "children in a tree")
    _need(np.all(is_leaf | ((feature >= 0) & (feature < tree.n_features))), "columns of a tree")
    _need(tree.n_features == model.n_features_in_, "columns of a tree")
    _need(tree.n_outputs == model.n_outputs_, "answers of a tree")
    classes = np.atleast_1d(model.n_classes_) if is_classifier(model) else [1] * tree.n_outputs
    _need(np.array_equal(tree.n_classes, classes), "classes of a tree")


def _check_forest(model) -> None:
    for each in model.estimators_:
        _need(type(each).__name__.startswith("DecisionTree"), "trees")
        _need(each.n_features_in_ == model.n_features_in_, "columns of a tree")


def _check_boosting(model) -> None:
    trees = model.estimators_
    _need(isinstance(trees, np.ndarray) and trees.ndim == 2 and trees.size, "trees")
    for each in trees.ravel():
        _need(type(each).__name__ == "DecisionTreeRegressor", "trees")
        _need(each.n_features_in_ == model.n_features_in_, "columns of a tree")
        _need(each.tree_.n_outputs == 1, "answers of a tree")
    # Each column of trees adds to one column of this.
    start = model._raw_predict_init(np.zeros((1, model.n_features_in_), np.float32))
    _need(start.shape == (1, trees.shape[1]), "classes")


def _check_svm(model) -> None:
    from scipy import sparse

    _need(model.kernel in ("linear", "poly", "rbf", "sigmoid"), "kernel")
    classes = len(model.classes_) if type(model).__name__ == "SVC" else 2
    pairs = classes * (classes - 1) // 2
    vectors, weights = model.support_vectors_, model._dual_coef_
    count = len(model.support_)
    _need(classes >= 2 and vectors.shape == (count, model.n_features_in_), "support vectors")
    _need(weights.shape == (classes - 1, count), "weights")
    for each in (vectors, weights):
        _need(sparse.issparse(each) == bool(model._sparse), "support vectors")
        _need(each.dtype == np.float64, "numbers")
        _need(not model._sparse or each.format == "csr", "support vectors")
    _need(not model._sparse or weights.nnz == (classes - 1) * count, "weights")
    each = model._n_support
    _need(each.shape == (classes,) and np.all((each >= 0) & (each <= count)), "support vectors")
    _need(type(model).__name__ == "SVR" or each.sum() == count, "support vectors")
    _need(model._intercept_.shape == (pairs,), "intercepts")
    _need(model._probA.shape in ((0,), (pairs,)), "probabilities")
    _need(model._probB.shape == model._probA.shape, "probabilities")


def _check_one_hot(model) -> None:
    if model._infrequent_enabled or model._drop_idx_after_grouping is not None:
        raise RefusedError("an encoder with these settings cannot be sent")
    _need(len(model.categories_) == model.n_features_in_, "categories")
    for known in model.categories_:
        _need(isinstance(known, np.ndarray) and known.ndim == 1 and len(known), "categories")
        if known.dtype != object:  # looked up as in a sorted list
            known = known[:-1] if known.dtype.kind == "f" and np.isnan(known[-1]) else known
            _need(np.all(known[:-1] < known[1:]), "order of categories")
    _need(model._n_features_outs == [len(known) for known in model.categories_], "categories")


def _indexed_again(model):
    """A new one from the rows that the model holds, instead of an index that cannot be checked."""
    _need(model._tree is None, "index")
    y = model._y
    if hasattr(model, "classes_"):
        classes = model.classes_
        if isinstance(classes, list):
            y = np.stack([known[y[:, i]] for i, known in enumerate(classes)], axis=1)
        else:
            y = classes[y]
    return type(model)(**model.get_params(deep=False)).fit(model._fit_X, y)


# ── Everything in a model ──


def _walk(value, depth: int = 0) -> None:
    from scipy import sparse
    from sklearn.base import BaseEstimator
    from sklearn.tree._tree import Tree

    _need(depth < 30, "too deep")
    kind = type(value)
    if value is None or isinstance(value, bool | int | float | str | np.generic | np.dtype):
        return
    if isinstance(value, np.ndarray):
        _need(kind is np.ndarray and value.dtype.kind in "biufUSO", "numbers")
        if value.dtype == object:
            for each in value.ravel():
                _walk(each, depth + 1)
    elif sparse.issparse(value):
        value.check_format(full_check=True)
        _walk(value.data, depth + 1)
    elif kind is dict:
        for key, each in value.items():
            _walk(key, depth + 1)
            _walk(each, depth + 1)
    elif kind in (list, tuple):
        for each in value:
            _walk(each, depth + 1)
    elif isinstance(value, BaseEstimator):
        _check_model(value, depth)
    elif kind is Tree:
        raise RefusedError("it is damaged (a tree on its own)")
    elif isinstance(value, type):
        _need(issubclass(value, np.generic) or value in (int, float, str, object), "types")
    else:
        # What a loss is made of, or random numbers: only training uses them.
        name = f"{kind.__module__}.{kind.__qualname__}"
        known = name.startswith(_HELPERS) or isinstance(value, np.random.RandomState)
        _need(known, name)
        for each in getattr(value, "__dict__", {}).values():
            _walk(each, depth + 1)


def _check_model(model, depth: int) -> None:
    kind = type(model)
    if kind not in _WHOLE if depth == 0 else kind.__name__ not in _INSIDE:
        raise RefusedError(f"it holds a {kind.__name__}")
    learned = dict(vars(model))
    for name in learned:  # it would stand in for what scikit-learn does
        _need(not hasattr(kind, name), name)
    tree = learned.pop("tree_", None)
    for each in learned.values():
        _walk(each, depth + 1)
    name = kind.__name__
    if name.startswith("DecisionTree"):
        if "tree_" in vars(model):  # an ensemble has one more, which it copied before the training
            _need(type(tree).__name__ == "Tree", "a tree")
            _check_tree(model, tree)
    else:
        _need(tree is None, "a tree on its own")
    if name.startswith("RandomForest"):
        _check_forest(model)
    elif name.startswith("GradientBoosting"):
        _check_boosting(model)
    elif name in ("SVC", "SVR"):
        _check_svm(model)
    elif name == "OneHotEncoder":
        _check_one_hot(model)


def checked(model):
    """The model, if nothing in it can do harm."""
    if type(model) not in _WHOLE:
        raise RefusedError("only what AI-NO itself trains can be sent")
    _walk(model)
    return _indexed_again(model) if type(model).__name__ in _NEIGHBORS else model


# ── The files ──


def _check_size(path: str) -> None:
    with zipfile.ZipFile(path) as inside:
        if sum(entry.file_size for entry in inside.infolist()) > MOST:
            raise RefusedError(f"it is larger than {MOST // 1024**2} MB")


def _open_skops(path: str):
    import skops.io

    unknown = set(skops.io.get_untrusted_types(file=path)) - _TRUSTED
    if unknown:
        raise RefusedError(f"it holds {', '.join(sorted(unknown)[:3])}")
    return checked(skops.io.load(path, trusted=sorted(_TRUSTED)))


def _open_network(path: str):
    import torch

    from app.engine.nets.network import Layer, Network, _Module

    state = torch.load(path, map_location="cpu", weights_only=True)
    _need(isinstance(state, dict) and isinstance(state.get("weights"), dict), "weights")
    weights = state["weights"]
    for each in weights.values():
        _need(isinstance(each, torch.Tensor) and each.layout == torch.strided, "weights")
        _need(not each.is_quantized and not each.is_complex(), "weights")
    # A tensor can say that it is larger than what is in the file.
    size = sum(each.numel() * each.element_size() for each in weights.values())
    _need(size <= os.path.getsize(path), "weights")

    _need(len(state["layers"]) <= 1000, "layers")
    layers = [Layer(x["kind"], x["name"], **x["options"]) for x in state["layers"]]
    shape = tuple(int(n) for n in state["input_shape"])
    for layer in layers:  # "same" padding is as large as these
        for key in ("kernel_size", "pool_size"):
            _need(np.max(layer.options.get(key, 1)) <= 1024, key)
    with torch.device("meta"):  # the sizes, without the memory
        empty = _Module(layers, shape, draw=True)
    wanted = {name: tuple(each.shape) for name, each in empty.state_dict().items()}
    _need(wanted == {name: tuple(each.shape) for name, each in weights.items()}, "weights")
    _need(all(math.prod(each) <= _MOST_VALUES for each in (shape, *empty.shapes)), "layers")
    return Network.from_state(state)


def open_file(path: str):
    try:
        _check_size(path)
        return _open_network(path) if path.endswith(".pth") else _open_skops(path)
    except RefusedError:
        raise
    except Exception as e:
        logger.info("Refused %s", os.path.basename(path), exc_info=True)
        raise RefusedError(f"it cannot be read ({type(e).__name__})") from None


def _same(here, there) -> bool:
    if isinstance(here, dict) and isinstance(there, dict):
        return here.keys() == there.keys() and all(_same(here[k], there[k]) for k in here)
    if isinstance(here, list) and isinstance(there, list):
        return len(here) == len(there) and all(map(_same, here, there))
    if isinstance(here, float | int) and isinstance(there, float | int):
        return math.isclose(here, there, rel_tol=1e-3, abs_tol=1e-4)
    return here == there


def _open_all(folder: str) -> None:
    import sklearn

    from app.engine.repositories import formats
    from app.services.inference.draft import Step, Trace
    from app.services.inference.sending import FLOW, answer_of

    with open(os.path.join(folder, FLOW), encoding="utf-8") as file:
        flow = json.load(file)
    results, names = {}, {}
    for each in flow["trained"]:
        path = os.path.join(folder, each["file"])
        try:
            results[each["ref"]] = trained = open_file(path)
        except RefusedError as e:
            raise RefusedError(f"The server does not take {each['name']}: {e}") from None
        names[each["ref"]] = each["name"]
        ending = "pth" if path.endswith(".pth") else "joblib"
        formats.write_file(trained, os.path.join(folder, f"opened-{each['file']}.{ending}"))

    trace = Trace(steps=[Step(**s) for s in flow["steps"]], trained=names)
    trace.data = "sent" if flow["has_data"] else None
    # Also when it was not tried there: if this crashes, the flow is not made.
    answer = answer_of(trace, flow["request"], results)
    if flow["answer"] is not None and not _same(flow["answer"], answer):
        text = "The server does not give the same answer with this as your computer"
        if flow["made_with"] != sklearn.__version__:
            text += f": scikit-learn is {flow['made_with']} there and {sklearn.__version__} on the server"
        raise RefusedError(text)


def _limit_memory() -> None:
    try:
        import resource
    except ImportError:  # Windows
        return
    resource.setrlimit(resource.RLIMIT_DATA, (_MOST_MEMORY, _MOST_MEMORY))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def main(folder: str) -> None:
    _limit_memory()
    error = None
    try:
        _open_all(folder)
    except RefusedError as e:
        error = str(e)
    with open(os.path.join(folder, RESULT), "w", encoding="utf-8") as file:
        json.dump({"error": error}, file)


if __name__ == "__main__":
    main(sys.argv[1])
