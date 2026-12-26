"""The PyTorch networks: shapes, training, mistakes in the data, and artifacts."""

import io
import zipfile

import joblib
import numpy as np
import pytest
import torch
from PIL import Image

from app.engine.compute import use_device
from app.engine.images import load_images
from app.engine.nets.network import Layer, Network


def dense(units, activation="relu"):
    return Layer("Dense", "d", units=units, activation=activation)


def conv(filters=4, size=3, strides=1, padding="valid"):
    return Layer(
        "Conv2D", "c", filters=filters, kernel_size=[size, size], strides=[strides, strides],
        padding=padding, activation="relu",
    )  # fmt: skip


def pool(size=2, padding="valid"):
    return Layer("MaxPooling2D", "p", pool_size=[size, size], strides=[size, size], padding=padding)


def network(shape, *layers, loss="sparse_categorical_crossentropy", metrics=("accuracy",)):
    net = Network([Layer("Input", "i", shape=shape), *layers])
    net.compile("adam", loss, list(metrics))
    return net


@pytest.fixture(autouse=True)
def _on_the_cpu():
    use_device("cpu")
    yield
    use_device("auto")


def test_a_small_loss_is_not_rounded_away():
    x = np.linspace(-1, 1, 64).reshape(-1, 1)
    net = network([1], dense(1, "linear"), loss="mean_squared_error", metrics=())
    net.fit(x, net.predict(x)[:, 0] + 0.001, epochs=1)  # wrong by a thousandth
    [scores] = net.training["epochs"]
    assert 0 < scores["loss"] < 0.00005


def blobs(classes=3, rows=240, columns=4):
    rng = np.random.default_rng(0)
    y = rng.integers(0, classes, rows)
    return rng.normal(size=(rows, columns)) + y[:, None] * 3, y


# ── Shapes ──


