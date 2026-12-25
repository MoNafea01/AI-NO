"""The golden set of an inference flow: added from files, and tried before each version."""

import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest
from sklearn.datasets import load_diabetes, load_iris
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from app.engine.images import load_images, read_image

from .test_endpoints import _clean_tables, _publish, make_flow, server  # noqa: F401 - fixtures
from .test_images_and_networks import _images_zip, _network, _with_images
from .test_inference_draft import _create, _iris


async def _send(flow, content, name="mine.csv", answer=""):
    if isinstance(content, pd.DataFrame):
        content = content.to_csv(index=False).encode()
    at = f"/api/v1/inference/{flow.pid}/examples"
    return await flow.c.post(at, params={"answer": answer}, files={"file": (name, content)})


async def _get(flow, tail=""):
    r = await flow.c.get(f"/api/v1/inference/{flow.pid}/{tail}")
    assert r.status_code == 200, r.text
    return r.json()


async def _table(flow, rows, answers) -> pd.DataFrame:
    columns = (await flow.get("Request"))["params"]["columns"]
    table = pd.DataFrame(rows, columns=[c["name"] for c in columns])
    table["kind"] = answers
    return table


async def test_versions_are_compared_with_the_same_examples(make_flow):  # noqa: F811
    training, flow = await make_flow()
    data = load_iris()
    table = await _table(flow, data.data, data.target_names[data.target])
    table = table.iloc[::3].reset_index(drop=True)  # 50 of the three kinds
    assert await _get(flow, "examples/tried") == {
        "problem": None,
        "now": None,
        "before": None,
        "answers": {},
    }
    assert (await _get(flow, "check"))["tried"] is None
    first = await _publish(flow)
    assert first["score"] is None

    # Mistakes in the file are named, and then nothing is kept.
    for wrong, why in (
        (table.drop(columns="kind"), "one more column"),
        (table.assign(more=1), "Say which column"),
        (table.iloc[:, 1:], "no column"),
        (table.assign(kind="tulip"), "never answers with tulip. It knows: setosa"),
        (table.assign(**{table.columns[0]: "tall"}), "must be a number"),
        (table.iloc[:0], "no example"),
    ):
        r = await _send(flow, wrong)
        assert r.status_code == 400 and why in r.json()["detail"], r.text
    assert (await _send(flow, b"", "a.exe")).status_code == 400
    assert (await _send(flow, _images_zip(), "a.zip")).status_code == 400
    assert await _get(flow, "examples") == []

    # A class by its name in any case or by its number, and one row that says nothing.
    table["kind"] = table["kind"].str.upper()
    table.loc[0, "kind"] = "0"
    table.loc[1, "kind"] = None
    r = await _send(flow, table.assign(more=1), answer="kind")
    assert r.status_code == 201, r.text
    assert r.json() == {"added": 49, "skipped": 1, "already": 0, "left_out": 0}
    shown = await _get(flow, "examples")
    assert shown[0]["answer"] == "0" and shown[1]["answer"] == "SETOSA" and len(shown) == 49

    tried = await _get(flow, "examples/tried")
    good = tried["now"]["right"]
    assert tried["now"]["total"] == 49 and good > 44
    assert tried["before"] == {"number": 1, **tried["now"]}
    assert tried["answers"][shown[1]["id"]] == {
        "said": "setosa",
        "right": True,
        "before": {"said": "setosa", "right": True},
    }

    # Trained on few rows it is worse: publishing says so, and the user decides.
    await training.put("split", params={"test_size": 0.96, "random_state": 1})
    await training.run()
    here = f"/api/v1/inference/from-training?project_id={training.pid}&workflow_id={training.wid}"
    body = {"node_id": training.ids["predict"], "flow_id": flow.pid}
    assert (await flow.c.put(here, json=body)).status_code == 200
    # Other names in the Response do not change what is right.
    await flow.put("Response", params={"names": {"0": "Iris S", "1": "Iris Ve", "2": "Iris Vi"}})
    check = await _get(flow, "check")
    now, before = check["tried"]["now"], check["tried"]["before"]
    assert before == {"number": 1, "total": 49, "right": good} and 0 < now["right"] < good
    worse = f"worse with your examples than version 1: {now['right']} of 49 right, not {good} of 49"
    assert any(worse in w for w in check["warnings"])
    at = f"/api/v1/inference/{flow.pid}"
    r = await flow.c.post(f"{at}/publish", json={})
    assert r.status_code == 409 and "worse" in r.text
    r = await flow.c.post(f"{at}/publish", json={"anyway": True})
    assert r.status_code == 201 and r.json()["score"] == now
    assert [v["score"] for v in await _get(flow, "versions")] == [
        now,
        {"total": 49, "right": good},
    ]

    # Back at the first version, the comparison is with that one.
    await flow.c.patch(f"{at}/endpoint", json={"version": 1})
    assert (await _get(flow, "examples/tried"))["before"]["number"] == 1

    # A copy has the same examples, and stays when they are deleted here.
    copy = (await flow.c.post(f"{at}/versions/1/copy", json={"name": "Copy"})).json()
    assert copy["score"] == {"total": 49, "right": good}
    assert (await flow.c.delete(f"{at}/examples/{shown[0]['id']}")).status_code == 200
    assert (await flow.c.delete(f"{at}/examples/{shown[0]['id']}")).status_code == 404
    assert len(await _get(flow, "examples")) == 48
    await flow.c.delete(f"{at}/examples")
    assert await _get(flow, "examples") == []
    r = await flow.c.get(f"/api/v1/inference/{copy['id']}/examples")
    assert len(r.json()) == 49


