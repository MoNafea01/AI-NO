"""Edits of several nodes saved in one request."""

from uuid import uuid4


async def _edit(f, *edits, headers=None):
    return await f.c.put(
        f"/api/v1/nodes/?project_id={f.pid}", json=list(edits), headers=headers or f.h
    )


async def test_several_nodes_are_saved_together(make_flow):
    f = await make_flow()
    await f.add("load", "data_loader", params={"dataset_name": "iris"}, displayed_name="Iris")
    await f.add("split", "train_test_splitter", location_x=5, location_y=6)
    await f.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"))
    assert (await f.run())[0] == "completed"

    r = await _edit(
        f,
        {"id": f.ids["load"], "location_x": 10, "displayed_name": "Flowers"},
        {"id": f.ids["split"], "location_y": 20, "params": {"test_size": 0.5}},
        {"id": str(uuid4()), "location_x": 1},
    )
    assert r.status_code == 200, r.text
    assert set(r.json()["updated"]) == {f.ids["load"], f.ids["split"]}
    load, split = await f.get("load"), await f.get("split")
    assert (load["gui_meta"]["location_x"], load["gui_meta"]["displayed_name"]) == (10, "Flowers")
    assert load["params"]["dataset_name"] == "iris" and load["status"] == "completed"
    assert (split["gui_meta"]["location_x"], split["gui_meta"]["location_y"]) == (5, 20)
    assert (split["params"], split["status"]) == ({"test_size": 0.5}, "pending")


async def test_only_nodes_of_the_users_project(make_flow, user_b):
    f, other = await make_flow(), await make_flow()
    await other.add("load", "data_loader", params={"dataset_name": "iris"})
    edit = {"id": other.ids["load"], "location_x": 999}
    assert (await _edit(f, edit)).json() == {"updated": []}
    assert (await _edit(other, edit, headers=user_b["headers"])).status_code == 404
    assert (await other.get("load"))["gui_meta"].get("location_x") != 999
