"""The table of a Data Loader, looked at before anything runs."""

import io

import pandas as pd

from app.engine import table
from app.engine.table import MAX_COLUMNS, PAGE


async def _loader(flow, name: str, content: bytes) -> str:
    r = await flow.c.post(
        f"/api/v1/files/?project_id={flow.pid}", files={"file": (name, content)}, headers=flow.h
    )
    assert r.status_code in (200, 201), r.text
    await flow.add(name, "data_loader", params={"dataset_path": r.json()["name"]})
    return f"/api/v1/nodes/{flow.ids[name]}/table"


async def test_the_columns_and_rows_of_a_csv(make_flow, user_b):
    flow = await make_flow()
    lines = [f"{i / 2},{'' if i % 10 == 0 else 'Cairo'},{i % 3}" for i in range(PAGE + 5)]
    lines[1] = '007,"two\nlines",1'
    at = await _loader(flow, "homes.csv", "\n".join(["size,city,sold", *lines]).encode())
    where = {"project_id": flow.pid}

    r = await flow.c.get(at, params=where, headers=flow.h)
    assert r.status_code == 200, r.text
    found = r.json()
    assert (found["rows"], found["column_count"], found["missing"]) == (PAGE + 5, 3, 6)
    size, city, sold = found["columns"]
    assert size["kind"] == "number" and size["min"] == 0 and sum(size["bars"]) == PAGE + 5
    assert city["kind"] == "text" and city["missing"] == 6 and city["distinct"] == 2
    assert city["values"][0] == {"value": "Cairo", "count": PAGE - 2}
    # A few whole numbers are classes, not amounts.
    assert {v["value"] for v in sold["values"]} == {"0", "1", "2"} and "bars" not in sold

    async def rows(start):
        r = await flow.c.get(f"{at}/rows", params={**where, "start": start}, headers=flow.h)
        assert r.status_code == 200, r.text
        return r.json()

    first, rest = await rows(0), await rows(PAGE)
    assert (len(first), len(rest), await rows(PAGE * 9)) == (PAGE, 5, [])
    assert first[0] == ["0.0", None, "0"] and first[1] == ["007", "two\nlines", "1"]
    assert rest[0] == [str(PAGE / 2), None, str(PAGE % 3)]
    for path in (at, f"{at}/rows"):
        r = await flow.c.get(path, params=where, headers=user_b["headers"])
        assert r.status_code == 404


async def test_what_has_no_table(make_flow):
    flow = await make_flow()
    await flow.add("iris", "data_loader", params={"dataset_name": "iris"})
    await flow.add("gone", "data_loader", params={"dataset_path": "gone.csv"})
    await flow.add("out", "data_loader", params={"dataset_path": "../../x.csv"})
    ways = {n: f"/api/v1/nodes/{flow.ids[n]}/table" for n in ("iris", "gone", "out")}
    ways["empty"] = await _loader(flow, "empty.csv", b"")
    ways["uneven"] = await _loader(flow, "uneven.csv", b"a,b\n1,2\n1,2,3,4\n")
    ways["excel"] = await _loader(flow, "bad.xlsx", b"not excel")
    for name, why in {
        "iris": "does not read a file",
        "gone": "missing",
        "out": "missing",
        "empty": "cannot be read as a table",
        "uneven": "cannot be read as a table",
        "excel": "cannot be read as a table",
    }.items():
        for path in (ways[name], f"{ways[name]}/rows"):
            r = await flow.c.get(path, params={"project_id": flow.pid}, headers=flow.h)
            assert r.status_code == 400 and why in r.json()["detail"], (path, r.text)


def test_an_excel_file(tmp_path):
    path = str(tmp_path / "a.xlsx")
    when = pd.Timestamp("2026-01-02")
    pd.DataFrame({"n": [1, None, 3], "on": [True, False, True], "when": [when] * 3}).to_excel(
        path, index=False
    )
    found = table.summary_of(path)
    assert [c["kind"] for c in found["columns"]] == ["number", "text", "text"]
    assert found["columns"][1]["values"][0] == {"value": "True", "count": 2}
    assert table.rows_of(path, 0)[1] == [None, "False", "2026-01-02 00:00:00"]
    assert len(table.rows_of(path, 2)) == 1


def test_wide_odd_and_empty_columns(tmp_path):
    path = tmp_path / "a.csv"
    count = MAX_COLUMNS + 20
    path.write_text(",".join(f"c{i}" for i in range(count)) + "\n" + ",".join(["1"] * count))
    found = table.summary_of(str(path))
    assert found["column_count"] == count and len(found["columns"]) == MAX_COLUMNS
    assert found["columns"][-1]["name"] == f"c{count - 1}"
    assert len(table.rows_of(str(path), 0)[0]) == MAX_COLUMNS

    rows = [f",{'inf' if i == 0 else i},{10**16 + i},1e308" for i in range(20)]
    path.write_text("none,ends,near,far\n" + "\n".join(rows))
    none, ends, near, far = table.summary_of(str(path))["columns"]
    assert none["missing"] == 20 and none["distinct"] == 0 and "min" not in none
    assert (ends["min"], ends["max"], sum(ends["bars"])) == (1, 19, 19)
    assert near["distinct"] == 20 and far["distinct"] == 1

    path.write_text("a,b\n")
    assert table.summary_of(str(path))["rows"] == 0 and table.rows_of(str(path), 0) == []
    buffer = io.StringIO()
    pd.DataFrame({"long": ["x" * 5000]}).to_csv(buffer, index=False)
    path.write_text(buffer.getvalue())
    assert len(table.rows_of(str(path), 0)[0][0]) < 250