async def test_a_table_that_is_too_long_and_columns_that_change(make_flow):  # noqa: F811
    _, flow = await make_flow()
    data = load_iris()
    table = await _table(flow, np.tile(data.data, (8, 1)), np.tile(data.target, 8))
    r = await _send(flow, table.to_csv(index=False, sep="\t").encode(), "mine.tsv")
    assert r.json() == {"added": 1000, "skipped": 0, "already": 0, "left_out": 200}
    r = await _send(flow, table)
    assert r.status_code == 400 and "1000 examples already" in r.json()["detail"]
    params = (await flow.get("Request"))["params"]
    columns = [{**params["columns"][0], "name": "other"}, *params["columns"][1:]]
    await flow.put("Request", params={**params, "columns": columns})
    tried = await _get(flow, "examples/tried")
    assert "no column other" in tried["problem"] and tried["now"] is None
    check = await _get(flow, "check")
    assert check["problems"] == [] and "could not be tried" in check["warnings"][0]


async def test_a_flow_that_answers_with_numbers(make_flow):  # noqa: F811
    training = await make_flow.empty()
    await training.add("load", "data_loader", params={"dataset_name": "diabetes"})
    await training.add("model", "linear_regression")
    await training.add("fit", "model_fitter")
    await training.add("predict", "predictor")
    await training.wire(
        ("model", "model", "fit", "Model"),
        ("load", "X", "fit", "X"),
        ("load", "y", "fit", "y"),
        ("fit", "fitted_model", "predict", "Fitted Model"),
        ("load", "X", "predict", "X"),
    )
    await training.run()
    flow = await _create(training, "predict", name="Progress")
    data = load_diabetes()
    table = await _table(flow, data.data[:40], data.target[:40])
    r = await _send(flow, table.assign(kind="high"))
    assert r.status_code == 400 and "high is not one" in r.json()["detail"]
    assert (await _send(flow, table)).json()["added"] == 40
    tried = await _get(flow, "examples/tried")
    assert tried["now"]["total"] == 40 and 20 < tried["now"]["off"] < 70
    offs = [a["off"] for a in tried["answers"].values()]
    assert tried["now"]["off"] == pytest.approx(np.mean(offs))


