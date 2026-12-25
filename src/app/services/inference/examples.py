"""The golden set of an inference flow: examples whose answers the user knows.

A version is tried with them before it is published, and compared with the version in use. An
answer is kept as the user wrote it, and looked up in the classes of each version: the numbers of
the classes can change with a new training, and their names in the Response.
"""

import base64
import json
import os
import random
import shutil
import zipfile
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

from app.core.ids import new_id
from app.core.storage import examples_dir
from app.db.sql.models.inference_example import InferenceExample
from app.engine import seen
from app.engine.exceptions import DataLoadError, ValidationError
from app.engine.images import (
    MAX_FILE_BYTES,
    UNREADABLE,
    choose_images,
    file_of_pixels,
    mark,
    read_image,
    sample_of_file,
)
from app.engine.other.inference import takes_image
from app.engine.repositories import saved
from app.engine.repositories.db import get_sync_session

from .answer import Answerer
from .held_out import held_out

# Few enough that publishing stays fast.
MAX_IMAGES, MAX_ROWS = 200, 1000
_AT_ONCE = 32  # images are answered in parts, as a network needs memory for each
_SEED = 42
FROM_TRAINING = " of the data"  # how the names of those end


def limit_of(columns: list[dict]) -> int:
    return MAX_IMAGES if takes_image(columns) else MAX_ROWS


def of_flow(flow_id: str) -> list[InferenceExample]:
    """In the order they were added."""
    with get_sync_session() as session:
        mine = session.query(InferenceExample).filter_by(project_id=flow_id)
        return mine.order_by(InferenceExample.id).all()


def file_of(example) -> str:
    return os.path.join(examples_dir(example.project_id), example.id)


def small_image(flow_id: str, example_id: str) -> bytes | None:
    with get_sync_session() as session:
        mine = session.query(InferenceExample).filter_by(project_id=flow_id, id=example_id)
        example = mine.first()
    if example is None or example.row is not None or not os.path.exists(file_of(example)):
        return None
    with open(file_of(example), "rb") as file:
        return base64.b64decode(sample_of_file(file.read()))


# ── Answers ──


def _key(answer: Any) -> str:
    """The same for 1, "1" and 1.0, which files do not tell apart, and in any case."""
    text = str(answer).strip()
    try:
        number = float(text)
        return str(int(number)) if number.is_integer() else str(number)
    except (ValueError, OverflowError):
        return text.casefold()


def trained_names(source) -> dict[str, str]:
    """What the classes are called in the data that the model of a Trained node was trained on."""
    about = getattr(source, "saved", None) or {}  # a version from before 0.8.0 has none
    return saved.class_names(SimpleNamespace(trained_on=about.get("trained_on")))


class _Classes:
    """What a flow can answer, by all that the user can call it."""

    def __init__(self, answerer: Answerer):
        source = answerer.steps[-1][1]
        trained = trained_names(source)
        self.names = {**trained, **answerer.names}
        classes = [str(c) for c in answerer.classes or []]
        self._by = {_key(c): c for c in classes}
        for names in (trained, answerer.names):
            self._by |= {_key(name): c for c, name in names.items() if c in classes}
        self.shown = [self.names.get(c, c) for c in classes]

    def find(self, answer: Any) -> str | None:
        return self._by.get(_key(answer))


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if abs(number) < float("inf") else None  # not for NaN either


def _rows(answerer: Answerer, examples: list) -> list[list]:
    if takes_image(answerer.columns):
        if any(e.row is not None for e in examples):
            raise ValidationError(["They are rows of a table, but the flow takes an image"])
        rows = []
        for e in examples:
            try:
                with open(e.path if hasattr(e, "path") else file_of(e), "rb") as file:
                    rows.append([file.read()])
            except FileNotFoundError:
                raise ValidationError([f"The image {e.name} is missing. Delete it"]) from None
        return rows
    if any(e.row is None for e in examples):
        raise ValidationError(["They are images, but the flow takes the columns of a table"])
    names = [c["name"] for c in answerer.columns]
    for name in names:
        if any(name not in e.row for e in examples):
            raise ValidationError([f"They have no column {name}, which the Request asks for"])
    return [[e.row[name] for name in names] for e in examples]


