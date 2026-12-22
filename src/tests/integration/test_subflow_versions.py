"""Deleting published versions."""

from .test_subflow_use import _nodes, used  # noqa: F401 - a fixture
from .test_subflows import _publish, _subflow, drawn  # noqa: F401 - a fixture


async def _delete(f, number, headers=None):
    url = f"/api/v1/subflows/{f.pid}/versions/{number}"
    return await f.c.delete(url, headers=headers or f.h)


async def _next(f, c):
    """Publish it with another setting; returns the version's number."""
    await f.put("lr", params={"C": c})
    r = await _publish(f, untested=True)
    assert r.status_code == 201, r.text
    return r.json()["number"]


async def _numbers(f):
    return [v["number"] for v in (await _subflow(f))["versions"]]


async def test_versions_are_deleted_and_their_numbers_stay_taken(drawn, user_b):  # noqa: F811
    f = drawn
    assert [await _next(f, c) for c in (1.0, 2.0, 3.0)] == [1, 2, 3]
    assert (await _delete(f, 2, user_b["headers"])).status_code == 404
    assert (await _delete(f, 2)).status_code == 200
    assert (await _delete(f, 2)).status_code == 404
    assert await _numbers(f) == [3, 1]
    assert (await _subflow(f))["changed"] is False

    assert (await _delete(f, 3)).status_code == 200
    now = await _subflow(f)
    assert (now["version"]["number"], now["changed"], now["next_version"]) == (1, True, 4)
    assert (await _delete(f, 1)).status_code == 200
    assert (await _subflow(f))["version"] is None
    assert await _next(f, 3.0) == 4


async def test_a_version_in_use_stays(drawn, used):  # noqa: F811
    url = f"/api/v1/workflows/{used.pid}/{used.wid}/snapshots"
    saved = (await used.c.post(url, headers=used.h)).json()["id"]
    r = await _delete(drawn, 1)
    assert r.status_code == 409 and r.json()["detail"] == "Version 1 is used in User / W"
    assert await _numbers(drawn) == [1]

    await _next(drawn, 2.0)
    r = await used.c.post(
        f"/api/v1/nodes/{used.ids['frame']}/subflow-update", json={"version": 2}, headers=used.h
    )
    assert r.status_code == 200, r.text
    assert (await _delete(drawn, 1)).status_code == 200

    # History that names it still opens, with ordinary nodes.
    assert (await used.c.post(f"{url}/{saved}/restore", headers=used.h)).status_code == 200
    nodes = await _nodes(used)
    assert "logistic_regression" in {n["node_name"] for n in nodes}
    assert not any(n["parent_id"] or n["node_name"] == "subflow" for n in nodes)