async def test_images(make_flow, server):  # noqa: F811
    training = await make_flow.empty()
    await _with_images(training.c, training)
    await training.wire(*await _network(training))
    await training.run()
    flow = await _create(training, "fit", name="Colours")

    r = await _held_out(flow)
    assert r.status_code == 400 and "trained on all of its data" in r.json()["detail"]

    def zipped(*wrong) -> bytes:
        file = io.BytesIO(_images_zip(100))
        with zipfile.ZipFile(file, "a") as archive:
            for name in wrong:
                archive.writestr(name, b"not an image")
        return file.getvalue()

    r = await _send(flow, zipped("red/a.png", "readme.txt"), "mine.zip")
    assert r.status_code == 201, r.text
    added = r.json()
    assert added["added"] == 200 and added["added"] + added["skipped"] + added["left_out"] == 301
    shown = await _get(flow, "examples")
    counts = pd.Series([e["answer"] for e in shown]).value_counts()
    assert set(counts.index) == {"red", "green", "blue"} and counts.min() >= 66
    tried = await _get(flow, "examples/tried")
    assert tried["now"] == {"total": 200, "right": 200} and tried["before"] is None
    at = f"/api/v1/inference/{flow.pid}/examples"
    r = await flow.c.get(f"{at}/{shown[0]['id']}/image")
    assert r.status_code == 200 and r.content.startswith(b"\xff\xd8")
    kept = [p for p in server.data_dir.rglob("examples/*") if flow.pid in str(p)]
    assert len(kept) == 200
    copy = (await _publish(flow))["score"]
    assert copy == {"total": 200, "right": 200}
    await flow.c.delete(at)
    assert not any(p.exists() for p in kept)
    assert (await flow.c.get(f"{at}/{shown[0]['id']}/image")).status_code == 404
    # A class that the model does not know, and one that has no readable image.
    file = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(_images_zip(1))) as images,
        zipfile.ZipFile(file, "w") as archive,
    ):
        archive.writestr("cat/1.png", images.read("red/0.png"))
    r = await _send(flow, file.getvalue(), "mine.zip")
    assert r.status_code == 400 and "never answers with cat" in r.json()["detail"]
    assert not any(p.exists() for p in server.data_dir.rglob("examples/*"))


async def _held_out(flow):
    return await flow.c.post(f"/api/v1/inference/{flow.pid}/examples/held-out")


@pytest.mark.parametrize("whole", [False, True])
async def test_the_test_part_of_the_training(make_flow, whole):  # noqa: F811
    """Also if the data was scaled before it was split."""
    training = await make_flow.empty()
    await _iris(training, whole=whole)
    await training.run()
    flow = await _create(training, "predict", name="Iris")
    r = await _held_out(flow)
    assert r.status_code == 201, r.text
    assert r.json() == {"added": 30, "skipped": 0, "already": 0, "left_out": 0}
    data = load_iris()
    train, test = train_test_split(np.arange(150), test_size=0.2, random_state=1)
    shown = await _get(flow, "examples")
    assert [e["name"] for e in shown] == [f"Row {i + 1} of the data" for i in test]
    assert [list(e["row"].values()) for e in shown] == data.data[test].tolist()
    assert [e["answer"] for e in shown] == data.target_names[data.target[test]].tolist()
    # The score is the one that the training has for its test part.
    scaler = StandardScaler().fit(data.data if whole else data.data[train])
    model = SVC().fit(scaler.transform(data.data[train]), data.target[train])
    predicted = model.predict(scaler.transform(data.data[test]))
    right = int((predicted == data.target[test]).sum())
    assert (await _get(flow, "examples/tried"))["now"] == {"total": 30, "right": right}

    r = await _held_out(flow)
    assert r.status_code == 400 and "in the examples already" in r.json()["detail"]
    # Those of a new split may have been seen by the model that the flow has.
    await training.put("split", params={"test_size": 0.3, "random_state": 5})
    r = await _held_out(flow)
    assert r.status_code == 400 and "has changed or has not run" in r.json()["detail"]
    await training.run()
    r = await _held_out(flow)
    assert r.status_code == 400 and "trained again since" in r.json()["detail"]


async def test_a_test_part_that_cannot_be_found_again(make_flow):  # noqa: F811
    training = await make_flow.empty()
    await _iris(training)
    split = {"test_size": 0.2, "random_state": None}
    await training.put("split", params=split)
    await training.run()
    flow = await _create(training, "predict", name="Iris")
    r = await _held_out(flow)
    assert r.status_code == 400 and "another way each time" in r.json()["detail"]


