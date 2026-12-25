"""Endpoints as a program uses them: real requests to the local edition and its serving process."""

import base64
import io
import json
import sqlite3
import time
import zipfile

import httpx
import numpy as np
import pytest
import pytest_asyncio

from .flow import Flow
from .test_images_and_networks import _images_zip, _network, _with_images
from .test_inference_draft import _create, _iris, _open
from .test_local_edition import Server, _clean_tables, _until  # noqa: F401

SETOSA, VIRGINICA = [5.1, 3.5, 1.4, 0.2], [6.7, 3.0, 5.2, 2.3]


class LocalFlow(Flow):
    async def run(self, *changed):
        run_id = (await self.start(*changed))["run_id"]
        return "completed", await _until(self, run_id, "completed")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    server = Server(tmp_path_factory.mktemp("serving") / "data")
    server.start()
    yield server
    server.kill()


@pytest_asyncio.fixture
async def make_flow(server):
    async with httpx.AsyncClient(base_url=server.url, timeout=60) as client:

        async def empty():
            pid = (await client.post("/api/v1/projects/", json={"name": "P"})).json()["id"]
            w = await client.post(f"/api/v1/workflows/{pid}/", json={"name": "W"})
            return LocalFlow(client, {}, pid, w.json()["id"])

        async def make(net=False):
            training = await empty()
            await _iris(training, net=net)
            return training, await _create(training, "predict", name="Iris Flowers!")

        make.empty = empty
        yield make


async def _publish(flow):
    r = await flow.c.post(f"/api/v1/inference/{flow.pid}/publish", json={})
    assert r.status_code == 201, r.text
    return r.json()


async def _endpoint(flow, **change):
    at = f"/api/v1/inference/{flow.pid}/endpoint"
    r = await (flow.c.patch(at, json=change) if change else flow.c.get(at))
    return r


async def _ask(flow, name, key, rows=(SETOSA,)):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return await flow.c.post(f"/api/v1/predict/{name}", json={"rows": rows}, headers=headers)


async def _ready(flow):
    for _ in range(300):
        shown = (await _endpoint(flow)).json()
        if shown["state"] != "loading":
            return shown
        time.sleep(0.1)
    raise AssertionError("still loading")


@pytest.mark.parametrize("net", [False, True], ids=["svc", "network"])
async def test_a_program_gets_answers(make_flow, net):
    training, flow = await make_flow(net)
    assert (await _endpoint(flow)).json() is None
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    assert made["endpoint"]["path"] == f"/api/v1/predict/{name}" and name.startswith("iris-flowers")

    r = await _ask(flow, name, key, [SETOSA, VIRGINICA])  # waits until it is loaded
    assert r.status_code == 200, r.text
    first, second = r.json()["predictions"]
    assert r.json()["version"] == 1
    if net:
        for answer in (first, second):
            assert sum(answer["probabilities"].values()) == pytest.approx(1)
            assert str(answer["value"]) == max(
                answer["probabilities"], key=answer["probabilities"].get
            )
    else:
        assert (first["value"], second["value"]) == (0, 2)
    columns = (await flow.get("Request"))["params"]["columns"]
    named = {c["name"]: v for c, v in zip(columns, VIRGINICA, strict=True)}
    again = (await _ask(flow, name, key, [named])).json()["predictions"][0]
    assert again["value"] == second["value"]
    np.testing.assert_allclose(
        list(again.get("probabilities", {}).values()),
        list(second.get("probabilities", {}).values()),
        atol=1e-6,
    )
    # It needs neither the training nor the canvas.
    await flow.c.delete(f"/api/v1/projects/{training.pid}")
    assert (await _ask(flow, name, key)).status_code == 200


