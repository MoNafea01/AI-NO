"""Node results, node status and dataset uploads."""

import io
import json
import os

import numpy as np
import pytest

from app.core.ids import new_id

FILES = "/api/v1/files/"


async def test_results_are_readable_without_the_artifact(client, user_b, make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    await flow.add("model", "logistic_regression", params={"max_iter": 500})
    await flow.add("fit", "model_fitter")
    await flow.add("eval", "evaluator")
    await flow.wire(
        ("load", "X", "split", "X"),
        ("load", "y", "split", "y"),
        ("split", "x_train", "fit", "X"),
        ("split", "y_train", "fit", "y"),
        ("model", "model", "fit", "Model"),
        ("fit", "fitted_model", "eval", "Model"),
        ("split", "x_test", "eval", "X"),
        ("split", "y_test", "eval", "y"),
    )
    pending = await flow.result("eval")
    assert (pending["status"], pending["outputs"], pending["stale"]) == ("pending", [], False)

    assert (await flow.run())[0] == "completed"
    score = await flow.result("eval")
    assert score["status"] == "completed" and not score["stale"]
    assert score["outputs"][0]["kind"] == "scalar"
    assert score["outputs"][0]["value"] == flow.data("eval")

    split = {o["port"]: o for o in (await flow.result("split"))["outputs"]}
    assert set(split) == {"x_train", "x_test", "y_train", "y_test"}
    assert split["x_train"]["kind"] == "array"
    assert split["x_train"]["shape"] == [105, 4]
    assert len(split["x_train"]["rows"]) == 10 and len(split["x_train"]["rows"][0]) == 4

    fitted = (await flow.result("fit"))["outputs"][0]
    assert (fitted["kind"], fitted["class"]) == ("model", "LogisticRegression")
    assert fitted["params"]["max_iter"] == 500

    # Ordinary responses carry the status but not the preview.
    node = await flow.get("eval")
    assert node["status"] == "completed"
    assert "preview" not in node["payload"]
    for url in (
        f"/api/v1/projects/{flow.pid}?include_nodes=1",
        f"/api/v1/workflows/{flow.pid}/{flow.wid}?include_nodes=1",
    ):
        content = (await client.get(url, headers=flow.h)).json()["content"]
        assert {n["status"] for n in content} == {"completed"}
        assert not any("preview" in n["payload"] for n in content)

    url = f"/api/v1/nodes/{flow.ids['eval']}/result"
    assert (await client.get(url, headers=user_b["headers"])).status_code == 404

    # After a failure the old numbers are still visible, but marked stale.
    await flow.put("load", params={"dataset_name": "nope"})
    await flow.run("load")
    failed = await flow.result("load")
    assert failed["status"] == "failed" and failed["stale"]
    assert "nope" in failed["error"]
    skipped = await flow.result("eval")
    assert skipped["status"] == "skipped" and skipped["stale"]


def _strict_json(value):
    return json.loads(json.dumps(value, allow_nan=False))


def test_previews_are_bounded_and_json_safe():
    import pandas as pd
    from scipy.sparse import csr_matrix

    from app.engine.preview import build_preview

    big = _strict_json(build_preview(np.full((1000, 500), np.nan)))[0]
    assert (len(big["rows"]), len(big["rows"][0])) == (10, 20)
    assert big["rows"][0][0] is None and big["shape"] == [1000, 500]
    assert _strict_json(build_preview(float("inf")))[0]["value"] is None
    assert _strict_json(build_preview(np.int64(3)))[0]["value"] == 3
    assert _strict_json(build_preview(csr_matrix(np.eye(30))))[0]["rows"][0][0] == 1.0
    images = _strict_json(build_preview(np.zeros((5, 150, 150, 3))))[0]
    assert images["shape"] == [5, 150, 150, 3]
    assert len(json.dumps(images)) < 20_000
    frame = _strict_json(build_preview(pd.DataFrame({"a": [1, None], "b": ["x", "y"]})))[0]
    assert frame["columns"] == ["a", "b"]
    text = _strict_json(build_preview(np.array(["x" * 10_000], dtype=object)))[0]
    assert len(json.dumps(text)) < 2_000
    assert len(_strict_json(build_preview((np.arange(3), np.arange(4))))) == 2
    assert _strict_json(build_preview(None)) == []
    assert _strict_json(build_preview(object()))[0]["kind"] == "object"
    assert _strict_json(build_preview("a\x00b"))[0]["value"] == "ab"  # Postgres rejects NUL


async def _upload(client, headers, pid, name, content, **query):
    return await client.post(
        FILES,
        params={"project_id": pid, **query},
        files={"file": (name, content)},
        headers=headers,
    )


async def test_uploaded_dataset_runs(client, make_flow):
    import pandas as pd

    flow = await make_flow()
    frame = pd.DataFrame({"a": [1, 2, 3], "y": [0, 1, 0]})
    xlsx = io.BytesIO()
    frame.to_excel(xlsx, index=False)
    uploads = {
        "data.csv": frame.to_csv(index=False).encode(),
        "data.tsv": frame.to_csv(index=False, sep="\t").encode(),
        "data.xlsx": xlsx.getvalue(),
    }
    for name, content in uploads.items():
        r = await _upload(client, flow.h, flow.pid, name, content)
        assert r.status_code == 201, r.text
        assert r.json() == {"name": name, "size": len(content)}
        await flow.add(name, "data_loader", params={"dataset_path": name})
    r = await _upload(client, flow.h, flow.pid, "one column.csv", b"x\n1\n2\n")
    await flow.add("single", "data_loader", params={"dataset_path": r.json()["name"]})
    status, steps = await flow.run()
    assert status == "completed", steps
    for name in uploads:
        assert flow.data(name)["0:0"].tolist() == [[1], [2], [3]]
        assert flow.data(name)["0:1"].tolist() == [0, 1, 0]
    assert flow.data("single")["0:0"].tolist() == [[1], [2]]

    names = {
        f["name"]
        for f in (await client.get(FILES, params={"project_id": flow.pid}, headers=flow.h)).json()
    }
    assert names == {*uploads, "one_column.csv"}

    # Replacing the file must not be hidden by the cache.
    assert (await _upload(client, flow.h, flow.pid, "data.csv", b"a,y\n9,1\n")).status_code == 409
    r = await _upload(client, flow.h, flow.pid, "data.csv", b"a,y\n9,1\n", overwrite=True)
    assert r.status_code == 201
    await flow.run("data.csv")
    assert flow.data("data.csv")["0:0"].tolist() == [[9]]

    r = await client.delete(f"{FILES}data.csv", params={"project_id": flow.pid}, headers=flow.h)
    assert r.status_code == 200
    r = await client.delete(f"{FILES}data.csv", params={"project_id": flow.pid}, headers=flow.h)
    assert r.status_code == 404


async def test_uploads_are_private_to_their_project(client, user_b, make_flow):
    from app.core.config import settings

    flow = await make_flow()
    await _upload(client, flow.h, flow.pid, "secret.csv", b"a,y\n1,0\n")
    b = user_b["headers"]
    query = {"project_id": flow.pid}
    assert (await client.get(FILES, params=query, headers=b)).status_code == 404
    assert (await _upload(client, b, flow.pid, "x.csv", b"a\n1\n")).status_code == 404
    assert (await client.delete(f"{FILES}secret.csv", params=query, headers=b)).status_code == 404

    from app.engine.other.dataLoader import DataLoader

    stored = os.path.join(settings.FILE_STORAGE_PATH, "projects", str(flow.pid), "secret.csv")
    assert os.path.exists(stored)
    paths = [
        stored,
        "secret.csv",
        f"../{flow.pid}/secret.csv",
        f"projects/{flow.pid}/secret.csv",
        os.path.join(settings.FILE_STORAGE_PATH, "projects"),
    ]
    for path in paths:
        assert isinstance(DataLoader(dataset_path=path, project_id=new_id()).execute(), str)


@pytest.mark.parametrize("name", ["evil.pkl", "noext", "x.csv.exe", ".csv"])
async def test_only_tabular_files_are_accepted(client, make_flow, name):
    flow = await make_flow()
    assert (await _upload(client, flow.h, flow.pid, name, b"a\n1\n")).status_code == 400


async def test_upload_name_and_size_are_contained(client, make_flow, monkeypatch):
    from app.core.config import settings

    flow = await make_flow()
    r = await _upload(client, flow.h, flow.pid, "../../up.csv", b"a\n1\n")
    assert r.status_code == 201 and r.json()["name"] == "up.csv"

    monkeypatch.setattr(settings, "FILE_MAX_SIZE_MB", 1)
    r = await _upload(client, flow.h, flow.pid, "big.csv", b"1" * (1024 * 1024 + 1))
    assert r.status_code == 413
    folder = os.path.join(settings.FILE_STORAGE_PATH, "projects", str(flow.pid))
    assert os.listdir(folder) == ["up.csv"]  # no partial file left behind
    # A rejected replacement keeps the original.
    r = await _upload(client, flow.h, flow.pid, "up.csv", b"1" * (1024 * 1024 + 1), overwrite=True)
    assert r.status_code == 413
    with open(os.path.join(folder, "up.csv"), "rb") as f:
        assert f.read() == b"a\n1\n"


@pytest.mark.parametrize("how", ["single", "bulk"])
async def test_deleting_a_project_removes_its_files(client, user_b, make_flow, how):
    from app.core.config import settings
    from app.engine.configs.const_ import SAVING_DIR

    flow = await make_flow()
    await _upload(client, flow.h, flow.pid, "d.csv", b"a,y\n1,0\n")
    await flow.add("m", "ridge")
    await flow.run()
    folders = [
        os.path.join(settings.FILE_STORAGE_PATH, "projects", str(flow.pid)),
        os.path.join(SAVING_DIR, str(flow.pid)),
    ]
    assert all(os.path.isdir(f) for f in folders)

    async def delete(headers):
        if how == "single":
            await client.delete(f"/api/v1/projects/{flow.pid}", headers=headers)
        else:
            body = {"ids": [flow.pid]}
            await client.post("/api/v1/projects/bulk-delete", json=body, headers=headers)

    await delete(user_b["headers"])
    assert all(os.path.isdir(f) for f in folders)  # not Bob's to delete
    await delete(flow.h)
    assert not any(os.path.exists(f) for f in folders)