def judge(answerer: Answerer, examples: list) -> list[dict]:
    """For each example what was ``said``, and if it is ``right`` or how far ``off`` it is.

    ``wanted`` is the right class, called as in ``said``: users can write it in other ways.
    """
    step = _AT_ONCE if takes_image(answerer.columns) else MAX_ROWS
    made = []
    for start in range(0, len(examples), step):
        made += answerer.respond(_rows(answerer, examples[start : start + step]))
    if answerer.classes is not None:
        classes = _Classes(answerer)
        judged = []
        for example, answer in zip(examples, made, strict=True):
            value = str(answer["value"])
            wanted = classes.find(example.answer)
            judged.append(
                {
                    "said": classes.names.get(value, value),
                    "wanted": str(example.answer).strip()
                    if wanted is None
                    else classes.names.get(wanted, wanted),
                    "right": wanted == value,
                }
            )
        return judged
    judged = []
    for example, answer in zip(examples, made, strict=True):
        said, wanted = _number(answer["value"]), _number(example.answer)
        if said is None:
            raise ValidationError(
                ["Examples need a flow that answers with a class or with one number"]
            )
        if wanted is None:
            raise ValidationError(
                [f"The flow answers with numbers, and {example.answer} is not one"]
            )
        judged.append({"said": said, "off": abs(said - wanted)})
    return judged


def score(judged: list[dict]) -> dict:
    """``right`` of ``total``, or how far ``off`` the numbers are on average."""
    if "right" in judged[0]:
        return {"total": len(judged), "right": sum(j["right"] for j in judged)}
    return {"total": len(judged), "off": sum(j["off"] for j in judged) / len(judged)}


def is_worse(now: dict, before: dict) -> bool:
    if "right" in now and "right" in before:
        return now["right"] < before["right"]
    if "off" in now and "off" in before:
        return now["off"] > before["off"] * (1 + 1e-6) + 1e-12
    return False


def in_words(score: dict) -> str:
    if "right" in score:
        return f"{score['right']} of {score['total']} right"
    return f"off by {score['off']:.4g} on average"


# ── Which of them a model was trained on ──


def _mark_of(example, names: list[str]) -> int | None:
    """Its fingerprint, as in ``engine/seen.py``; None if it is not known."""
    if example.row is not None:
        if any(n not in example.row for n in names):
            return None
        return seen.of_row([example.row[n] for n in names])
    if example.fingerprint:
        return int(example.fingerprint, 16)
    # Kept before AI-NO knew this. One from the training is a copy, which does not tell.
    if FROM_TRAINING in (example.name or "") or not os.path.exists(file_of(example)):
        return None
    with open(file_of(example), "rb") as file:
        return mark(file.read())


def seen_in(trainings: list[np.ndarray], examples: list, columns: list[dict]) -> set[str] | None:
    """The ids of those that are in one of these trainings (``seen.read``); None if not known."""
    names = [c["name"] for c in columns]
    mine = [_mark_of(e, names) for e in examples]
    if None in mine:
        return None
    return {
        e.id
        for marks in trainings
        for e, was in zip(examples, seen.among(mine, marks), strict=True)
        if was
    }


# ── Adding ──


def _read_table(path: str, extension: str) -> pd.DataFrame:
    try:
        if extension == ".xlsx":
            table = pd.read_excel(path)
        else:
            table = pd.read_csv(path, sep="\t" if extension == ".tsv" else ",")
    except Exception as e:
        raise DataLoadError(f"This file cannot be read: {e}") from None
    table.columns = [str(c) for c in table.columns]
    return table


def _plain(value: Any, kind: str = "") -> Any:
    if pd.isna(value):
        return None
    value = value.item() if hasattr(value, "item") else value
    if kind == "text" or not isinstance(value, bool | int | float | str):
        return str(value)
    return value


def _from_table(path: str, extension: str, columns: list[dict], answer: str) -> tuple[list, int]:
    table = _read_table(path, extension)
    names = [c["name"] for c in columns]
    if missing := [n for n in names if n not in table.columns]:
        raise ValidationError([f"The file has no column {', '.join(missing)}"])
    others = [c for c in table.columns if c not in names]
    if answer and answer not in others:
        raise ValidationError([f"The file has no column {answer} besides those of the Request"])
    if not answer:
        if not others:
            raise ValidationError(["The file needs one more column, with the right answers"])
        if len(others) > 1:
            raise ValidationError(
                [f"Say which column has the right answers: {', '.join(others[:20])}"]
            )
        answer = others[0]
    made, skipped = [], 0
    kinds = {c["name"]: c["type"] for c in columns}
    for values in table[[*names, answer]].itertuples(index=False, name=None):
        wanted = _plain(values[-1])
        if wanted is None:
            skipped += 1
            continue
        row = {n: _plain(v, kinds[n]) for n, v in zip(names, values, strict=False)}
        made.append(SimpleNamespace(row=row, name=None, answer=wanted))
    return made, skipped


def _in_turns(everything: list[tuple[str, Any]], room: int) -> list[tuple[str, Any]]:
    """The same number of each class first, so that a large one does not hide the others."""
    groups: dict[str, list] = {}
    for label, item in everything:
        groups.setdefault(label, []).append(item)
    if len(everything) > room:
        pick = random.Random(_SEED)
        for items in groups.values():
            pick.shuffle(items)
    return [
        (label, items[i])
        for i in range(max(map(len, groups.values()), default=0))
        for label, items in groups.items()
        if i < len(items)
    ]


