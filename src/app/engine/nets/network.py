"""Neural networks, built and trained with PyTorch.

A :class:`Network` holds a description of its layers and its weights as NumPy arrays;
the PyTorch module exists only while it trains or predicts.  So an artifact never
depends on the GPU it was trained on, nor on PyTorch's own pickle format.

Shapes are written as ``height, width, channels``, the way images are stored.
"""

import time
from collections.abc import Callable

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F  # noqa: N812

from ..compute import device_name, pick_device
from ..finite import pair_problem
from ..progress import epochs_shown

_SEED = 42
_PREDICT_BATCH = 64
_FILE_FORMAT = "aino-network-1"

ACTIVATIONS: dict[str, Callable | None] = {
    "linear": None,
    "relu": F.relu,
    "leaky_relu": lambda x: F.leaky_relu(x, 0.2),
    "sigmoid": torch.sigmoid,
    "tanh": torch.tanh,
    "softmax": lambda x: F.softmax(x, dim=-1),
}

OPTIMIZERS = {
    "adam": lambda p: torch.optim.Adam(p, lr=1e-3),
    "adamw": lambda p: torch.optim.AdamW(p, lr=1e-3),
    "adamax": lambda p: torch.optim.Adamax(p, lr=1e-3),
    "rmsprop": lambda p: torch.optim.RMSprop(p, lr=1e-3, alpha=0.9),
    "sgd": lambda p: torch.optim.SGD(p, lr=1e-2),
}

_CROSS_ENTROPY = ("categorical_crossentropy", "sparse_categorical_crossentropy")
LOSSES = (*_CROSS_ENTROPY, "binary_crossentropy", "mean_squared_error")
METRICS = ("accuracy", "mse", "mae")


class Layer:
    """One layer as the user described it; ``Network`` turns it into PyTorch."""

    def __init__(self, kind: str, name: str, **options):
        self.kind, self.name, self.options = kind, name, options


# ── Layers as PyTorch modules ───────────────────────────────────────────────


def _pair(value, what: str) -> tuple[int, int]:
    values = list(value) if isinstance(value, list | tuple) else [value]
    if len(values) == 1:
        values *= 2
    if len(values) != 2 or any(int(v) < 1 for v in values):
        raise ValueError(f"{what} must be one or two whole numbers above 0")
    return int(values[0]), int(values[1])