async def test_names_for_the_classes_and_the_page(make_flow):
    _, flow = await make_flow(net=True)
    at = f"/api/v1/inference/{flow.pid}"
    assert (await flow.c.post(f"{at}/endpoint/try", json={"rows": [SETOSA]})).status_code == 409
    assert (await flow.c.get(f"{at}/classes")).json() == {
        "0": "setosa",
        "1": "versicolor",
        "2": "virginica",
    }
    made = await _publish(flow)
    shown = made["endpoint"]
    assert [c["type"] for c in shown["columns"]] == ["number"] * 4 and len(shown["sample"]) == 4
    r = await flow.c.post(f"{at}/endpoint/try", content=b"\xff\xd8 a photo, but it takes rows")
    assert r.status_code == 422, r.text
    r = await flow.c.post(f"{at}/endpoint/try", json={"rows": [SETOSA]})
    assert r.json() == (await _ask(flow, shown["name"], made["key"])).json()
    answer = r.json()["predictions"][0]
    assert answer["name"] == ["setosa", "versicolor", "virginica"][answer["value"]]

    async def listed():
        flows = (await flow.c.get("/api/v1/inference/")).json()
        return next(f["running"] for f in flows if f["id"] == flow.pid)

    assert await listed() is True
    await _endpoint(flow, running=False)
    assert await listed() is False


async def test_a_program_sends_images(make_flow):
    training = await make_flow.empty()
    await _with_images(training.c, training)
    edges = await _network(training)
    await training.wire(*edges)
    await training.run()
    flow = await _create(training, "fit", name="Colours")
    at = f"/api/v1/inference/{flow.pid}"
    with zipfile.ZipFile(io.BytesIO(_images_zip())) as archive:
        photos = [archive.read(f"{c}/3.png") for c in ("blue", "green", "red")]

    r = await flow.c.post(f"{at}/sample-image", content=photos[2])
    params = (await flow.get("Request"))["params"]
    assert params["columns"] == [{"name": "image", "type": "image", "shape": [16, 16, 3]}]
    await flow.put("Request", params={**params, "sample": [r.json()["sample"]]})
    assert (await flow.c.post(f"{at}/sample-image", content=b"text")).status_code == 422
    names = (await flow.get("Response"))["params"]["names"]
    assert names == {"0": "blue", "1": "green", "2": "red"}  # the folders

    made = await _publish(flow)
    assert made["takes_image"] and made["endpoint"]["columns"] == params["columns"]
    name, headers = made["endpoint"]["name"], {"Authorization": f"Bearer {made['key']}"}
    r = await _ask(flow, name, made["key"], [[base64.b64encode(p).decode()] for p in photos])
    assert r.status_code == 200, r.text
    together = r.json()["predictions"]
    assert [a["name"] for a in together] == ["blue", "green", "red"]
    for path, sent in ((f"/api/v1/predict/{name}", headers), (f"{at}/endpoint/try", {})):
        sent = {**sent, "Content-Type": "image/png"}
        r = await flow.c.post(path, content=photos[0], headers=sent)
        assert r.status_code == 200, r.text
        [alone] = r.json()["predictions"]
        assert alone["name"] == "blue"
        assert alone["probabilities"] == pytest.approx(together[0]["probabilities"], abs=1e-5)
    # As the files of a form, or without saying that it is an image.
    ask = f"/api/v1/predict/{name}"
    form = [("file", (f"{i}.png", p, "image/png")) for i, p in enumerate(photos)]
    r = await flow.c.post(ask, files=form, headers=headers)
    assert r.status_code == 200, r.text
    assert [a["name"] for a in r.json()["predictions"]] == ["blue", "green", "red"]
    for kind in ("application/json", "application/octet-stream", ""):
        r = await flow.c.post(ask, content=photos[1], headers={**headers, "Content-Type": kind})
        assert r.status_code == 200, r.text
        assert r.json()["predictions"][0]["name"] == "green"
    wrong = "multipart/form-data"
    r = await flow.c.post(ask, content=photos[1], headers={**headers, "Content-Type": wrong})
    assert r.status_code == 422, r.text
    other = {**headers, "Content-Type": "multipart/form-data; boundary=another"}
    r = await flow.c.post(ask, content=b"--one\r\n\r\n--one--", headers=other)
    assert r.status_code == 422 and "cannot be read" in r.json()["detail"]
    r = await flow.c.post(ask, files={"text": (None, "hello")}, headers=headers)
    assert r.status_code == 422 and "no file" in r.json()["detail"]

    r = await flow.c.post(path, content=b"text", headers=sent)
    assert r.status_code == 422 and "not an image" in r.json()["detail"]
    r = await flow.c.post(path, content=b"{}")
    assert r.status_code == 422 and r.json()["detail"][0]["loc"][-1] == "rows"

    # Trained again with images of another size: the flow asks for that size, with the same sample.
    await training.put("load", params={"dataset_path": "shots.zip", "image_size": 20})
    await training.put("input", params={"shape": [20, 20, 3]})
    status, steps = await training.run()
    assert status == "completed", steps
    sample = (await flow.get("Request"))["params"]["sample"]
    here = f"/api/v1/inference/from-training?project_id={training.pid}&workflow_id={training.wid}"
    body = {"node_id": training.ids["fit"], "flow_id": flow.pid}
    r = await training.c.put(here, json=body, headers=training.h)
    assert r.status_code == 200, r.text
    params = (await flow.get("Request"))["params"]
    assert params["columns"] == [{"name": "image", "type": "image", "shape": [20, 20, 3]}]
    assert params["sample"] == sample
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_what_a_program_is_told(make_flow, server):
    _, flow = await make_flow()
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    for wrong in ((name, None), (name, "aino_wrong"), ("nothing", key)):
        r = await _ask(flow, *wrong)
        assert r.status_code == 401 and "WWW-Authenticate" in r.headers
    assert (await _ask(flow, name, key, [SETOSA] * 1000)).status_code == 200
    assert (await _ask(flow, name, key, [SETOSA] * 1001)).status_code == 413
    assert (await _ask(flow, name, key, [])).status_code == 422
    r = await _ask(flow, name, key, [SETOSA, {"x": 1}])
    assert (r.status_code, r.json()["detail"]) == (422, "Row 2: there is no column x")
    r = await _ask(flow, name, key, [SETOSA[:3] + ["a"]])
    assert r.status_code == 422 and "must be a number" in r.json()["detail"]
    # Other websites are kept out, even with the key.
    headers = {"Authorization": f"Bearer {key}", "Origin": "https://evil.example"}
    url = f"{server.url}/api/v1/predict/{name}"
    assert httpx.post(url, json={"rows": [SETOSA]}, headers=headers).status_code == 403


