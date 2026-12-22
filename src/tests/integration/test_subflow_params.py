"""Parameters of a subflow's nodes, changed where it is used."""

import pytest

from app.services.subflow_update import _changed, _with

from .test_subflow_update import _update
from .test_subflow_use import _nodes, _use, used  # noqa: F401 - a fixture
from .test_subflows import _publish, drawn  # noqa: F401 - a fixture


async def _set(f, key, **params):
    await f.put(key, params={**(await f.get(key))["params"], **params})


async def _params(f, key):
    return (await f.get(key))["params"]


async def _reset(f, key, *names, headers=None):
    url = f"/api/v1/nodes/{f.ids[key]}/reset-params"
    return await f.c.post(url, json={"params": names}, headers=headers or f.h)


@pytest.mark.parametrize(
    "here, original, changed",
    [
        ({"a": 1, "b": [1]}, {"a": 1, "b": [1]}, set()),
        ({"a": 2, "new": 1}, {"a": 1, "gone": 1}, {"a", "new", "gone"}),
        ({"a": 0}, {"a": False, "b": None}, {"b"}),
    ],
)
def test_what_counts_as_changed(here, original, changed):
    assert _changed(here, original) == changed
    assert _with(original, here, set(here) | set(original)) == here


async def test_changes_stay_in_one_place_and_through_updates(used, drawn):  # noqa: F811
    f = used
    before = await _params(drawn, "lr")
    await f.run()
    await _set(f, "Model", C=0.5)
    assert await _params(drawn, "lr") == before
    url = f"/api/v1/subflows/{f.subflow_id}/versions/1"
    version = (await f.c.get(url, headers=f.h)).json()
    origin = (await f.get("Model"))["origin_id"]
    assert next(n for n in version["nodes"] if n["id"] == origin)["params"] == before
    status, steps = await f.run()
    assert status == "completed" and f.data("Train").C == 0.5, steps

    await _set(drawn, "lr", C=9.0, max_iter=321)
    await _publish(drawn, untested=True)
    seen = await _update(f, 2)
    assert (seen["cut"], seen["lost"]) == ([], [])
    now = await _params(f, "Model")
    assert (now["C"], now["max_iter"]) == (0.5, 321)

    r = await _reset(f, "Model", "C")
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert (await _params(f, "Model")) == await _params(drawn, "lr")


async def test_an_update_keeps_the_result_of_a_node_changed_only_here(used, drawn):  # noqa: F811
    f = used
    await _set(f, "Model", C=0.5)
    await f.run()
    await drawn.put("fit", displayed_name="Fit")
    await _publish(drawn, untested=True)
    await _update(f, 2)
    assert (await f.get("Model"))["status"] == "completed"


async def test_changes_in_a_node_that_goes_are_announced(used, drawn):  # noqa: F811
    f = used
    await _set(f, "Model", C=0.5)
    await drawn.c.delete(f"/api/v1/nodes/{drawn.ids['lr']}", headers=drawn.h)
    await drawn.add("svc", "svc", displayed_name="SVC")
    await drawn.wire(
        ("svc", "0:0", "fit", "Model"),
        ("X", "0:0", "fit", "X"),
        ("y", "0:0", "fit", "y"),
        out_ports=False,
    )
    assert (await _publish(drawn, untested=True)).status_code == 201
    lost = [{"node": "Model", "params": ["C"]}]
    uses = (await f.c.get(f"/api/v1/subflows/{f.subflow_id}/uses", headers=f.h)).json()
    assert uses[0]["lost"] == lost
    assert (await _update(f, 2))["lost"] == lost
    assert "Model" not in {n["gui_meta"]["displayed_name"] for n in await _nodes(f)}


async def test_another_file_with_the_same_name_is_a_change(drawn, make_flow):  # noqa: F811
    async def upload(f, text):
        files = {"file": ("table.csv", text.encode())}
        url = f"/api/v1/files/?project_id={f.pid}"
        assert (await f.c.post(url, files=files, headers=f.h)).status_code == 201

    await upload(drawn, "a,b\n1,2\n3,4\n")
    await drawn.add("table", "data_loader", params={"dataset_path": "table.csv"})
    await drawn.wire(("table", "0:0", "out", "Value"), out_ports=False)
    assert (await _publish(drawn, untested=True)).status_code == 201
    f = await make_flow()
    await upload(f, "other\n1\n")
    frame, _ = await _use(f, drawn.pid)
    (loader,) = [n for n in await _nodes(f) if n["node_name"] == "data_loader"]
    f.ids |= {"frame": frame["id"], "loader": loader["id"]}
    assert loader["params"]["dataset_path"] == "table (2).csv"

    await drawn.put("table", displayed_name="Rows")
    await _publish(drawn, untested=True)
    await _update(f, 2)
    assert (await _params(f, "loader"))["dataset_path"] == "table (2).csv"

    await _set(f, "loader", dataset_path="table.csv")
    await drawn.put("table", displayed_name="Table")
    await _publish(drawn, untested=True)
    await _update(f, 3)
    assert (await _params(f, "loader"))["dataset_path"] == "table.csv"
    assert (await _reset(f, "loader", "dataset_path")).status_code == 200
    assert (await _params(f, "loader"))["dataset_path"] == "table (2).csv"


async def test_only_a_used_subflow_can_be_reset(used, user_b):  # noqa: F811
    assert (await _reset(used, "digits", "dataset_name")).status_code == 400
    r = await _reset(used, "Model", "C", headers=user_b["headers"])
    assert r.status_code == 404
