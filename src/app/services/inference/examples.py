"""The golden set of an inference flow: examples whose answers the user knows.

A version is tried with them before it is published, and compared with the version in use. An
answer is kept as the user wrote it, and looked up in the classes of each version: the numbers of
the classes can change with a new training, and their names in the Response.
"""

import base64
import os
import random
import shutil
import zipfile
from types import SimpleNamespace
from typing import Any

import pandas as pd

from app.core.ids import new_id
from app.core.storage import examples_dir
from app.db.sql.models.inference_example import InferenceExample
from app.engine.exceptions import DataLoadError, ValidationError
from app.engine.images import MAX_FILE_BYTES, UNREADABLE, choose_images, read_image, sample_of_file
from app.engine.other.inference import takes_image
from app.engine.repositories import saved
from app.engine.repositories.db import get_sync_session

from .answer import Answerer

# Few enough that publishing stays fast.
MAX_IMAGES, MAX_ROWS = 200, 1000
_AT_ONCE = 32  # images are answered in parts, as a network needs memory for each
_SEED = 42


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
    """For each example what was ``said``, and if it is ``right`` or how far ``off`` it is."""
    step = _AT_ONCE if takes_image(answerer.columns) else MAX_ROWS
    made = []
    for start in range(0, len(examples), step):
        made += answerer.respond(_rows(answerer, examples[start : start + step]))
    if answerer.classes is not None:
        classes = _Classes(answerer)
        judged = []
        for example, answer in zip(examples, made, strict=True):
            value = str(answer["value"])
            right = classes.find(example.answer) == value
            judged.append({"said": classes.names.get(value, value), "right": right})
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


def _from_zip(path: str, column: dict, room: int, folder: str) -> tuple[list, int, int]:
    """The images are put in ``folder``. Also how many cannot be read, and how many there are."""
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise DataLoadError("This is not a zip file that can be read") from None
    with archive:
        everything = choose_images(archive.namelist(), 0)
        if not everything:
            raise ValidationError(["The zip needs a folder of images for each right answer"])
        # The same number of each class, so that a large one does not hide the others.
        groups: dict[str, list[str]] = {}
        for label, name in everything:
            groups.setdefault(label, []).append(name)
        pick = random.Random(_SEED)
        for names in groups.values():
            if len(everything) > room:
                pick.shuffle(names)
        turns = [
            (label, names[i])
            for i in range(max(map(len, groups.values())))
            for label, names in groups.items()
            if i < len(names)
        ]
        made, skipped = [], 0
        for label, name in turns:
            if len(made) == room:
                break
            try:
                if archive.getinfo(name).file_size > MAX_FILE_BYTES:
                    raise ValueError(UNREADABLE)
                content = archive.read(name)
                read_image(content, column["shape"])
            except (ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
                skipped += 1
                continue
            example = SimpleNamespace(
                row=None, name=name.replace("\\", "/")[-255:], answer=label, id=new_id()
            )
            example.path = os.path.join(folder, example.id)
            with open(example.path, "wb") as file:
                file.write(content)
            made.append(example)
    return made, skipped, len(everything)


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


def add(flow_id: str, answerer: Answerer, path: str, extension: str, answer: str) -> dict:
    """Add those in a file. They are answered first, so nothing is kept that cannot be."""
    image = takes_image(answerer.columns)
    if image != (extension == ".zip"):
        wanted = "a zip file with a folder of images for each right answer"
        raise ValidationError(
            [f"This flow takes {wanted if image else 'a CSV, TSV or Excel file'}"]
        )
    limit = limit_of(answerer.columns)
    here = of_flow(flow_id)
    if here:
        _rows(answerer, here)  # those of another kind must go first
    room = limit - len(here)
    if room <= 0:
        raise ValidationError([f"There are {limit} examples already. Delete some first"])

    folder = examples_dir(flow_id)
    made: list = []
    try:
        if image:
            os.makedirs(folder, exist_ok=True)
            made, skipped, count = _from_zip(path, answerer.columns[0], room, folder)
        else:
            made, skipped = _from_table(path, extension, answerer.columns, answer)
            count = len(made) + skipped
            if len(made) > room:
                chosen = sorted(random.Random(_SEED).sample(range(len(made)), room))
                made = [made[i] for i in chosen]
        if not made:
            raise ValidationError(["There is no example in this file that can be used"])
        _refuse_unknown(answerer, made)
        judge(answerer, made)
        with get_sync_session() as session:
            session.add_all(
                InferenceExample(
                    id=getattr(e, "id", None) or new_id(),
                    project_id=flow_id,
                    row=e.row,
                    name=e.name,
                    answer=e.answer,
                )
                for e in made
            )
            session.commit()
    except BaseException:
        for example in made:
            if hasattr(example, "path"):
                _remove(example.path)
        raise
    return {"added": len(made), "skipped": skipped, "left_out": count - len(made) - skipped}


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
                id=new_id(), project_id=to_id, row=e.row, name=e.name, answer=e.answer
            )
            if e.row is None and os.path.exists(file_of(e)):
                os.makedirs(examples_dir(to_id), exist_ok=True)
                shutil.copyfile(file_of(e), file_of(made))
            session.add(made)
        session.commit()
