"""The node catalog: every node's name, parameters and ports, from ``components.json``.

It ships with the code and is read once.  Nothing keeps a copy, so the palette, the
engine and the port table always describe the same nodes.
"""

import functools
import json
from pathlib import Path

PATH = Path(__file__).with_name("components.json")


@functools.cache
def raw() -> dict[str, list[dict]]:
    """The file as it is: ``{category: [node, ...]}``."""
    return json.loads(PATH.read_text(encoding="utf-8"))


@functools.cache
def components() -> tuple[dict, ...]:
    """Every node as the API describes it, in palette order."""
    found = []
    for category, items in raw().items():
        for item in items:
            found.append(
                {
                    "id": int(item["component_id"]),
                    "name": item["name"],
                    "displayed_name": item.get("display_name", ""),
                    "description": item.get("description", ""),
                    "order": int(item["component_id"]),
                    "category_name": category.lower().replace(" ", "_"),
                    "type": item.get("type", "general"),
                    "family": item.get("family", "general"),
                    "task": item.get("task", "general"),
                    "params": item.get("parameters"),
                    "inputs": item.get("inputs"),
                    "outputs": item.get("outputs"),
                }
            )
    return tuple(sorted(found, key=lambda c: c["order"]))
