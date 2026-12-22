"""Copying a subflow, from its canvas, a published version or its history."""

from .flow import Flow
from .test_subflow_use import _use
from .test_subflows import _publish, _subflow, drawn  # noqa: F401 - a fixture


async def _copy(f, **body):
    url = f"/api/v1/subflows/{f.pid}/copy"
    return await f.c.post(url, json={"name": "Copy", **body}, headers=f.h)


async def _opened(f, made):
    """The copy, with its nodes by what they are called."""
    assert made.status_code == 201, made.text
    fid = made.json()["id"]
    (workflow,) = (await f.c.get(f"/api/v1/workflows/{fid}/", headers=f.h)).json()
    copy = Flow(f.c, f.h, fid, workflow["id"])
    nodes = (await f.c.get(f"/api/v1/nodes/?project_id={fid}", headers=f.h)).json()
    copy.ids = {n["gui_meta"]["displayed_name"]: n["id"] for n in nodes}
    return copy


async def _model(f, c):
    await f.put("lr", params={**(await f.get("lr"))["params"], "C": c})


async def test_a_version_becomes_a_subflow_of_its_own(drawn, make_flow):  # noqa: F811
    f = drawn
    await _publish(f, untested=True)
    await _model(f, 7.0)
    await _publish(f, untested=True)

    made = await _copy(f, version=1, description="Older")
    assert made.json()["version"]["number"] == 1 and made.json()["description"] == "Older"
    copy = await _opened(f, made)
    # What was only there to try the original is not part of a version.
    assert set(copy.ids) == {"Features", "Target", "Model", "Train", "Output 1"}
    assert not set(copy.ids.values()) & set(f.ids.values())
    assert (await copy.get("Model"))["params"].get("C") != 7.0
    state = await _subflow(copy)
    assert not state["changed"] and not state["problems"]

    # Used at once, and each goes its own way.
    project = await make_flow()
    frame, _ = await _use(project, copy.pid)
    assert frame["params"] == {"subflow_id": copy.pid, "version": 1, "files": {}}
    await copy.put("Model", params={"C": 3.0})
    assert (await _subflow(copy))["changed"] and not (await _subflow(f))["changed"]
    assert (await f.c.delete(f"/api/v1/projects/{f.pid}", headers=f.h)).is_success
    assert (await _publish(copy, untested=True)).json()["number"] == 2


async def test_the_canvas_is_copied_with_its_test_data(drawn):  # noqa: F811
    f = drawn
    files = {"file": ("table.csv", b"a,b\n1,2\n3,4\n")}
    url = f"/api/v1/files/?project_id={f.pid}"
    assert (await f.c.post(url, files=files, headers=f.h)).status_code == 201
    await f.add("t", "data_loader", params={"dataset_path": "table.csv"}, displayed_name="Table")

    draft = await _copy(f)
    assert draft.json()["version"] is None  # as the original, it was never published
    copy = await _opened(f, draft)
    assert (await f.c.delete(f"/api/v1/projects/{f.pid}", headers=f.h)).is_success
    status, steps = await copy.run()
    assert status == "completed", steps
    assert (await _publish(copy)).status_code == 201

    # What it gives has not changed since, so the next copy is ready too.
    assert (await _copy(copy)).json()["version"]["number"] == 1
    await copy.put("Model", params={"C": 3.0})
    assert (await _copy(copy)).json()["version"] is None


async def test_a_version_of_the_history_is_copied(drawn, user_b):  # noqa: F811
    f = drawn
    await _model(f, 5.0)
    r = await f.c.post(f"/api/v1/workflows/{f.pid}/{f.wid}/snapshots?label=Five", headers=f.h)
    saved = r.json()["id"]
    await _model(f, 9.0)
    copy = await _opened(f, await _copy(f, snapshot_id=saved))
    assert (await copy.get("Model"))["params"]["C"] == 5.0
    assert "Iris" in copy.ids

    assert (await _copy(copy, snapshot_id=saved)).status_code == 404  # another subflow's
    assert (await _copy(f, version=4)).status_code == 404
    assert (await _copy(f, version=1, snapshot_id=saved)).status_code == 422
    r = await f.c.post(
        f"/api/v1/subflows/{f.pid}/copy", json={"name": "Mine"}, headers=user_b["headers"]
    )
    assert r.status_code == 404