class _Found:
    """The examples in what the user gave, that are not there already and for which there is room."""

    def __init__(self, flow_id: str, here: list, room: int):
        self.made: list = []
        self.count = self.skipped = self.already = 0
        self.room = room
        self._folder = examples_dir(flow_id)
        self._here = set()
        for example in here:
            if example.row is not None:
                self._here.add(_row_key(example.row))
            elif os.path.exists(file_of(example)):
                with open(file_of(example), "rb") as file:
                    self._here |= {_digest(file.read()), example.fingerprint}

    def rows(self, examples: list, skipped: int = 0) -> None:
        self.count, self.skipped = len(examples) + skipped, skipped
        new = [e for e in examples if _row_key(e.row) not in self._here]
        self.already = len(examples) - len(new)
        if len(new) > self.room:
            chosen = sorted(random.Random(_SEED).sample(range(len(new)), self.room))
            new = [new[i] for i in chosen]
        self.made = new

    def images(
        self,
        everything: list[tuple[Any, str]],
        read: Callable[[Any], tuple[bytes, str]],
        made_from: Callable[[Any], str | None] | None = None,
    ) -> None:
        """``everything`` has the answer and what ``read`` takes to give ``(content, name)``.

        ``made_from`` gives the fingerprint of the file that an image was made from, if it is not
        that file itself.
        """
        self.count = len(everything)
        os.makedirs(self._folder, exist_ok=True)
        for answer, item in _in_turns(everything, self.room):
            if len(self.made) == self.room:
                break
            try:
                content, name = read(item)
            except (ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
                self.skipped += 1
                continue
            digest = _digest(content)
            fingerprint = made_from(item) if made_from else digest
            if digest in self._here or (fingerprint and fingerprint in self._here):
                self.already += 1
                continue
            example = SimpleNamespace(row=None, name=name[-255:], answer=answer, id=new_id())
            example.fingerprint = fingerprint
            example.path = os.path.join(self._folder, example.id)
            with open(example.path, "wb") as file:
                file.write(content)
            self.made.append(example)

    def remove(self) -> None:
        for example in self.made:
            if hasattr(example, "path"):
                _remove(example.path)


def _digest(content: bytes) -> str:
    return f"{mark(content):016x}"


def _row_key(row: dict) -> str:
    """The same for 5 and 5.0."""
    same = {k: float(v) if isinstance(v, int) else v for k, v in row.items()}
    return json.dumps(same, sort_keys=True)


def _from_zip(path: str, column: dict, found: _Found) -> None:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise DataLoadError("This is not a zip file that can be read") from None

    def read(name: str) -> tuple[bytes, str]:
        if archive.getinfo(name).file_size > MAX_FILE_BYTES:
            raise ValueError(UNREADABLE)
        content = archive.read(name)
        read_image(content, column["shape"])
        return content, name.replace("\\", "/")

    with archive:
        everything = choose_images(archive.namelist(), 0)
        if not everything:
            raise ValidationError(["The zip needs a folder of images for each right answer"])
        found.images(everything, read)


def _refuse_unknown(answerer: Answerer, examples: list) -> None:
    """An answer that the flow cannot give is a mistake in the file, or in the flow."""
    if answerer.classes is None:
        return
    classes = _Classes(answerer)
    unknown = dict.fromkeys(str(e.answer) for e in examples if classes.find(e.answer) is None)
    if unknown:
        given = ", ".join(list(unknown)[:10])
        raise ValidationError(
            [f"The flow never answers with {given}. It knows: {', '.join(classes.shown[:50])}"]
        )


def _add(flow_id: str, answerer: Answerer, find: Callable[[_Found], None]) -> dict:
    """Keep what ``find`` finds. They are answered first, so nothing is kept that cannot be."""
    limit = limit_of(answerer.columns)
    here = of_flow(flow_id)
    if here:
        _rows(answerer, here)  # those of another kind must go first
    room = limit - len(here)
    if room <= 0:
        raise ValidationError([f"There are {limit} examples already. Delete some first"])
    found = _Found(flow_id, here, room)
    try:
        find(found)
        if not found.made:
            raise ValidationError(
                [
                    "All of it is in the examples already"
                    if found.already
                    else "There is no example in it that can be used"
                ]
            )
        _refuse_unknown(answerer, found.made)
        judge(answerer, found.made)
        with get_sync_session() as session:
            session.add_all(
                InferenceExample(
                    id=getattr(e, "id", None) or new_id(),
                    project_id=flow_id,
                    row=e.row,
                    name=e.name,
                    answer=e.answer,
                    fingerprint=getattr(e, "fingerprint", None),
                )
                for e in found.made
            )
            session.commit()
    except BaseException:
        found.remove()
        raise
    added = len(found.made)
    return {
        "added": added,
        "skipped": found.skipped,
        "already": found.already,
        "left_out": found.count - added - found.skipped - found.already,
    }


def add_file(flow_id: str, answerer: Answerer, path: str, extension: str, answer: str) -> dict:
    image = takes_image(answerer.columns)
    if image != (extension == ".zip"):
        wanted = "a zip file with a folder of images for each right answer"
        raise ValidationError(
            [f"This flow takes {wanted if image else 'a CSV, TSV or Excel file'}"]
        )

    def find(found: _Found) -> None:
        if image:
            _from_zip(path, answerer.columns[0], found)
        else:
            found.rows(*_from_table(path, extension, answerer.columns, answer))

    return _add(flow_id, answerer, find)


def add_one(flow_id: str, answerer: Answerer, sent: list | bytes, name: str, answer: str) -> dict:
    """What the user tried, a row or the content of an image, with the answer that is right."""
    if isinstance(sent, bytes) != takes_image(answerer.columns):
        raise ValidationError(["The version in use takes something else. Open this page again"])
    if not answer.strip():
        raise ValidationError(["Say which answer is right"])
    wanted: Any = answer.strip()
    if answerer.classes is None and (number := _number(wanted)) is not None:
        wanted = number

    def find(found: _Found) -> None:
        if isinstance(sent, bytes):
            try:
                read_image(sent, answerer.columns[0]["shape"])
            except ValueError as e:
                raise ValidationError([f"Not saved: {e}"]) from None
            found.images([(wanted, sent)], lambda content: (content, name or "Image"))
            return
        if len(sent) != len(answerer.columns):
            raise ValidationError([f"The row needs {len(answerer.columns)} values"])
        row = {c["name"]: value for c, value in zip(answerer.columns, sent, strict=True)}
        found.rows([SimpleNamespace(row=row, name=None, answer=wanted)])

    return _add(flow_id, answerer, find)


def add_held_out(flow_id: str, answerer: Answerer) -> dict:
    """Those that the training kept apart from the model."""
    data, answers, rows, marks = held_out(flow_id, answerer)
    columns = answerer.columns
    image = takes_image(columns)
    if (data.ndim == 4) != image or (not image and data.shape[1:] != (len(columns),)):
        raise ValidationError(["The Request does not have the columns of the training data"])

    def find(found: _Found) -> None:
        known = [(answers[i], int(i)) for i in rows if not pd.isna(answers[i])]
        if image:
            found.images(
                known,
                lambda i: (file_of_pixels(data[i]), f"Image {i + 1}{FROM_TRAINING}"),
                lambda i: None if marks is None else f"{int(marks[i]):016x}",
            )
            found.count, found.skipped = len(rows), found.skipped + len(rows) - len(known)
            return
        made = []
        for answer, i in known:
            values = zip(columns, data[i], strict=True)
            row = {c["name"]: _plain(value, c["type"]) for c, value in values}
            made.append(SimpleNamespace(row=row, name=f"Row {i + 1}{FROM_TRAINING}", answer=answer))
        found.rows(made, len(rows) - len(known))

    return _add(flow_id, answerer, find)


def answers_of(answerer: Answerer) -> list[str] | None:
    """What can be the right answer, as the user calls it; None if the flow gives numbers."""
    return None if answerer.classes is None else _Classes(answerer).shown


def _remove(path: str) -> None:
    if os.path.exists(path):
        os.remove(path)


def delete(flow_id: str, example_id: str | None = None) -> int:
    """One of them, or all."""
    with get_sync_session() as session:
        mine = session.query(InferenceExample).filter_by(project_id=flow_id)
        if example_id:
            mine = mine.filter_by(id=example_id)
        gone = mine.all()
        for example in gone:
            session.delete(example)
        session.commit()
    for example in gone:
        if example.row is None:
            _remove(file_of(example))
    return len(gone)


def copy(flow_id: str, to_id: str) -> None:
    """Give another flow the same examples."""
    with get_sync_session() as session:
        for e in of_flow(flow_id):
            made = InferenceExample(
                id=new_id(),
                project_id=to_id,
                row=e.row,
                name=e.name,
                answer=e.answer,
                fingerprint=e.fingerprint,
            )
            if e.row is None and os.path.exists(file_of(e)):
                os.makedirs(examples_dir(to_id), exist_ok=True)
                shutil.copyfile(file_of(e), file_of(made))
            session.add(made)
        session.commit()