async def test_versions_stopping_names_and_keys(make_flow):
    training, flow = await make_flow()
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    assert (await _ready(flow))["state"] == "ready"

    # A new version takes over by itself, with the same address and key.
    params = (await flow.get("Request"))["params"]
    await flow.put("Request", params={**params, "sample": VIRGINICA})
    made = await _publish(flow)
    assert made["key"] is None and made["endpoint"]["version"] == 2
    await _ready(flow)
    assert (await _ask(flow, name, key)).json()["version"] == 2

    at = f"/api/v1/inference/{flow.pid}"
    r = await flow.c.delete(f"{at}/versions/2")
    assert r.status_code == 409 and "answers with version 2" in r.json()["detail"]
    assert (await flow.c.delete(f"{at}/versions/1")).status_code == 200

    assert (await _endpoint(flow, running=False)).json()["state"] == "stopped"
    assert (await _ask(flow, name, key)).status_code == 409
    assert (await flow.c.delete(f"{at}/versions/2")).status_code == 200
    r = await _endpoint(flow, running=True)
    assert r.status_code == 409 and r.json()["detail"] == "Publish a version first"
    assert not (await _endpoint(flow)).json()["running"]
    assert (await _publish(flow))["endpoint"]["state"] == "stopped"  # it stays as it was left
    await _endpoint(flow, running=True)
    assert (await _ask(flow, name, key)).json()["version"] == 3

    _, other = await make_flow()
    taken = (await _publish(other))["endpoint"]["name"]
    assert taken != name
    assert (await _endpoint(flow, name=taken)).status_code == 409
    assert (await _endpoint(flow, name="Not OK")).status_code == 422
    assert (await _endpoint(flow, name="flowers")).json()["path"].endswith("/flowers")
    assert (await _ask(flow, name, key)).status_code == 401
    assert (await _ask(flow, "flowers", key)).status_code == 200
    assert (await _ask(flow, taken, key)).status_code == 401  # the key of another endpoint

    new = (await flow.c.post(f"{at}/endpoint/key")).json()["key"]
    assert new != key and (await _ask(flow, "flowers", key)).status_code == 401
    assert (await _ask(flow, "flowers", new)).status_code == 200
    await flow.c.delete(f"/api/v1/projects/{flow.pid}")
    assert (await _ask(flow, "flowers", new)).status_code == 401
    assert (await flow.c.get(f"/api/v1/inference/{training.pid}/endpoint")).status_code == 404


