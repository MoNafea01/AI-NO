"""What a computer sends is opened on the server only if nothing in it can do harm."""

import os

import numpy as np
import pytest
import skops.io
from scipy import sparse
from sklearn.datasets import load_iris
from sklearn.ensemble import RandomForestClassifier
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier

from app.engine.configs.defaults import MODELS, PREPROCESSORS
from app.engine.lineage import fingerprint
from app.services.inference.sending import _write
from server.opening import RefusedError, open_file

X, Y = load_iris(return_X_y=True)
WORDS = np.array(["a", "b", "c"])[Y]
KNOWN = {**MODELS, **PREPROCESSORS}


def _sent(trained, tmp_path, ending="skops"):
    path = os.path.join(tmp_path, f"0.{ending}")
    _write(trained, path)
    return open_file(path)


def _same(one, other):
    for name in ("predict", "predict_proba", "transform"):
        if hasattr(one, name):
            known = [getattr(m, name) for m in (one, other)]
            data = Y if type(one).__name__.startswith("Label") else X
            here, there = (f(data) for f in known)
            dense = [v.toarray() if sparse.issparse(v) else v for v in (here, there)]
            np.testing.assert_array_equal(*dense)


@pytest.mark.parametrize("name", KNOWN)
def test_everything_that_is_trained_here(name, tmp_path):
    made = KNOWN[name]["node"](**KNOWN[name]["params"])
    made.fit(Y) if name.startswith("label") else made.fit(X, Y)
    opened = _sent(made, tmp_path)
    assert type(opened) is type(made)
    _same(made, opened)
    if name in PREPROCESSORS:  # a flow is compared with its training by these
        assert fingerprint(opened) == fingerprint(made)


@pytest.mark.parametrize("name", [n for n in MODELS if "class" in n or n == "svc"])
def test_classes_that_are_text(name, tmp_path):
    made = KNOWN[name]["node"](**KNOWN[name]["params"]).fit(X, WORDS)
    _same(made, _sent(made, tmp_path))


def test_sparse_data_and_two_classes(tmp_path):
    for model in (SVC(probability=True), KNeighborsClassifier(), RandomForestClassifier(5)):
        made = model.fit(sparse.csr_matrix(X), Y)
        _same(made, _sent(made, tmp_path))
    for kind in (MODELS["gradient_boosting_classifier"]["node"], SVC):
        made = kind().fit(X[:100], Y[:100])
        _same(made, _sent(made, tmp_path))


def test_a_network(tmp_path):
    torch = pytest.importorskip("torch")
    from app.engine.nets.network import Layer, Network

    layers = [
        Layer("Input", "in", shape=[8, 8, 1]),
        Layer(
            "Conv2D", "c", filters=4, kernel_size=3, strides=1, padding="same", activation="relu"
        ),
        Layer("BatchNormalization", "b"),
        Layer("MaxPooling2D", "m", pool_size=2, strides=2, padding="valid"),
        Layer("Flatten", "f"),
        Layer("Dense", "d", units=3, activation="softmax"),
    ]
    made = Network(layers)
    made.compile("adam", "sparse_categorical_crossentropy", ["accuracy"])
    opened = _sent(made, tmp_path, "pth")
    images = np.random.default_rng(0).random((2, 8, 8, 1))
    np.testing.assert_array_equal(made.predict(images), opened.predict(images))

    path = os.path.join(tmp_path, "0.pth")

    def refused(change):
        state = made.state()
        change(state)
        torch.save(state, path)
        with pytest.raises(RefusedError):
            open_file(path)

    refused(lambda s: s["layers"][4]["options"].update(units=10**12))
    refused(lambda s: s["layers"][2]["options"].update(pool_size=10**9, padding="same"))
    refused(lambda s: s["weights"].update({"steps.4.bias": torch.zeros(1).expand(10**12)}))
    refused(lambda s: s.update(input_shape=[10**6, 10**6, 1]))
    refused(lambda s: s.pop("layers"))


# ── Refused ──