class _Spatial(nn.Module):
    """Runs a 2D operation on channels-last data; "same" padding keeps size / strides."""

    def __init__(self, operation: nn.Module, size, strides, same: bool, fill: float):
        super().__init__()
        self.operation, self.size, self.strides = operation, size, strides
        self.same, self.fill = same, fill

    def out(self, length: int, axis: int) -> int:
        size, stride = self.size[axis], self.strides[axis]
        return -(-length // stride) if self.same else (length - size) // stride + 1

    def forward(self, x):
        x = x.permute(0, 3, 1, 2)
        if self.same:
            pad = []
            for axis in (1, 0):  # F.pad starts from the last dimension
                length = x.shape[2 + axis]
                needed = (self.out(length, axis) - 1) * self.strides[axis] + self.size[axis]
                total = max(0, needed - length)
                pad += [total // 2, total - total // 2]
            if any(pad):
                x = F.pad(x, pad, value=self.fill)
        return self.operation(x).permute(0, 2, 3, 1)


class _BatchNorm(nn.Module):
    """Normalises the last axis, whatever the number of dimensions."""

    def __init__(self, features: int):
        super().__init__()
        self.norm = nn.BatchNorm1d(features, eps=1e-3)

    def forward(self, x):
        return self.norm(x.reshape(-1, x.shape[-1])).reshape(x.shape)


def _make_module(
    layer: Layer, shape: tuple[int, ...], draw: bool
) -> tuple[nn.Module, tuple[int, ...]]:
    """Build one layer for inputs of ``shape``; returns it with its output shape."""

    def weighted(kind, *args):
        return kind(*args) if draw else nn.utils.skip_init(kind, *args)

    kind, options = layer.kind, layer.options
    if kind == "Dense":
        units = int(options["units"])
        if units < 1:
            raise ValueError("units must be above 0")
        return weighted(nn.Linear, shape[-1], units), (*shape[:-1], units)
    if kind == "Dropout":
        rate = float(options["rate"])
        if not 0 <= rate < 1:
            raise ValueError("rate must be at least 0 and below 1")
        return nn.Dropout(rate), shape
    if kind == "Flatten":
        return nn.Flatten(), (int(np.prod(shape)),)
    if kind == "BatchNormalization":
        return _BatchNorm(shape[-1]), shape

    if kind not in ("Conv2D", "MaxPooling2D"):
        raise ValueError("this kind of layer is not supported here")
    if len(shape) != 3:
        raise ValueError(f"it needs images (height, width, channels), but gets {_text(shape)}")
    padding = options["padding"]
    if padding not in ("same", "valid"):
        raise ValueError("padding must be 'same' or 'valid'")
    strides = _pair(options["strides"], "strides")
    height, width, channels = shape
    if kind == "Conv2D":
        size = _pair(options["kernel_size"], "kernel_size")
        filters = int(options["filters"])
        if filters < 1:
            raise ValueError("filters must be above 0")
        operation, fill = weighted(nn.Conv2d, channels, filters, size, strides), 0.0
        channels = filters
    else:
        size = _pair(options["pool_size"], "pool_size")
        operation, fill = nn.MaxPool2d(size, strides), float("-inf")
    module = _Spatial(operation, size, strides, padding == "same", fill)
    out = (module.out(height, 0), module.out(width, 1), channels)
    if min(out) < 1:
        raise ValueError(
            f"the image is only {height} × {width} at this point, smaller than "
            f"{size[0]} × {size[1]}. Use fewer layers, larger images or 'same' padding"
        )
    return module, out


class _Module(nn.Module):
    """The layers as one PyTorch module, whose weights the caller sets.

    PyTorch would first fill them from its global random numbers, which the dropout of a
    network training in another thread draws from too. Only ``draw`` lets it: training does,
    right after seeding them.
    """

    def __init__(self, layers: list[Layer], input_shape: tuple[int, ...], draw: bool = False):
        super().__init__()
        self.steps = nn.ModuleList()
        self.activations: list[str] = []
        self.shapes: list[tuple[int, ...]] = []
        shape = input_shape
        for position, layer in enumerate(layers, start=1):
            activation = layer.options.get("activation") or "linear"
            try:
                if activation not in ACTIVATIONS:
                    raise ValueError(f"unknown activation '{activation}'")
                module, shape = _make_module(layer, shape, draw)
            except (ValueError, TypeError) as e:
                raise ValueError(f"Layer {position} ({layer.kind}): {e}") from e
            self.steps.append(module)
            self.activations.append(activation)
            self.shapes.append(shape)

    def initialise(self, seed: int | None) -> None:
        """Glorot weights and zero biases: the same ones on every run, unless ``seed`` is None."""
        generator = torch.Generator()
        if seed is None:
            generator.seed()
        else:
            generator.manual_seed(int(seed))
        for module in self.modules():
            if isinstance(module, nn.Linear | nn.Conv2d):
                nn.init.xavier_uniform_(module.weight, generator=generator)
                nn.init.zeros_(module.bias)

    def forward(self, x, until: int | None = None, raw: bool = False):
        """Run the first ``until`` layers; ``raw`` leaves out the last activation."""
        count = len(self.steps) if until is None else until
        for i in range(count):
            x = self.steps[i](x)
            activation = ACTIVATIONS[self.activations[i]]
            if activation and not (raw and i == count - 1):
                x = activation(x)
        return x


# ── The network ─────────────────────────────────────────────────────────────


def _text(shape) -> str:
    return " × ".join(str(n) for n in shape)


def _numbers(values, what: str) -> np.ndarray:
    if hasattr(values, "toarray"):  # sparse, such as the result of a one-hot encoder
        values = values.toarray()
    try:
        return np.asarray(values, dtype=np.float32)
    except (TypeError, ValueError):
        raise ValueError(
            f"{what} contains text. Turn it into numbers with an encoder first"
        ) from None


def _plain(value):
    """Without NumPy numbers and tuples, which a file that is safe to open cannot hold."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value.item() if isinstance(value, np.generic) else value


def _split(rows: np.ndarray, size: int) -> list[np.ndarray]:
    batches = [rows[i : i + size] for i in range(0, len(rows), size)]
    # Batch normalisation cannot learn from a single row.
    if len(batches) > 1 and len(batches[-1]) == 1:
        last = batches.pop()
        batches[-1] = np.concatenate([batches[-1], last])
    return batches


def _release(device: torch.device) -> None:
    """Give GPU memory back: the worker process lives on after the run."""
    if device.type == "cuda":
        torch.cuda.empty_cache()


class Network:
    """A stack of layers that can be compiled, trained and used for predictions."""

    def __init__(self, layers: list[Layer], name: str = "network", seed: int | None = _SEED):
        first, *rest = layers
        shape = first.options.get("shape") or [None]
        shape = shape if isinstance(shape, list | tuple) else [shape]
        if any(n is None or int(n) < 1 for n in shape):
            raise ValueError(
                "Set the shape of the Input layer: the number of columns of X, "
                "or height, width, channels for images"
            )
        if not rest:
            raise ValueError("The network needs at least one layer after the Input layer")
        self.name = name
        self.layers = rest
        self.input_shape = tuple(int(n) for n in shape)
        module = _Module(rest, self.input_shape)
        module.initialise(seed)
        self.output_shape = (None, *module.shapes[-1])
        self._keep(module)
        self.optimizer = self.loss = None
        self.metrics: list[str] = []
        self.training: dict | None = None

    def count_params(self) -> int:
        return sum(w.size for name, w in self._weights.items() if "num_batches" not in name)

    # ── In a file ──

    def state(self) -> dict:
        """Everything about it as plain values and tensors, for ``from_state``."""
        return {
            "format": _FILE_FORMAT,
            "name": self.name,
            "input_shape": list(self.input_shape),
            "layers": [
                {"kind": x.kind, "name": x.name, "options": _plain(x.options)} for x in self.layers
            ],
            "weights": {k: torch.from_numpy(np.array(v)) for k, v in self._weights.items()},
            "optimizer": self.optimizer,
            "loss": self.loss,
            "metrics": list(self.metrics),
            "training": _plain(self.training),
        }

    @classmethod
    def from_state(cls, state: dict) -> "Network":
        if not isinstance(state, dict) or state.get("format") != _FILE_FORMAT:
            raise ValueError("it has no description of the layers")
        layers = [Layer(x["kind"], x["name"], **x["options"]) for x in state["layers"]]
        network = cls([Layer("Input", "input", shape=state["input_shape"]), *layers], state["name"])
        module = _Module(network.layers, network.input_shape)
        module.load_state_dict(state["weights"])  # refuses weights that do not fit the layers
        network._keep(module)
        if state["loss"]:
            network.compile(state["optimizer"], state["loss"], state["metrics"])
        network.training = state["training"]
        return network

    # ── The PyTorch module, on demand ──

    def _keep(self, module: _Module) -> None:
        self._weights = {k: v.detach().cpu().numpy().copy() for k, v in module.state_dict().items()}

    def _module(self, device: torch.device, draw: bool = False) -> _Module:
        module = _Module(self.layers, self.input_shape, draw)
        module.load_state_dict({k: torch.from_numpy(v) for k, v in self._weights.items()})
        return module.to(device)

    # ── Checking the data ──

    def _inputs(self, values) -> np.ndarray:
        values = _numbers(values, "X")
        if values.shape[1:] != self.input_shape:
            if values.ndim < 1 or np.prod(values.shape[1:]) != np.prod(self.input_shape):
                raise ValueError(
                    f"The Input layer expects {_text(self.input_shape)} per row, but X has "
                    f"{_text(values.shape[1:]) or 'one value'}. Change the Input layer's shape"
                )
            values = values.reshape(len(values), *self.input_shape)
        return values

    def _targets(self, values) -> np.ndarray:
        """y in the form the loss needs: class numbers, or one row per output row."""
        values = _numbers(values, "y")
        if not len(values):
            raise ValueError("y is empty")
        units = self.output_shape[-1]
        if self.loss not in _CROSS_ENTROPY:
            shape = (len(values), *self.output_shape[1:])
            if values.size != np.prod(shape):
                raise ValueError(
                    f"y has {_text(values.shape[1:]) or 'one value'} per row, but the network "
                    f"gives {_text(shape[1:])}. Change the units of the last layer"
                )
            return values.reshape(shape)

        if len(self.output_shape) != 2:
            raise ValueError("Add a Flatten layer: the network must give one row per row of X")
        if units < 2:
            raise ValueError("The last Dense layer needs one unit per class")
        if values.ndim == 2 and values.shape[1] == units:
            return values  # one-hot
        values = values.reshape(len(values), -1)
        if values.shape[1] != 1:
            raise ValueError(f"y has {values.shape[1]} columns, but the last layer has {units}")
        labels = values[:, 0]
        if (labels != labels.round()).any() or labels.min() < 0 or labels.max() >= units:
            raise ValueError(
                f"The last layer has {units} units, so y must hold class numbers from 0 to "
                f"{units - 1}, but it goes from {labels.min():g} to {labels.max():g}"
            )
        return labels.astype(np.int64)

    # ── Training ──

    def compile(self, optimizer: str, loss: str, metrics) -> None:
        metrics = [metrics] if isinstance(metrics, str) else list(metrics)
        for what, value, known in (
            ("optimizer", optimizer, OPTIMIZERS),
            ("loss", loss, LOSSES),
            *(("metric", m, METRICS) for m in metrics),
        ):
            if value not in known:
                raise ValueError(f"Unknown {what} '{value}'. Choose from: {', '.join(known)}")
        self.optimizer, self.loss, self.metrics = optimizer, loss, metrics

    def _loss(self, module: _Module, x, y) -> tuple[torch.Tensor, torch.Tensor]:
        """The batch's mean loss, and the network's output."""
        last = module.activations[-1]
        if self.loss in _CROSS_ENTROPY:
            out = module(x, raw=last == "softmax")
            if last == "softmax":
                logs = F.log_softmax(out, dim=-1)
            else:  # whatever comes out is read as the weights of the classes
                out = out.clamp_min(1e-7)
                logs = (out / out.sum(-1, keepdim=True)).log()
            if y.dtype == torch.int64:
                return F.nll_loss(logs, y), out
            return -(y * logs).sum(-1).mean(), out
        if self.loss == "binary_crossentropy":
            out = module(x, raw=last == "sigmoid")
            if last == "sigmoid":
                return F.binary_cross_entropy_with_logits(out, y), torch.sigmoid(out)
            out = out.clamp(1e-7, 1 - 1e-7)
            return F.binary_cross_entropy(out, y), out
        out = module(x)
        return F.mse_loss(out, y), out

    def _scores(self, out, y) -> dict[str, torch.Tensor]:
        scores = {}
        for metric in self.metrics:
            if metric == "accuracy":
                if out.shape[-1] > 1:
                    right = out.argmax(-1) == (y if y.dtype == torch.int64 else y.argmax(-1))
                else:
                    right = (out > 0.5) == (y > 0.5)
                scores[metric] = right.float().mean()
            elif y.dtype != torch.int64:
                error = out - y
                scores[metric] = error.square().mean() if metric == "mse" else error.abs().mean()
        return scores

    def _pass(self, module, x, y, batches, device, optimizer=None, on_batch=None) -> dict:
        """Go through the data once; returns the mean loss and metrics."""
        totals: dict[str, torch.Tensor] = {}
        for batch in batches:
            inputs = torch.from_numpy(x[batch]).to(device)
            targets = torch.from_numpy(y[batch]).to(device)
            loss, out = self._loss(module, inputs, targets)
            if optimizer:
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
            with torch.no_grad():
                for name, value in {"loss": loss, **self._scores(out, targets)}.items():
                    totals[name] = totals.get(name, 0) + value.detach() * len(batch)
            if on_batch:
                on_batch()
        rows = sum(len(batch) for batch in batches)
        return {name: float(total) / rows for name, total in totals.items()}

    def fit(
        self,
        x,
        y,
        *,
        batch_size: int = 32,
        epochs: int = 10,
        validation_split: float = 0.0,
        on_batch: Callable[[], None] | None = None,
        on_progress: Callable[..., None] | None = None,
        seed: int | None = _SEED,
    ) -> None:
        """Train on the rows of ``x``, keeping a share of them aside to measure progress.

        ``seed`` fixes which rows are kept aside, the order of the batches and the dropout,
        so that a run can be repeated; None picks new ones on every run.
        ``on_progress`` gets ``done`` and ``total`` batches, the ``epoch`` of ``epochs``, the
        ``scores`` of the last whole one, the ``history`` of those before (see ``epochs_shown``),
        and about how many seconds are ``left`` after that.
        """
        if not self.loss:
            raise ValueError("Connect a Network Compiler before the fitter")
        batch_size, epochs, share = int(batch_size), int(epochs), float(validation_split or 0)
        if batch_size < 1 or epochs < 1:
            raise ValueError("batch_size and epochs must be above 0")
        if not 0 <= share < 1:
            raise ValueError("validation_split must be at least 0 and below 1")
        x, y = self._inputs(x), self._targets(y)
        if len(x) != len(y):
            raise ValueError(pair_problem(len(x), len(y)))

        seed = None if seed is None else int(seed)
        shuffle = np.random.default_rng(seed)
        rows = shuffle.permutation(len(x))
        held = int(len(x) * share)
        validation, training = rows[:held], rows[held:]

        target = pick_device(training=True)
        started = time.monotonic()
        history = []
        shown = None
        done = 0
        total = epochs * (
            len(_split(training, batch_size))
            + (len(_split(validation, _PREDICT_BATCH)) if held else 0)
        )

        def after_batch() -> None:
            nonlocal done
            done += 1
            if on_batch:
                on_batch()
            if on_progress:
                each = (time.monotonic() - started) / done
                on_progress(
                    done=done,
                    total=total,
                    epoch=min(len(history) + 1, epochs),
                    epochs=epochs,
                    scores=history[-1] if history else None,
                    history=shown,
                    left=round(each * (total - done)) if history else None,
                )

        try:
            if seed is not None:
                torch.manual_seed(seed)  # for dropout
            module = self._module(target, draw=True)
            optimizer = OPTIMIZERS[self.optimizer](module.parameters())
            for _ in range(epochs):
                module.train()
                batches = _split(shuffle.permutation(training), batch_size)
                scores = self._pass(module, x, y, batches, target, optimizer, after_batch)
                if not np.isfinite(scores["loss"]):
                    raise ValueError(
                        "Training broke down: the loss is no longer a number. Check X for "
                        "missing values, and scale it if its numbers are large"
                    )
                if held:
                    module.eval()
                    with torch.no_grad():
                        batches = _split(validation, _PREDICT_BATCH)
                        checked = self._pass(module, x, y, batches, target, on_batch=after_batch)
                    scores |= {f"val_{name}": value for name, value in checked.items()}
                # Four digits, not four decimals: a small loss would look as if it stopped changing.
                history.append({name: float(f"{value:.4g}") for name, value in scores.items()})
                shown = epochs_shown(history)
            self._keep(module)
        except torch.cuda.OutOfMemoryError:
            raise ValueError(
                "The GPU ran out of memory. Use a smaller batch_size, or choose the CPU in the settings"
            ) from None
        finally:
            module = optimizer = None
            _release(target)
        self.training = {
            "device": device_name(target),
            "seconds": round(time.monotonic() - started, 1),
            "rows": len(training),
            "epochs": history,
        }

    # ── Using it ──

    def _run(self, x, until: int | None = None) -> np.ndarray:
        x = self._inputs(x)
        if not len(x):
            raise ValueError("X is empty")
        target = pick_device()
        try:
            module = self._module(target).eval()
            with torch.inference_mode():
                return np.concatenate(
                    [
                        module(torch.from_numpy(x[i : i + _PREDICT_BATCH]).to(target), until)
                        .cpu()
                        .numpy()
                        for i in range(0, len(x), _PREDICT_BATCH)
                    ]
                )
        finally:
            module = None
            _release(target)

    def predict(self, x) -> np.ndarray:
        """The last layer's output: one row per row of X, probabilities for a classifier."""
        return self._run(x)

    def features(self, x, layer: str = "last_hidden") -> np.ndarray:
        """What the network has computed before its final layers, one flat row per row of X."""
        kinds = [item.kind for item in self.layers]
        if layer == "last_hidden":
            dense = [i for i, kind in enumerate(kinds) if kind == "Dense"]
            until = dense[-1] if dense else 0
            if not until:
                raise ValueError("The network has no layers before its last Dense layer")
        elif layer == "flatten":
            if "Flatten" not in kinds:
                raise ValueError("The network has no Flatten layer. Choose last_hidden")
            until = kinds.index("Flatten") + 1
        else:
            raise ValueError(f"Unknown layer '{layer}'. Choose last_hidden or flatten")
        out = self._run(x, until)
        return out.reshape(len(out), -1)


def as_network(value) -> Network:
    """Check that a loaded artifact is a network this version can use."""
    if isinstance(value, Network):
        return value
    if isinstance(value, str):  # how a failed load is reported
        raise ValueError(value)
    if value is None:
        raise ValueError("The network has no result yet. Run the node it comes from first")
    raise ValueError(f"A neural network is needed here, not {type(value).__name__}")
