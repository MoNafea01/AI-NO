"""Each kind of result is kept in the format that suits it, and comes back as it was."""

import pickle
import sys

import joblib
import numpy as np
import pandas as pd
import pytest
import torch
from scipy import sparse
from sklearn.linear_model import Ridge

from app.engine.exceptions import DataLoadError
from app.engine.nets.network import Layer, Network
from app.engine.repositories.formats import format_of, read_file, write_file

RNG = np.random.default_rng(0)


@pytest.mark.parametrize(
    "value, kind",
    [
        (RNG.random((5, 3)), "csv"),
        (RNG.random((5, 3)).astype(np.float32), "csv"),
        (np.arange(5), "csv"),
        (np.array(["قطة", "كلب", "a,b"], dtype=object), "csv"),
        (np.array([[1, "x"], [2, "y"]], dtype=object), "csv"),
        (RNG.random((2, 20_000)), "npz"),
        (RNG.integers(0, 255, (4, 8, 8, 3), dtype=np.uint8), "npz"),
        (np.empty((0, 3)), "npz"),
    ],
)
def test_arrays_come_back(tmp_path, value, kind):
    assert format_of(value) == kind
    write_file(value, str(tmp_path / f"x.{kind}"))
    back, _ = read_file(str(tmp_path / f"x.{kind}"))
    assert back.shape == value.shape
    if value.dtype.kind == "f":
        back = back.astype(value.dtype)  # exact: no digits are lost
    np.testing.assert_array_equal(back, value)
    assert [p.name for p in tmp_path.iterdir()] == [f"x.{kind}"]


def test_a_table_has_the_names_of_its_columns(tmp_path):
    file = str(tmp_path / "t.csv")
    write_file(np.eye(2), file, ["الطول", "width"])
    assert list(pd.read_csv(file).columns) == ["الطول", "width"]
    assert read_file(file)[1] == ["الطول", "width"]
    write_file(np.eye(2), file, ["only one"], "X")  # names of something else
    assert read_file(file)[1] == ["X_1", "X_2"]


def test_other_data_comes_back(tmp_path):
    file = str(tmp_path / "x.npz")
    matrix = sparse.random(6, 4, 0.5, "csr", random_state=0)
    assert format_of(matrix) == "npz"
    write_file(matrix, file)
    np.testing.assert_array_equal(read_file(file)[0].toarray(), matrix.toarray())

    joined = (np.eye(3), np.arange(3))
    assert format_of(joined) == "npz"
    write_file(joined, file)
    back = read_file(file)[0]
    assert isinstance(back, tuple) and [p.shape for p in back] == [(3, 3), (3,)]

    assert format_of((np.array(["a"], dtype=object),)) == "joblib"
    assert format_of(Ridge()) == "joblib"
    write_file(Ridge(alpha=3), str(tmp_path / "m.joblib"))
    assert read_file(str(tmp_path / "m.joblib"))[0].alpha == 3


def test_a_network_is_a_file_that_plain_pytorch_opens(tmp_path):
    layers = [
        Layer("Input", "i", shape=[8, 8, 1]),
        Layer(
            "Conv2D", "c", filters=np.int64(4), kernel_size=(3, 3), strides=(1, 1), padding="same"
        ),
        Layer("BatchNormalization", "b"),
        Layer("Flatten", "f"),
        Layer("Dense", "d", units=3, activation="softmax"),
    ]
    net = Network(layers, "mine")
    net.compile("adam", "sparse_categorical_crossentropy", ["accuracy"])
    x = RNG.random((30, 8, 8, 1))
    net.fit(x, np.arange(30) % 3, epochs=2)
    assert format_of(net) == "pth"
    file = str(tmp_path / "net.pth")
    write_file(net, file)

    content = torch.load(file, weights_only=True)
    assert [layer["kind"] for layer in content["layers"]][0] == "Conv2D"
    assert content["weights"]["steps.3.weight"].shape[0] == 3

    back, _ = read_file(file)
    np.testing.assert_array_equal(back.predict(x), net.predict(x))
    assert (back.name, back.loss, back.training) == (net.name, net.loss, net.training)
    back.fit(x, np.arange(30) % 3, epochs=1)  # it can learn on

    untrained = Network(layers)
    write_file(untrained, file)
    assert read_file(file)[0].loss is None


class _Touch:
    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (open, (self.path, "w"))


@pytest.mark.parametrize("name", ["x.pth", "x.npz", "x.csv", "x.pkl"])
def test_only_joblib_files_can_run_code(tmp_path, name):
    marker = tmp_path / "marker"
    if name == "x.pth":
        torch.save({"format": "aino-network-1", "x": _Touch(str(marker))}, tmp_path / name)
    elif name == "x.npz":
        np.savez(tmp_path / name, data=np.array([_Touch(str(marker))], dtype=object))
    else:
        (tmp_path / name).write_bytes(pickle.dumps(_Touch(str(marker))))
    if name == "x.csv":
        try:
            read_file(str(tmp_path / name))
        except DataLoadError:
            pass
    else:
        with pytest.raises(DataLoadError, match=name):
            read_file(str(tmp_path / name))
    assert not marker.exists()


def test_a_pth_of_another_program_is_explained(tmp_path):
    torch.save(torch.nn.Linear(2, 2).state_dict(), tmp_path / "w.pth")
    with pytest.raises(DataLoadError, match="not a network saved by AI-NO"):
        read_file(str(tmp_path / "w.pth"))
    joblib.dump(1, tmp_path / "n.joblib")
    assert read_file(str(tmp_path / "n.joblib")) == (1, None)


def test_a_single_column_is_a_table_for_what_needs_one():
    from sklearn.preprocessing import LabelEncoder, StandardScaler

    from app.engine.utils import as_table

    column = np.arange(4.0)
    assert as_table(StandardScaler(), column).shape == (4, 1)
    assert as_table(LabelEncoder(), column).shape == (4,)
    net = Network([Layer("Input", "i", shape=[1]), Layer("Dense", "d", units=1)])
    assert net.predict(column).shape == (4, 1)


@pytest.mark.parametrize("value", [0.967, 3, "text", [1, 2.5], {"قطة": 0.5, "all": [1, None]}])
def test_a_score_is_a_json_file(tmp_path, value):
    file = str(tmp_path / "x.json")
    assert format_of(value) == "json"
    write_file(value, file)
    assert read_file(file) == (value, None)


@pytest.mark.parametrize("value", [(1, 2), {1: "a"}, [Ridge()], {"a": np.eye(2)}])
def test_json_is_only_for_what_comes_back_as_it_was(value):
    assert format_of(value) == "joblib"


def test_a_process_without_pytorch_asks_another_one(tmp_path, monkeypatch):
    from app.engine.exceptions import TorchMissingError
    from app.engine.repositories.saved import NameTakenError
    from app.services.torch_process import torch_processes, with_torch

    network = Network([Layer("Input", "i", shape=[1]), Layer("Dense", "d", units=1)])
    file = str(tmp_path / "n.pth")
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setenv("AINO_TORCH_DIR", str(tmp_path))
    with pytest.raises(TorchMissingError, match="Install it in Settings"):
        with_torch(write_file, network, file)

    (tmp_path / "cpu-1").mkdir()
    (tmp_path / "active.txt").write_text("cpu-1")
    with_torch(write_file, network, file)
    torch_processes.close()
    monkeypatch.undo()
    assert len(read_file(file)[0].layers) == len(network.layers)

    error = pickle.loads(pickle.dumps(NameTakenError("taken", True, "a 2")))
    assert (str(error), error.by_saver, error.suggestion) == ("taken", True, "a 2")