async def test_it_answers_again_after_a_restart(make_flow, server):
    _, flow = await make_flow()
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    assert key not in (server.data_dir / "aino.db").read_bytes().decode("latin-1")
    assert (await _ask(flow, name, key)).status_code == 200
    server.kill()
    server.start()
    assert (await _ask(flow, name, key)).status_code == 200


@pytest.mark.parametrize("old", [False, True], ids=["new", "from 0.7.1"])
async def test_going_back_to_a_version_and_copying_it(make_flow, server, old):
    training, flow = await make_flow()
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    names = {"0": "zero", "1": "one", "2": "two"}
    await flow.put("Response", params={"names": names})
    assert (await _publish(flow))["endpoint"]["version"] == 2

    async def asked(called=name, secret=key):
        r = await _ask(flow, called, secret, [SETOSA, VIRGINICA])
        assert r.status_code == 200, r.text
        return r.json()

    async def use(number):
        shown = (await _endpoint(flow, version=number)).json()
        assert shown["version"] == number
        await _ready(flow)

    await _ready(flow)
    second = await asked()
    assert second["version"] == 2 and second["predictions"][0]["name"] == "zero"
    await use(1)
    first = await asked()
    assert first["version"] == 1 and first["predictions"][0]["name"] == "setosa"
    assert (await _endpoint(flow, version=7)).status_code == 409
    assert (await asked())["version"] == 1  # still

    if old:
        with sqlite3.connect(server.data_dir / "aino.db") as db:
            mine = {"p": flow.pid.replace("-", "")}
            found = db.execute(
                "select id, nodes from inference_versions where project_id = :p", mine
            )
            for version, nodes in found.fetchall():
                nodes = [{k: v for k, v in n.items() if k != "saved"} for n in json.loads(nodes)]
                db.execute(
                    "update inference_versions set nodes = ? where id = ?",
                    (json.dumps(nodes), version),
                )
        db.close()
    # What the flow holds now does not matter.
    await flow.c.delete(f"/api/v1/projects/{training.pid}")
    at = f"/api/v1/inference/{flow.pid}/versions"
    assert (await flow.c.post(f"{at}/9/copy", json={"name": "None"})).status_code == 404
    r = await flow.c.post(f"{at}/2/copy", json={"name": "Side by side"})
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["number"] == 1 and copy["note"] == "Copied from Iris Flowers!, version 2"
    assert copy["endpoint"]["name"].startswith("side-by-side") and copy["key"] != key
    await flow.c.delete(f"/api/v1/projects/{flow.pid}")
    mine = await asked(copy["endpoint"]["name"], copy["key"])
    assert mine["predictions"] == second["predictions"]
    # It is a flow like others: it can be run, and has nothing new to publish.
    other = await _open(flow, copy["id"])
    status, _ = await other.run()
    assert status == "completed"
    check = (await flow.c.get(f"/api/v1/inference/{other.pid}/check")).json()
    assert check["changed"] is False and check["problems"] == []
