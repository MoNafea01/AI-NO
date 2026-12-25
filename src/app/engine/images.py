"""Image datasets: a folder, or a zip file, with one subfolder of images per class."""

import base64
import hashlib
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
MAX_FILE_BYTES = 50 * 1024 * 1024
_MAX_ARRAY_BYTES = 4 * 1024**3
_SEED = 42


_SAMPLE_SIDE = 256


class ImageSet(NamedTuple):
    images: np.ndarray  # rows × size × size × 3, from 0 to 1
    labels: np.ndarray  # positions in ``classes``
    classes: list[str]
    unreadable: int
    marks: np.ndarray  # the fingerprint of each file, see ``seen.py``


def mark(content: bytes) -> int:
    """The fingerprint of a file, or of what stands for a row of a table: see ``seen.py``."""
    return int.from_bytes(hashlib.sha256(content).digest()[:8], "big")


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


def _pixels(content: bytes, width: int, height: int, mode: str = "RGB", formats=None) -> np.ndarray:
    """An image as the models are given it. Training and requests must resize in one way."""
    from PIL import Image

    with Image.open(io.BytesIO(content), formats=formats) as image:
        image.draft(mode, (width, height))  # decodes large JPEGs much faster
        image = image.convert(mode).resize((width, height), Image.Resampling.BILINEAR)
        return np.asarray(image, dtype=np.uint8)


def choose_images(
    names: list[str], per_class: int, seed: int | None = _SEED
) -> list[tuple[str, str]]:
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
    on_part: Callable[[int, int], None] | None = None,
    seed: int | None = _SEED,
) -> ImageSet:
    """Read a folder or zip file of class folders; ``per_class`` 0 means every image.

    ``seed`` picks which images are kept when there are more than ``per_class``.
    ``on_part`` gets how many images were read, and of how many.
    """
    size, per_class = int(size), int(per_class or 0)
    if not 8 <= size <= 1024:
        raise ValueError("image_size must be from 8 to 1024")

    archive = None if os.path.isdir(path) else zipfile.ZipFile(path)
    lock = threading.Lock()
    try:
        chosen = choose_images(
            archive.namelist() if archive else _list_folder(path), per_class, seed
        )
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
                    return f.read(MAX_FILE_BYTES)
            if archive.getinfo(name).file_size > MAX_FILE_BYTES:
                raise ValueError("too large")
            with lock:
                return archive.read(name)

        def decode(item: tuple[str, str]) -> tuple[np.ndarray, int] | None:
            try:
                file = content(item[1])
                return _pixels(file, size, size), mark(file)
            except Exception:  # a broken image must not spoil the rest
                return None

        images = np.empty((len(chosen), size, size, 3), dtype=np.float32)
        kept: list[str] = []
        marks: list[int] = []
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for start in range(0, len(chosen), 64):  # in parts, so that it can be cancelled
                part = chosen[start : start + 64]
                for (label, _), decoded in zip(part, pool.map(decode, part)):
                    if decoded is not None:
                        images[len(kept)] = decoded[0] / np.float32(255)
                        kept.append(label)
                        marks.append(decoded[1])
                if on_part:
                    on_part(start + len(part), len(chosen))
    finally:
        if archive:
            archive.close()

    if not kept:
        raise ValueError("none of the images could be read")
    classes = sorted(set(kept))
    number = {label: i for i, label in enumerate(classes)}
    labels = np.array([number[label] for label in kept], dtype=np.int64)
    unreadable = len(chosen) - len(kept)
    return ImageSet(images[: len(kept)], labels, classes, unreadable, np.array(marks, np.uint64))


# ── The images of requests ────────────────────────────────────────────

_FORMATS = ("JPEG", "PNG", "BMP", "GIF", "WEBP")
UNREADABLE = "it is not an image that can be read (JPEG, PNG, BMP, GIF or WebP)"


def read_image(image: bytes | str, shape: list[int]) -> np.ndarray:
    """The content of a file, or that in base64, as ``height × width × channels`` from 0 to 1.

    A ``ValueError`` if it is something else.
    """
    height, width, channels = shape
    try:
        if isinstance(image, str):  # a page has it as "data:image/png;base64,..."
            image = base64.b64decode(image.rpartition(",")[2], validate=True)
        pixels = _pixels(image, width, height, "L" if channels == 1 else "RGB", _FORMATS)
    except Exception as e:  # the libraries of the formats have errors of their own
        raise ValueError(UNREADABLE) from e
    return (pixels / np.float32(255)).reshape(shape)


def _as_sample(image) -> str:
    from PIL import Image

    image.thumbnail((_SAMPLE_SIDE, _SAMPLE_SIDE), Image.Resampling.BILINEAR)
    file = io.BytesIO()
    image.save(file, "JPEG", quality=95)
    return base64.b64encode(file.getvalue()).decode()


def sample_of_file(content: bytes) -> str:
    """An image file made small enough to be kept in a node, in base64."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(content), formats=_FORMATS) as image:
            return _as_sample(image.convert("RGB"))
    except Exception as e:
        raise ValueError(UNREADABLE) from e


def file_of_pixels(pixels: np.ndarray) -> bytes:
    """An image file from which ``read_image`` gives the same pixels."""
    from PIL import Image

    whole = np.rint(pixels * 255).astype(np.uint8)
    file = io.BytesIO()
    Image.fromarray(whole[..., 0] if whole.shape[-1] == 1 else whole).save(file, "PNG")
    return file.getvalue()


def sample_of_pixels(pixels: np.ndarray) -> str:
    """The same, from ``height × width × channels``."""
    from PIL import Image

    whole = np.rint(pixels * 255).astype(np.uint8)
    return _as_sample(Image.fromarray(whole[..., 0] if whole.shape[-1] == 1 else whole))