def _refused(made, tmp_path, why=None):
    path = os.path.join(tmp_path, "0.skops")
    skops.io.dump(made, path)
    with pytest.raises(RefusedError, match=why):
        open_file(path)


def test_code_is_not_opened(tmp_path):
    _refused(FunctionTransformer(os.system), tmp_path, "system")
    _refused(make_pipeline(StandardScaler()).fit(X), tmp_path, "only what AI-NO")
    made = StandardScaler().fit(X)
    made.mean_ = FunctionTransformer(np.exp)
    _refused(made, tmp_path, "FunctionTransformer")
    made = StandardScaler().fit(X)
    made.transform = "mine"
    _refused(made, tmp_path, "transform")


@pytest.mark.parametrize(
    "key, value", [("left_child", 10**9), ("right_child", 0), ("feature", 99), ("left_child", -5)]
)
@pytest.mark.parametrize("forest", [False, True])
def test_a_damaged_tree(key, value, forest, tmp_path):
    made = (RandomForestClassifier(3) if forest else DecisionTreeClassifier()).fit(X, Y)
    tree = (made.estimators_[1] if forest else made).tree_
    state = tree.__getstate__()
    state["nodes"][key][0] = value
    tree.__setstate__(state)
    _refused(made, tmp_path, "damaged")


def test_trees_that_do_not_fit(tmp_path):
    small = DecisionTreeClassifier().fit(X[:, :2], Y)
    wide = DecisionTreeClassifier().fit(X, Y)
    wide.n_features_in_ = 2  # follows columns that the data does not have
    _refused(wide, tmp_path, "columns")
    made = RandomForestClassifier(3).fit(X[:, :2], Y)
    made.estimators_[1] = DecisionTreeClassifier().fit(X, Y)
    _refused(made, tmp_path, "columns")
    small.tree_ = None
    with pytest.raises(RefusedError):
        _sent(small, tmp_path)

    boosting = MODELS["gradient_boosting_classifier"]["node"]
    made = boosting(n_estimators=2).fit(X, Y)
    made.estimators_ = np.hstack([made.estimators_] * 2)
    _refused(made, tmp_path, "classes")
    made = boosting(n_estimators=2).fit(X, Y)
    made.estimators_ = np.array([[wide, wide, wide]], object)
    _refused(made, tmp_path)


@pytest.mark.parametrize("sparsely", [False, True])
def test_a_damaged_svm(sparsely, tmp_path):
    def made():
        return SVC().fit(sparse.csr_matrix(X) if sparsely else X, Y)

    def changed(**new):
        model = made()
        for name, value in new.items():
            setattr(model, name, value(getattr(model, name)))
        _refused(model, tmp_path, "damaged")

    changed(_n_support=lambda v: v * 1000)
    changed(_dual_coef_=lambda v: v[:, :3])
    changed(support_vectors_=lambda v: v[:3])
    changed(support_vectors_=lambda v: v[:, :1])
    changed(_intercept_=lambda v: v[:1])
    changed(_probA=lambda v: np.zeros(1))
    changed(classes_=lambda v: np.arange(9))
    changed(kernel=lambda v: "precomputed")
    changed(_sparse=lambda v: not v)


def test_damaged_encoders(tmp_path):
    made = OneHotEncoder().fit(X)
    made._n_features_outs = [1, 1, 1, 1]
    _refused(made, tmp_path, "categories")
    made = OneHotEncoder().fit(X)
    made.categories_[3] = made.categories_[3][::-1].copy()
    _refused(made, tmp_path, "order")
    _refused(OneHotEncoder(drop="first").fit(X), tmp_path, "settings")


def test_an_index_is_made_again(tmp_path):
    made = KNeighborsClassifier().fit(X, Y)
    _refused(made, tmp_path, "it holds")  # with its own
    made._tree = None
    made._y = made._y + 100
    _refused(made, tmp_path)


def test_a_file_that_is_none(tmp_path):
    path = os.path.join(tmp_path, "0.skops")
    skops.io.dump(StandardScaler().fit(X), path)
    with open(path, "r+b") as file:
        file.truncate(200)
    with pytest.raises(RefusedError):
        open_file(path)
