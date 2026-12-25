"""The images of a Data Loader, looked at before anything runs."""

import base64
import io
import zipfile

from PIL import Image

from app.engine.gallery import PAGE


def _picture(colour: str, side: int = 400) -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (side, side // 2), colour).save(file, "PNG")
    return file.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return file.getvalue()


async def _loader(flow, name: str, content: bytes) -> str:
    r = await flow.c.post(
        f"/api/v1/files/?project_id={flow.pid}", files={"file": (name, content)}, headers=flow.h
    )
    assert r.status_code in (200, 201), r.text
    await flow.add(name, "data_loader", params={"dataset_path": r.json()["name"]})
    return f"/api/v1/nodes/{flow.ids[name]}/images?project_id={flow.pid}"


async def test_the_images_of_each_class(make_flow, user_b):
    flow = await make_flow()
    files = {f"all/red/{i:02}.png": _picture("red") for i in range(PAGE + 3)}
    files |= {"all/blue/a.png": _picture("blue"), "all/blue/b.png": b"not an image"}
    files |= {"loose.jpg": b"", "all/notes.txt": b"", "__MACOSX/red/._1.png": b""}
    at = await _loader(flow, "images.zip", _zip(files))

    r = await flow.c.get(at, headers=flow.h)
    assert r.status_code == 200, r.text
    assert r.json()["outside"] == 1
    blue, red = r.json()["classes"]
    assert (blue["name"], blue["count"], red["name"], red["count"]) == ("blue", 2, "red", PAGE + 3)
    good, broken = blue["images"]
    assert good["name"] == "all/blue/a.png" and broken["image"] is None
    with Image.open(io.BytesIO(base64.b64decode(good["image"]))) as image:
        assert image.size == (180, 90)
    names = [i["name"] for i in red["images"]]
    assert len(names) == 4 and names[-1] > f"all/red/{PAGE // 2}.png"  # from all over it

    async def page(start):
        r = await flow.c.get(at, params={"of": "red", "start": start}, headers=flow.h)
        assert r.status_code == 200 and r.json()["count"] == PAGE + 3, r.text
        return [i["name"] for i in r.json()["images"]]

    both = await page(0) + await page(PAGE)
    assert both == sorted(n for n in files if n.startswith("all/red"))
    assert (await flow.c.get(at, headers=user_b["headers"])).status_code == 404


async def test_what_has_no_images(make_flow):
    flow = await make_flow()
    await flow.add("iris", "data_loader", params={"dataset_name": "iris"})
    await flow.add("gone", "data_loader", params={"dataset_path": "gone.zip"})
    await flow.add("out", "data_loader", params={"dataset_path": "../../x.zip"})
    ways = {
        n: f"/api/v1/nodes/{flow.ids[n]}/images?project_id={flow.pid}"
        for n in ("iris", "gone", "out")
    }
    ways["flat"] = await _loader(flow, "flat.zip", _zip({"1.png": _picture("red")}))
    ways["bad"] = await _loader(flow, "bad.zip", b"not a zip")
    ways["table"] = await _loader(flow, "table.csv", b"a,b\n1,2\n")
    for name, why in {
        "iris": "does not read images",
        "gone": "missing",
        "out": "missing",
        "flat": "one folder of images per class",
        "bad": "cannot be read",
        "table": "Only a zip file",
    }.items():
        r = await flow.c.get(ways[name], headers=flow.h)
        assert r.status_code == 400 and why in r.json()["detail"], (name, r.text)
