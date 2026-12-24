"""Built-in datasets that scikit-learn does not have. Each one has its licence beside it."""

from pathlib import Path

import numpy as np
from sklearn.utils import Bunch

# Zalando's names, in the order of the labels.
_CLOTHES = (
    ["T-shirt/top", "Trouser", "Pullover", "Dress", "Coat"]
    + ["Sandal", "Shirt", "Sneaker", "Bag", "Ankle boot"]
)  # fmt: skip


def load_fashion_mnist() -> Bunch:
    """2000 grey photos of clothes, 28 × 28: the first 200 of each class in the test set.

    From https://github.com/zalandoresearch/fashion-mnist
    """
    with np.load(Path(__file__).with_name("fashion_mnist.npz"), allow_pickle=False) as file:
        images, labels = file["images"], file["labels"]
    return Bunch(
        data=(images.astype(np.float32) / 255)[..., np.newaxis],  # rows × 28 × 28 × 1, from 0 to 1
        target=labels.astype(np.int64),
        target_names=_CLOTHES,
    )