@pytest.mark.parametrize("padding", ["same", "valid"])
@pytest.mark.parametrize("strides", [1, 2, 3])
@pytest.mark.parametrize("size", [2, 3, 5])
def test_declared_shapes_are_the_real_ones(size, strides, padding):
    flatten = Layer("Flatten", "f")
    net = network([17, 12, 3], conv(5, size, strides, padding), pool(2, padding), flatten)
    out = net.predict(np.random.default_rng(0).random((2, 17, 12, 3)))
    assert out.shape == (2, *net.output_shape[1:])
    if padding == "same":
        height, width = -(-17 // strides), -(-12 // strides)
        assert net.output_shape == (None, -(-height // 2) * -(-width // 2) * 5)


def test_max_pooling_with_padding_ignores_the_padding():
    net = network([3, 3, 1], pool(2, "same"))
    assert net.predict(np.full((1, 3, 3, 1), -5.0)).max() == -5


def test_impossible_layers_are_named():
    with pytest.raises(ValueError, match="Layer 2 .MaxPooling2D.*only 2 × 2"):
        network([4, 4, 1], conv(), pool(3))
    with pytest.raises(ValueError, match="Conv2D.*needs images"):
        network([4], conv())
    with pytest.raises(ValueError, match="shape of the Input layer"):
        network([None], dense(3))


# ── Training ──


@pytest.mark.parametrize(
    ("loss", "activation", "units", "one_hot"),
    [
        ("sparse_categorical_crossentropy", "softmax", 3, False),
        ("categorical_crossentropy", "softmax", 3, True),
        ("categorical_crossentropy", "softmax", 3, False),
        ("categorical_crossentropy", "sigmoid", 3, False),  # not probabilities of a whole
        ("binary_crossentropy", "sigmoid", 3, True),
        ("mean_squared_error", "linear", 3, True),
    ],
)
def test_it_learns(loss, activation, units, one_hot):
    x, y = blobs()
    net = network([4], dense(16), dense(units, activation), loss=loss)
    net.fit(
        x,
        np.eye(3)[y] if one_hot else y,
        batch_size=8,
        epochs=60,
        validation_split=0.2,
    )
    assert (net.predict(x).argmax(1) == y).mean() > 0.9
    first, last = net.training["epochs"][0], net.training["epochs"][-1]
    assert last["loss"] < first["loss"] and last["val_accuracy"] > 0.85
    assert net.training["rows"] == 192


def test_a_single_sigmoid_unit_and_a_regression():
    x, y = blobs(2)
    net = network([4], dense(8), dense(1, "sigmoid"), loss="binary_crossentropy")
    net.fit(x, y, batch_size=8, epochs=40)
    assert ((net.predict(x)[:, 0] > 0.5) == y).mean() > 0.9

    target = x.sum(1) * 2
    net = network([4], dense(32), dense(1, "linear"), loss="mean_squared_error", metrics=["mae"])
    net.fit(x, target, epochs=60)
    assert net.training["epochs"][-1]["mae"] < np.abs(target - target.mean()).mean() / 4


def test_the_loss_matches_its_definition():
    x, y = blobs()
    net = network([4], dense(3, "softmax"))
    before = net.predict(x)
    weights = net._weights["steps.0.weight"]
    logits = x @ weights.T + net._weights["steps.0.bias"]
    odds = np.exp(logits - logits.max(1, keepdims=True))
    expected = odds / odds.sum(1, keepdims=True)
    np.testing.assert_allclose(before, expected, atol=1e-4)

    module = net._module(torch.device("cpu"))
    loss, _ = net._loss(module, torch.from_numpy(x.astype("f4")), torch.from_numpy(y))
    nll = -np.log(expected[np.arange(len(y)), y]).mean()
    assert float(loss) == pytest.approx(nll, rel=1e-3)


def test_batch_norm_learns_and_is_fixed_when_predicting():
    x, y = blobs(rows=65)  # the last batch would hold one row
    net = network([4], dense(8), Layer("BatchNormalization", "b"), dense(3, "softmax"))
    net.fit(x, y, batch_size=32, epochs=20)
    np.testing.assert_allclose(net.predict(x[:1]), net.predict(x)[:1], atol=1e-5)


def test_the_same_training_gives_the_same_network():
    x, y = blobs()
    results = []
    for _ in range(2):
        net = network([4], dense(8), Layer("Dropout", "x", rate=0.3), dense(3, "softmax"))
        net.fit(x, y, epochs=3)
        results.append(net.predict(x))
    np.testing.assert_array_equal(*results)


def _trained(build_seed, fit_seed):
    x, y = blobs()
    layers = [Layer("Input", "i", shape=[4]), dense(8), Layer("Dropout", "x", rate=0.3)]
    net = Network([*layers, dense(3, "softmax")], seed=build_seed)
    net.compile("adam", "sparse_categorical_crossentropy", ["accuracy"])
    net.fit(x, y, epochs=2, seed=fit_seed)
    return net.predict(x)


def test_a_seed_repeats_the_training_and_no_seed_does_not():
    np.testing.assert_array_equal(_trained(7, 3), _trained(7, 3))
    assert not np.array_equal(_trained(7, 3), _trained(8, 3))  # other first weights
    assert not np.array_equal(_trained(7, 3), _trained(7, 4))  # other batches and dropout
    assert not np.array_equal(_trained(None, None), _trained(None, None))


def test_every_batch_can_stop_the_training():
    class Stop(BaseException):
        pass

    def stop():
        raise Stop

    x, y = blobs()
    with pytest.raises(Stop):
        network([4], dense(3, "softmax")).fit(x, y, epochs=1, on_batch=stop)


# ── Mistakes ──


@pytest.mark.parametrize(
    ("x", "y", "message"),
    [
        (np.ones((4, 5)), [0, 1, 2, 0], "expects 4 per row, but X has 5"),
        (np.ones((4, 4)), [1, 2, 3, 1], "class numbers from 0 to 2, but it goes from 1 to 3"),
        (np.ones((4, 4)), ["a", "b", "c", "a"], "y contains text"),
        (np.ones((4, 4)), [0, 1], "X has 4 examples, but y has 2 answers.*x_train with y_train"),
        (np.full((4, 4), np.nan), [0, 1, 2, 0], "no longer a number"),
    ],
)
def test_problems_with_the_data_are_explained(x, y, message):
    with pytest.raises(ValueError, match=message):
        network([4], dense(3, "softmax")).fit(x, np.array(y), epochs=1)


def test_choosing_a_gpu_that_is_not_there(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    x, y = blobs()
    net = network([4], dense(3, "softmax"))
    use_device("gpu")
    with pytest.raises(ValueError, match="Choose Automatic or CPU in the settings"):
        net.fit(x, y, epochs=1)
    for choice in ("auto", None, "gone"):
        use_device(choice)
        net.fit(x, y, epochs=1)
        assert net.training["device"] == "CPU"
    use_device("gpu")  # a network that was trained elsewhere still predicts
    assert net.predict(x).shape == (240, 3)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs an NVIDIA GPU")
def test_the_gpu_gives_the_same_answers_and_a_portable_artifact(monkeypatch):
    x, y = blobs()
    x = np.repeat(x, 16, axis=1)
    net = network([8, 8, 1], conv(), pool(), Layer("Flatten", "f"), dense(3, "softmax"))
    use_device("gpu")
    net.fit(x, y, epochs=5)
    assert net.training["device"] != "CPU"
    on_gpu = net.predict(x)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    np.testing.assert_allclose(net.predict(x), on_gpu, atol=1e-4)


# ── Artifacts and features ──


def test_saving_keeps_the_network(tmp_path):
    x, y = blobs()
    net = network([4], dense(8), dense(3, "softmax"))
    net.fit(x, y, epochs=2)
    joblib.dump(net, tmp_path / "net.pkl")
    np.testing.assert_array_equal(joblib.load(tmp_path / "net.pkl").predict(x), net.predict(x))
    assert net.count_params() == 4 * 8 + 8 + 8 * 3 + 3


def test_features_come_from_before_the_last_layers():
    layers = [conv(), Layer("Flatten", "f"), dense(16), dense(7), dense(3, "softmax")]
    net = network([6, 6, 1], *layers)
    x = np.random.default_rng(0).random((5, 6, 6, 1))
    assert net.features(x).shape == (5, 7)
    assert net.features(x, "flatten").shape == (5, 4 * 4 * 4)
    last = net._weights
    raw = net.features(x) @ last["steps.4.weight"].T + last["steps.4.bias"]
    np.testing.assert_array_equal(raw.argmax(1), net.predict(x).argmax(1))
    with pytest.raises(ValueError, match="no layers before"):
        network([4], dense(3)).features(np.ones((1, 4)))


# ── Images ──


def _picture(colour, size=(40, 20), kind="PNG", mode="RGB"):
    buffer = io.BytesIO()
    Image.new(mode, size, colour).save(buffer, kind)
    return buffer.getvalue()


def test_images_from_a_zip_and_from_a_folder(tmp_path):
    files = {
        "data/red/1.png": _picture((255, 0, 0)),
        "data/red/2.jpg": _picture((255, 0, 0), kind="JPEG"),
        "data/red/3.PNG": _picture((255, 0, 0)),
        "data/blue/1.png": _picture((0, 0, 255, 255), mode="RGBA"),
        "data/blue/grey.png": _picture(128, mode="L"),
        "data/blue/broken.png": b"not an image",
        "data/blue/notes.txt": b"text",
        "__MACOSX/data/blue/._1.png": b"junk",
        "loose.png": _picture((0, 0, 0)),
    }
    with zipfile.ZipFile(tmp_path / "set.zip", "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
            path = tmp_path / "folder" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    for path in (tmp_path / "set.zip", tmp_path / "folder" / "data"):
        found = load_images(str(path), 16)
        assert found.images.shape == (5, 16, 16, 3) and found.images.dtype == np.float32
        assert found.classes == ["blue", "red"] and found.labels.tolist() == [0, 0, 1, 1, 1]
        assert found.unreadable == 1
        np.testing.assert_allclose(found.images[0, 8, 8], [0, 0, 1], atol=0.02)

    parts = []
    load_images(str(tmp_path / "set.zip"), 16, on_part=lambda *part: parts.append(part))
    assert parts[-1][0] == parts[-1][1] > 0
    few = load_images(str(tmp_path / "set.zip"), 16, per_class=1)
    assert few.labels.tolist().count(1) == 1
    picks = {
        tuple(map(tuple, load_images(str(tmp_path / "set.zip"), 16, 1, seed=seed).images[:, 8, 8]))
        for seed in range(12)
    }
    assert len(picks) > 1  # the seed chooses which images are kept
    with pytest.raises(ValueError, match="one folder of images per class"):
        load_images(str(tmp_path / "folder" / "data" / "red"), 16)


def test_too_many_pixels_are_refused_before_they_fill_the_memory(tmp_path):
    with zipfile.ZipFile(tmp_path / "set.zip", "w") as archive:
        for i in range(400):
            archive.writestr(f"a/{i}.png", b"")
    with pytest.raises(ValueError, match="GB of memory"):
        load_images(str(tmp_path / "set.zip"), 1024)
