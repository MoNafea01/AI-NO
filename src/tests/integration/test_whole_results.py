"""All outputs of a node saved together, and a Loader that gives them back."""

import io
import json
import os
import zipfile

import numpy as np
import pytest

NODES = "/api/v1/nodes"
SPLIT = ["x_train", "x_test", "y_train", "y_test"]


async def _save(flow, key, ports, name, expected=201, **more):
    body = {"level": "workflow", "project_id": flow.pid, "workflow_id": flow.wid, **more}
    body |= {"node": flow.ids[key], "ports": ports, "name": name}
    r = await flow.c.post(f"{NODES}/saved", json=body, headers=flow.h)
    assert r.status_code == expected, r.text
    return r.json()


async def _loader(flow, key, item, **params):
    params = {"saved_id": item["id"], "outputs": item["outputs"], **params}
    await flow.add(key, "node_loader", params=params)


@pytest.fixture
async def flow(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("scaler", "standard_scaler")
    await flow.add("scale", "fit_transform_preprocessor")
    await flow.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("scaler", "preprocessor", "scale", "Fitted Preprocessor"),
        ("split", "x_train", "scale", "Data"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    return flow


async def test_a_loader_gives_all_the_outputs_that_were_saved(flow):
    from app.engine.configs.const_ import SAVING_DIR

    item = await _save(flow, "split", SPLIT, "split")
    assert (item["format"], item["kind"], item["port_type"]) == ("zip", "data", None)
    assert [(p["key"], p["type"]) for p in item["outputs"]] == [(key, "data") for key in SPLIT]
    scaled = await _save(flow, "scale", ["fitted_preprocessor", "transformed_data"], "scaled")
    assert scaled["kind"] == "model"
    assert [p["type"] for p in scaled["outputs"]] == ["fitted_preprocessor", "data"]
    assert not [f for f in os.listdir(f"{SAVING_DIR}/_saved") if f.startswith(".")]

    await _loader(flow, "split again", item)
    await _loader(flow, "scaled again", scaled)
    await flow.add("use", "preprocessor_transformer")
    await flow.wire(
        ("scaled again", "fitted_preprocessor", "use", "Fitted Preprocessor"),
        ("split again", "x_train", "use", "Data"),
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    for place in ("0:0", "0:1", "0:2", "0:3"):
        before, after = flow.data("split")[place], flow.data("split again")[place]
        np.testing.assert_array_equal(before, after)
        assert before.dtype == after.dtype  # a CSV file would not keep it
    np.testing.assert_array_equal(flow.data("use"), flow.data("scale")["0:1"])
    assert [o["port"] for o in (await flow.result("split again"))["outputs"]] == SPLIT

    # The names of the columns came along, and what was loaded can be saved again.
    again = await _save(flow, "split again", ["x_test", "y_test"], "test set")
    r = await flow.c.get(f"{NODES}/saved/{again['id']}/download", headers=flow.h)
    assert r.headers["content-disposition"].rstrip('"').endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(r.content)) as together:
        assert sorted(together.namelist()) == ["outputs.json", "x_test.csv", "y_test.csv"]
        assert together.read("x_test.csv").decode("utf-8-sig").startswith("sepal length (cm)")

    place = {"level": "user", "project_id": flow.pid, "workflow_id": flow.wid, "name": "copy"}
    r = await flow.c.post(f"{NODES}/saved/{item['id']}/copy", json=place, headers=flow.h)
    assert r.status_code == 201 and r.json()["outputs"] == item["outputs"]
    await _loader(flow, "copied", r.json())
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_each_output_has_its_kind(flow):
    scaled = await _save(flow, "scale", ["fitted_preprocessor", "transformed_data"], "scaled")
    await _loader(flow, "back", scaled)
    await flow.add("use", "preprocessor_transformer")
    await flow.wire(
        ("back", "transformed_data", "use", "Fitted Preprocessor"),
        ("back", "transformed_data", "use", "Data"),
    )
    _, steps = await flow.run()
    assert "gives data" in steps["use"][1]
    assert (await flow.c.get(f"{NODES}/{flow.ids['back']}", headers=flow.h)).json()["status"] == (
        "completed"
    )


async def test_a_loader_says_when_its_outputs_are_gone(flow):
    item = await _save(flow, "split", SPLIT, "split")
    await _loader(flow, "back", item)
    await flow.add("bare", "node_loader", params={"saved_id": item["id"]})
    replaced = await _save(flow, "split", ["x_train", "x_test"], "split", replace=True)
    assert replaced["id"] == item["id"] and len(replaced["outputs"]) == 2
    _, steps = await flow.run()
    assert "no longer has y train, y test" in steps["back"][1].lower()
    assert "Choose it again" in steps["bare"][1]

    # One output in its place: an ordinary result again.
    single = await _save(flow, "split", ["x_train"], "split", replace=True)
    assert (single["id"], single["outputs"], single["format"]) == (item["id"], None, "csv")
    assert single["port_type"] == "data"
    await _save(flow, "split", ["x_train", "nothing"], "wrong", expected=400)


async def test_a_zip_file_in_a_project_is_not_opened(flow):
    """It is a dataset, and could have been made to run code."""
    from app.engine.configs.const_ import SAVING_DIR

    ports = {"port": ["x_test", "y_test"]}
    r = await flow.c.get(f"{NODES}/{flow.ids['split']}/download", params=ports, headers=flow.h)
    with open(f"{SAVING_DIR}/{flow.pid}/made.zip", "wb") as file:
        file.write(r.content)
    outputs = [{"key": "x_test", "name": "X", "type": "data"}]
    await flow.add("back", "node_loader", params={"node_path": "made.zip", "outputs": outputs})
    _, steps = await flow.run()
    assert steps["back"][0] == "failed" and "missing" in steps["back"][1]


def _zip(path, listed, **files):
    with zipfile.ZipFile(path, "w") as together:
        for name, content in files.items():
            together.writestr(name, content)
        if listed is not None:
            together.writestr("outputs.json", listed)
    return str(path)


def test_strange_zip_files(tmp_path):
    from app.engine.exceptions import DataLoadError
    from app.engine.repositories import formats

    path = tmp_path / "x.zip"
    for listed in (None, "{", "[]", '{"outputs": 1}', '{"outputs": [1]}', '{"other": []}'):
        with pytest.raises(DataLoadError, match="does not say"):
            formats.outputs_in(_zip(path, listed))
    path.write_bytes(b"not a zip")
    with pytest.raises(DataLoadError, match="zip file"):
        formats.outputs_in(str(path))

    strange = [
        {"key": "../up", "file": "a"},
        {"key": "a", "name": "A", "type": "odd", "file": "../../a.csv"},
        {"key": "a", "name": "Again", "type": "data", "file": "b"},
    ]
    _zip(path, json.dumps({"outputs": strange}))
    assert formats.outputs_in(str(path)) == [{"key": "a", "name": "A", "type": "node"}]
    with pytest.raises(DataLoadError, match="A in x.zip cannot be read"):
        list(formats.read_outputs(str(path)))


async def test_a_data_loader_reads_x_and_y_that_were_downloaded(flow):
    async def download(key, *ports):
        r = await flow.c.get(
            f"{NODES}/{flow.ids[key]}/download", params={"port": ports}, headers=flow.h
        )
        assert r.status_code == 200, r.text
        return r.content

    async def load(content):
        r = await flow.c.post(
            "/api/v1/files/",
            params={"project_id": flow.pid, "overwrite": "true"},
            files={"file": ("my data - Copy.zip", content, "application/zip")},
            headers=flow.h,
        )
        name = r.json()["name"]
        assert name == "my_data___Copy.zip"  # what a node has to be given
        await flow.add("again", "data_loader", params={"dataset_path": name})
        return (await flow.run())[1]["again"]

    status, why = (await load(await download("load", "X", "y")))[:2]
    assert status == "completed", why
    with zipfile.ZipFile(io.BytesIO(await download("again", "X", "y"))) as again:
        with zipfile.ZipFile(io.BytesIO(await download("load", "X", "y"))) as first:
            for file in ("X.csv", "y.csv"):
                assert again.read(file) == first.read(file)

    status, why = (await load(await download("split", *SPLIT)))[:2]
    assert status == "failed" and "has no X, only x_train" in why

    listed = [{"key": "X", "name": "X", "type": "data", "file": "X.joblib"}]
    strange = io.BytesIO()
    _zip(strange, json.dumps({"outputs": listed}), **{"X.joblib": b"code"})
    status, why = (await load(strange.getvalue()))[:2]
    assert status == "failed" and "is not only data" in why
