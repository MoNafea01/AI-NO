"""What Savers keep, the look kept with an account."""

import joblib

NODES = "/api/v1/nodes"
LOOK = "/api/v1/preferences/"


async def _saved(flow):
    r = await flow.c.get(f"{NODES}/saved", params={"project_id": flow.pid}, headers=flow.h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_saved_results_are_listed_used_downloaded_and_deleted(user_b, make_flow, tmp_path):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("model", "ridge", params={"alpha": 3.0})
    for key in ("X", "y", "m"):
        await flow.add(
            key, "node_saver", params={"file_name": "الموديل.joblib"} if key == "m" else {}
        )
    await flow.wire(
        ("load", "X", "X", "Result"), ("load", "y", "y", "Result"), ("model", "model", "m", "Result")
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    saved = {s["path"]: s for s in await _saved(flow)}
    assert len(saved) == 3  # X and y come from one node, and do not overwrite each other
    assert sorted(s["kind"] for s in saved.values()) == ["data", "data", "model"]
    path = "saved/الموديل.joblib"
    assert saved[path]["name"] == "الموديل" and saved[path]["node_name"] == "ridge"
    await flow.run()
    assert len(await _saved(flow)) == 3  # running again replaces them

    await flow.add("back", "node_loader", params={"saved_id": saved[path]["id"]})
    await flow.run()
    assert flow.data("back").alpha == 3.0

    url = f"{NODES}/saved/{saved[path]['id']}"
    r = await flow.c.get(f"{url}/download", headers=flow.h)
    (tmp_path / "x.joblib").write_bytes(r.content)
    assert joblib.load(tmp_path / "x.joblib").alpha == 3.0

    here = {"level": "project", "project_id": flow.pid, "workflow_id": flow.wid, "name": "x"}
    for method, end in (("GET", "/download"), ("DELETE", ""), ("POST", "/move"), ("POST", "/copy")):
        body = here if method == "POST" else None
        r = await flow.c.request(method, url + end, json=body, headers=user_b["headers"])
        assert r.status_code == 404, end

    assert (await flow.c.delete(url, headers=flow.h)).is_success
    assert path not in {s["path"] for s in await _saved(flow)}
    assert (await flow.c.get(f"{url}/download", headers=flow.h)).status_code == 404


async def test_a_server_never_saves_outside_the_project(make_flow, tmp_path):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("save", "node_saver", params={"node_path": str(tmp_path / "out")})
    await flow.wire(("load", "X", "save", "Result"))
    _, steps = await flow.run()
    assert steps["save"][0] == "failed"
    assert not (tmp_path / "out").exists() and not await _saved(flow)
    assert (await flow.c.get("/api/v1/folders/", headers=flow.h)).status_code == 404


async def test_split_and_join_two_or_four(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    parts = ["x_train", "x_test", "y_train", "y_test"]
    for key, count in (("two", 2), ("four", 4)):
        await flow.add(f"join {key}", "joiner")
        await flow.add(f"parts {key}", "splitter")
        await flow.wire(
            *[("split", part, f"join {key}", str(i + 1)) for i, part in enumerate(parts[:count])]
        )
        await flow.wire((f"join {key}", "data", f"parts {key}", "data"))
    await flow.wire(("load", "X", "split", "X"), ("load", "y", "split", "y"))
    await flow.add("three", "joiner")
    await flow.wire(*[("split", part, "three", str(i + 1)) for i, part in enumerate(parts[:3])])
    _, steps = await flow.run()
    assert steps["parts two"][0] == steps["parts four"][0] == "completed", steps
    assert steps["three"][0] == "failed" and "two or four" in steps["three"][1]

    from app.engine.repositories.execution import EnginePersistence

    def port(key, ref):
        return EnginePersistence.load_port(f"{flow.ids[key]}:{ref}", flow.pid)

    for i, part in enumerate(parts, start=1):
        assert port("parts four", f"data_{i}").shape == port("split", part).shape


async def test_the_newer_look_is_kept(client, user_a, user_b):
    h = user_a["headers"]
    assert (await client.get(LOOK, headers=h)).json() == {"appearance": {}, "updated_at": None}

    async def put(theme, time, headers=h):
        body = {"appearance": {"theme": theme}, "updated_at": time}
        return await client.put(LOOK, json=body, headers=headers)

    assert (await put("metro", "2026-12-20T10:00:00.000Z")).json()["appearance"] == {
        "theme": "metro"
    }
    # An older copy, from another browser, gets the saved one back instead of replacing it.
    for time in ("2026-12-20T09:59:59Z", "2026-12-20T11:30:00+02:00", "2026-12-20T09:00:00"):
        assert (await put("circuit", time)).json()["appearance"] == {"theme": "metro"}
    assert (await put("circuit", "2026-12-20T10:00:00.001Z")).is_success
    assert (await client.get(LOOK, headers=h)).json()["appearance"] == {"theme": "circuit"}

    theirs = (await client.get(LOOK, headers=user_b["headers"])).json()
    assert theirs["updated_at"] is None
    assert (await client.get(LOOK)).status_code == 401
    assert (await put("x" * 20_000, "2027-01-01T00:00:00Z")).status_code == 422
    assert (await put("metro", None)).status_code == 422
