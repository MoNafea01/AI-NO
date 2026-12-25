"""The images of a folder or zip file, to look at before anything runs. See ``images.py``."""

from __future__ import annotations

import base64
import io
import os
import zipfile
from concurrent.futures import ThreadPoolExecutor

from .images import EXTENSIONS, MAX_FILE_BYTES, _class_of, _list_folder, is_image_set

PAGE = 24
_SIDE = 180
# With more classes than this, the others show their images once they are chosen.
_CLASSES_WITH_IMAGES = 12
_OF_EACH = 4


class _Files:
    """The files by class. A ``ValueError`` if there are no images in folders."""

    def __init__(self, path: str):
        if not is_image_set(path):
            raise ValueError("Only a zip file or a folder has images")
        self.path = path
        self.archive = None
        if not os.path.isdir(path):
            try:
                self.archive = zipfile.ZipFile(path)
            except (zipfile.BadZipFile, OSError) as e:
                raise ValueError("The zip file cannot be read") from e
        names = self.archive.namelist() if self.archive else _list_folder(path)
        self.classes: dict[str, list[str]] = {}
        self.outside = 0  # images that no class has, so training does not use them
        for name in sorted(names):
            if label := _class_of(name):
                self.classes.setdefault(label, []).append(name)
            elif "/" not in name and "\\" not in name and not name.startswith("."):
                self.outside += os.path.splitext(name)[1].lower() in EXTENSIONS
        if not self.classes:
            self.close()
            raise ValueError("There are no images in it. It needs one folder of images per class")

    def close(self) -> None:
        if self.archive:
            self.archive.close()

    def _content(self, name: str) -> bytes | None:
        if self.archive is None:
            path = os.path.join(self.path, name)
            if os.path.getsize(path) > MAX_FILE_BYTES:
                return None
            with open(path, "rb") as file:
                return file.read()
        if self.archive.getinfo(name).file_size > MAX_FILE_BYTES:
            return None
        return self.archive.read(name)

    def small(self, names: list[str]) -> list[dict]:
        """Each with its ``image`` in base64, or null if it cannot be read."""
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            # Only a few are held at a time, as each may be large.
            made = []
            for start in range(0, len(names), 8):
                contents = [self._read(name) for name in names[start : start + 8]]
                made += pool.map(_small, contents)
        return [
            {"name": name.replace("\\", "/"), "image": image}
            for name, image in zip(names, made, strict=True)
        ]

    def _read(self, name: str) -> bytes | None:
        try:
            return self._content(name)
        except Exception:  # a damaged or encrypted file must not hide the others
            return None


def _small(content: bytes | None) -> str | None:
    from PIL import Image

    if content is None:
        return None
    try:
        with Image.open(io.BytesIO(content)) as image:
            image.draft("RGB", (_SIDE, _SIDE))  # decodes large JPEGs much faster
            image = image.convert("RGB")
            image.thumbnail((_SIDE, _SIDE), Image.Resampling.BILINEAR)
            file = io.BytesIO()
            image.save(file, "JPEG", quality=80)
            return base64.b64encode(file.getvalue()).decode()
    except Exception:
        return None


def classes_of(path: str) -> dict:
    """How many images each class has, and a few from all over it."""
    files = _Files(path)
    try:
        some = {}
        for label, names in list(files.classes.items())[:_CLASSES_WITH_IMAGES]:
            step = max(1, len(names) / _OF_EACH)
            some[label] = [names[int(i * step)] for i in range(min(_OF_EACH, len(names)))]
        small = iter(files.small([name for names in some.values() for name in names]))
        return {
            "outside": files.outside,
            "classes": [
                {
                    "name": label,
                    "count": len(names),
                    "images": [next(small) for _ in some.get(label, [])],
                }
                for label, names in files.classes.items()
            ],
        }
    finally:
        files.close()


def images_of(path: str, label: str, start: int) -> dict:
    """A page of the images of a class."""
    files = _Files(path)
    try:
        names = files.classes.get(label, [])
        return {"count": len(names), "images": files.small(names[start : start + PAGE])}
    finally:
        files.close()
