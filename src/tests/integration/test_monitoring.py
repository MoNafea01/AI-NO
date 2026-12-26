"""What the user is told about the requests that programs sent."""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from sklearn.datasets import load_iris
from sklearn.model_selection import train_test_split

from app.engine.lineage import count_answers
from app.services.inference.monitoring import OTHERS, Counts, _answered

from .test_endpoints import (  # noqa: F401 - fixtures
    SETOSA,
    VIRGINICA,
    _ask,
    _clean_tables,
    _endpoint,
    _publish,
    _ready,
    make_flow,
    server,
)


async def _shown(flow, hours=24):
    r = await flow.c.get(f"/api/v1/inference/{flow.pid}/endpoint/monitoring?hours={hours}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_requests_are_counted(make_flow, server):  # noqa: F811
    _, flow = await make_flow(True)  # a network, which gives probabilities
    empty = await _shown(flow)
    assert empty["total"]["requests"] == 0 and empty["versions"] == []
    assert empty["trained"] is None
    assert len(empty["bars"]) == 24 and empty["step"] == 1
    made = await _publish(flow)
    name, key = made["endpoint"]["name"], made["key"]
    await _ready(flow)
    first = (await _ask(flow, name, key, [SETOSA, VIRGINICA])).json()["predictions"]
    assert (await _ask(flow, name, key)).status_code == 200
    assert (await _ask(flow, name, key, [[1]])).status_code == 422
    assert (await _ask(flow, name, "aino_wrong")).status_code == 401
    bad = await flow.c.post(
        f"/api/v1/predict/{name}", content=b"{", headers={"Authorization": f"Bearer {key}"}
    )
    assert bad.status_code == 422
    # What the user tries on the page is not a request of a program.
    at = f"/api/v1/inference/{flow.pid}/endpoint"
    assert (await flow.c.post(f"{at}/try", json={"rows": [SETOSA]})).status_code == 200

    shown = await _shown(flow)
    total = shown["total"]
    assert (total["requests"], total["rows"], total["failed"]) == (5, 3, 3)
    assert total["errors"] == {"wrong": 2, "key": 1}
    assert sum(total["classes"].values()) == 3 and first[0]["name"] in total["classes"]
    assert 0 < total["usual_ms"] <= total["slow_ms"] < 60_000
    answers = [first[0], first[0], first[1]]
    chances = [max(a["probabilities"].values()) for a in answers]
    assert total["sure"] == pytest.approx(sum(chances) / 3)
    assert total["mean"] is None
    # Next to what was in the training, called as the flow calls it.
    iris = load_iris()
    learned, _ = train_test_split(iris.target, test_size=0.2, random_state=1)
    parts = np.bincount(learned) / len(learned)
    assert shown["trained"]["classes"] == pytest.approx(dict(zip(iris.target_names, parts)))
    [version] = shown["versions"]
    assert version["number"] == 1 and version["requests"] == 2 and version["failed"] == 0
    assert sum(b["requests"] for b in shown["bars"]) == 5
    assert shown["bars"][-1]["versions"] == [1] or shown["bars"][-2]["versions"] == [1]

    # Another version, and a stopped endpoint.
    await flow.put("Response", params={"names": {"0": "A", "1": "B", "2": "C"}})
    await _publish(flow)
    for _ in range(100):
        if (await _ask(flow, name, key)).json()["version"] == 2:
            break
        time.sleep(0.1)
    await _endpoint(flow, running=False)
    assert (await _ask(flow, name, key)).status_code == 409
    shown = await _shown(flow)
    assert [v["number"] for v in shown["versions"]] == [2, 1]
    assert set(shown["versions"][0]["classes"]) <= {"A", "B", "C"}
    both = shown["trained"]["classes"]
    assert set(both) == {*iris.target_names, "A", "B", "C"} and sum(both.values()) == pytest.approx(
        1
    )
    second = shown["versions"][0]["rows"] / shown["total"]["rows"]
    assert both["A"] == pytest.approx(parts[0] * second)
    assert shown["total"]["errors"]["stopped"] == 1
    before = shown["total"]

    # Nothing that was sent is kept, and the numbers are still there after a restart.
    with sqlite3.connect(server.data_dir / "aino.db") as db:
        rows = db.execute("SELECT hour, counts FROM endpoint_hours").fetchall()
        kept = json.loads(rows[0][1])
        assert set(kept) == {"requests", "rows", "errors", "times", "classes", "sure", "numbers"}
        for days in (3, 20, 100):
            old = datetime.now(timezone.utc) - timedelta(days=days)
            db.execute(
                "INSERT INTO endpoint_hours (id, project_id, hour, version, counts) "
                "SELECT ?, project_id, ?, 1, ? FROM endpoint_hours LIMIT 1",
                (f"{days:032x}", old.strftime("%Y-%m-%d %H:00:00.000000"), rows[0][1]),
            )
    server.kill()
    server.start()
    assert (await _shown(flow))["total"] == before
    more = kept["requests"]
    week, month = await _shown(flow, 168), await _shown(flow, 720)
    assert week["total"]["requests"] == before["requests"] + more
    assert month["total"]["requests"] == before["requests"] + 2 * more
    assert 28 <= len(week["bars"]) <= 30 and len(month["bars"]) == 30 or len(month["bars"]) == 31
    assert sum(b["requests"] for b in month["bars"]) == month["total"]["requests"]
    for _ in range(100):  # what is too old goes
        with sqlite3.connect(server.data_dir / "aino.db") as db:
            left = db.execute("SELECT count(*) FROM endpoint_hours WHERE id = ?", (f"{100:032x}",))
            if left.fetchone() == (0,):
                break
        time.sleep(0.1)
    else:
        raise AssertionError("still there")
    r = await flow.c.get(f"/api/v1/inference/{flow.pid}/endpoint/monitoring?hours=5")
    assert r.status_code == 422
    assert (await flow.c.delete(f"/api/v1/projects/{flow.pid}")).status_code == 200


def test_numbers_and_many_classes():
    total = Counts()
    for value in (1.5, -2.0, 4.0):
        total.add(_answered([{"value": value}], 0.01))
    shown = total.shown()
    assert (shown["mean"], shown["least"], shown["most"]) == (pytest.approx(3.5 / 3), -2.0, 4.0)
    assert shown["classes"] == {} and shown["sure"] is None
    many = Counts()
    for i in range(150):
        many.add(_answered([{"value": f"text {i}"}], 0.01))
    assert len(many.classes) == 101 and many.classes[OTHERS] == 50


def test_times():
    total = Counts()
    for ms in [10] * 90 + [500] * 10:
        total.add(_answered([{"value": 1}], ms / 1000))
    assert total.time_of(0.5) == pytest.approx(10, rel=0.06)
    assert total.time_of(0.95) == pytest.approx(500, rel=0.06)
    assert Counts.of(json.loads(json.dumps(total.as_json()))) == total
    assert Counts().time_of(0.5) is None


def test_the_answers_of_a_training():
    assert count_answers(["b", "a", "b"]) == {"classes": {"b": 2, "a": 1}}
    assert count_answers(np.array([[1.0], [0.0], [1.0]])) == {
        "mean": pytest.approx(2 / 3),
        "classes": {"1": 2, "0": 1},
    }
    assert count_answers(np.eye(3)[[2, 0, 2]])["classes"] == {"2": 2, "0": 1}
    assert count_answers([1.5, 2.5]) == {"mean": 2.0}
    assert count_answers(np.arange(200)) == {"mean": 99.5}
    assert count_answers([str(i) for i in range(200)]) is None
    assert count_answers([1.0, float("nan")]) is None
    assert count_answers(np.ones((3, 2)) / 3) is None and count_answers([]) is None