async def _one(flow, answer, **sent):
    at = f"/api/v1/inference/{flow.pid}/examples/one"
    files = {"file": ("mine.png", sent.pop("file"))} if "file" in sent else None
    data = {"answer": answer, **{k: json.dumps(v) for k, v in sent.items()}}
    return await flow.c.post(at, data=data, files=files)


async def test_one_that_was_tried(make_flow):  # noqa: F811
    _, flow = await make_flow()
    row = [5.1, 3.5, 1.4, None]
    r = await _one(flow, "setosa", row=row)
    assert r.status_code == 400 and "Publish a version first" in r.json()["detail"]
    await _publish(flow)
    assert await _get(flow, "examples/answers") == {
        "classes": ["setosa", "versicolor", "virginica"]
    }
    row[3] = 0.2
    # It is for the version in use, whatever happens to the canvas since.
    params = (await flow.get("Request"))["params"]
    await flow.put("Request", params={**params, "sample": []})
    r = await _one(flow, "versicolor", row=row)
    assert r.status_code == 201 and r.json()["added"] == 1, r.text
    [shown] = await _get(flow, "examples")
    assert shown["answer"] == "versicolor" and list(shown["row"].values()) == row
    for answer, sent, why in (
        ("setosa", row, "already"),
        ("tulip", [6, 3, 4, 1], "never answers with tulip"),
        (" ", [6, 3, 4, 1], "which answer"),
        ("setosa", [6, 3], "needs 4 values"),
        ("setosa", ["a", 3, 4, 1], "must be a number"),
    ):
        r = await _one(flow, answer, row=sent)
        assert r.status_code == 400 and why in r.json()["detail"], r.text
    assert (await _one(flow, "setosa", row={"a": 1})).status_code == 422
    assert (await _one(flow, "setosa", file=b"x")).status_code == 400
    assert len(await _get(flow, "examples")) == 1


async def test_images_of_the_training_and_one_that_was_tried(make_flow, server, tmp_path):  # noqa: F811
    training = await make_flow.empty()
    await _with_images(training.c, training)
    edges = await _network(training)
    await training.add("split", "train_test_splitter", params={"test_size": 0.25})
    to = {("load", "X"): ("split", "x_train"), ("load", "y"): ("split", "y_train")}
    edges = [(*to.get(e[:2], e[:2]), *e[2:]) for e in edges]
    await training.wire(*edges, ("load", "X", "split", "X"), ("load", "y", "split", "y"))
    await training.run()
    flow = await _create(training, "fit", name="Colours")
    r = await _held_out(flow)
    assert r.status_code == 201, r.text
    assert r.json() == {"added": 9, "skipped": 0, "already": 0, "left_out": 0}
    shown = await _get(flow, "examples")
    assert {e["answer"] for e in shown} <= {"red", "green", "blue"}
    assert (await _get(flow, "examples/tried"))["now"]["total"] == 9
    # The model is given the very pixels that the training had.
    files = {int(e["name"].split()[1]): e["id"] for e in shown}
    order = train_test_split(np.arange(36), test_size=0.25, random_state=42)[1]
    (tmp_path / "shots.zip").write_bytes(_images_zip())
    loaded = load_images(str(tmp_path / "shots.zip"), 16)
    [folder] = {p.parent for p in server.data_dir.rglob("examples/*") if flow.pid in str(p)}
    for i in order:
        content = (folder / files[i + 1]).read_bytes()
        assert np.allclose(read_image(content, [16, 16, 3]), loaded.images[i], atol=1e-6)

    await _publish(flow)
    with zipfile.ZipFile(io.BytesIO(_images_zip(20))) as archive:
        photo = archive.read("green/19.png")
    r = await _one(flow, "GREEN", file=photo)
    assert r.status_code == 201, r.text
    assert (await _get(flow, "examples"))[-1]["name"] == "mine.png"
    r = await _one(flow, "green", file=photo)
    assert r.status_code == 400 and "already" in r.json()["detail"]
    r = await _one(flow, "green", file=b"no image")
    assert r.status_code == 400 and "not an image" in r.json()["detail"]
    assert len(list(folder.iterdir())) == 10
