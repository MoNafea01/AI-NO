"""Image datasets: a folder, or a zip file, with one subfolder of images per class."""

import io
import os
import random
import threading
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import numpy as np

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
_MAX_FILE_BYTES = 50 * 1024 * 1024
_MAX_ARRAY_BYTES = 4 * 1024**3
_SEED = 42


class ImageSet(NamedTuple):
    images: np.ndarray  # rows × size × size × 3, from 0 to 1
    labels: np.ndarray  # positions in ``classes``
    classes: list[str]
    unreadable: int


def is_image_set(path: str) -> bool:
    return os.path.isdir(path) or path.lower().endswith(".zip")


def _class_of(name: str) -> str | None:
    """The folder an image is directly in; None for files that are not images of a class."""
    *folders, file = name.replace("\\", "/").split("/")
    if not folders or file.startswith(".") or "__MACOSX" in folders:
        return None
    return folders[-1] if os.path.splitext(file)[1].lower() in EXTENSIONS else None


def has_classes(names: list[str]) -> bool:
    """Whether these files are images in a folder for each class."""
    return any(map(_class_of, names))


def _list_folder(root: str) -> list[str]:
    return [
        os.path.relpath(os.path.join(folder, file), root)
        for folder, _, files in os.walk(root)
        for file in files
    ]


def _choose(names: list[str], per_class: int, seed: int | None = _SEED) -> list[tuple[str, str]]:
    """``(class, name)`` pairs, with at most ``per_class`` random images of each class."""
    groups: dict[str, list[str]] = {}
    for name in sorted(names):
        if label := _class_of(name):
            groups.setdefault(label, []).append(name)
    pick = random.Random(seed)
    chosen = []
    for label in sorted(groups):
        files = groups[label]
        if 0 < per_class < len(files):
            files = sorted(pick.sample(files, per_class))
        chosen += [(label, name) for name in files]
    return chosen


def load_images(
    path: str,
    size: int,
    per_class: int = 0,
    on_image: Callable[[], None] | None = None,
    seed: int | None = _SEED,
) -> ImageSet:
    """Read a folder or zip file of class folders; ``per_class`` 0 means every image.

    ``seed`` picks which images are kept when there are more than ``per_class``.
    """
    from PIL import Image

    size, per_class = int(size), int(per_class or 0)
    if not 8 <= size <= 1024:
        raise ValueError("image_size must be from 8 to 1024")

    archive = None if os.path.isdir(path) else zipfile.ZipFile(path)
    lock = threading.Lock()
    try:
        chosen = _choose(archive.namelist() if archive else _list_folder(path), per_class, seed)
        if not chosen:
            raise ValueError(
                "no images found. It needs one folder of images per class, or the X and y of a Data Loader"
            )
        total = len(chosen) * size * size * 3 * 4
        if total > _MAX_ARRAY_BYTES:
            raise ValueError(
                f"{len(chosen)} images of {size} × {size} need {total / 1024**3:.1f} GB of memory. "
                "Choose a smaller image_size, or limit images_per_class"
            )

        def content(name: str) -> bytes:
            if archive is None:
                with open(os.path.join(path, name), "rb") as f:
                    return f.read(_MAX_FILE_BYTES)
            if archive.getinfo(name).file_size > _MAX_FILE_BYTES:
                raise ValueError("too large")
            with lock:
                return archive.read(name)

        def decode(item: tuple[str, str]) -> np.ndarray | None:
            try:
                with Image.open(io.BytesIO(content(item[1]))) as image:
                    image.draft("RGB", (size, size))  # decodes large JPEGs much faster
                    image = image.convert("RGB").resize((size, size), Image.Resampling.BILINEAR)
                    return np.asarray(image, dtype=np.uint8)
            except Exception:  # a broken image must not spoil the rest
                return None

        images = np.empty((len(chosen), size, size, 3), dtype=np.float32)
        kept: list[str] = []
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for start in range(0, len(chosen), 64):  # in parts, so that it can be cancelled
                part = chosen[start : start + 64]
                for (label, _), pixels in zip(part, pool.map(decode, part)):
                    if pixels is not None:
                        images[len(kept)] = pixels / np.float32(255)
                        kept.append(label)
                if on_image:
                    on_image()
    finally:
        if archive:
            archive.close()

    if not kept:
        raise ValueError("none of the images could be read")
    classes = sorted(set(kept))
    number = {label: i for i, label in enumerate(classes)}
    labels = np.array([number[label] for label in kept], dtype=np.int64)
    return ImageSet(images[: len(kept)], labels, classes, len(chosen) - len(kept))
