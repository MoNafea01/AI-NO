"""The datasets that come with the app."""

import numpy as np

from app.core import catalog
from app.engine.configs.defaults import DATASETS
from app.engine.other.dataLoader import PredefinedDataLoader


def test_every_dataset_offered_can_be_loaded():
    [names] = [
        p["choices"]
        for p in catalog.component("data_loader")["parameters"]
        if p["name"] == "dataset_name"
    ]
    assert set(names) == set(DATASETS)
    for name in names:
        rows, y = PredefinedDataLoader(name, None).load()
        assert len(rows) == len(y) > 0, name


def test_fashion_mnist_is_photos_that_say_what_they_show():
    loader = PredefinedDataLoader("fashion_mnist", None)
    images, y = loader.load()
    assert images.shape == (2000, 28, 28, 1) and images.dtype == np.float32
    assert (images.min(), images.max()) == (0, 1)
    assert np.bincount(y).tolist() == [200] * 10
    assert loader.note.startswith("2000 images: 0 = T-shirt/top, 1 = Trouser")
