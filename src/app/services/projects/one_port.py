"""Designs from AI-NO 0.5.0 or earlier, where a Saver had two inputs and a Loader two outputs.

They were called "Node" and "Data", and one of the two was used. Exported files, and computers that
were not updated yet, still have them. The migration ``e9f0a1b2c3d4`` uses this for the database.
"""

_LOADER = ("node", "data")
_SAVER = ("Node", "Data")


def is_old_loader(node: dict) -> bool:
    """One that gives a single result. The others have the outputs that were saved, by their names."""
    return node.get("node_name") == "node_loader" and not (node.get("params") or {}).get("outputs")


def one_port(nodes: list[dict]) -> dict[str, dict]:
    """The new ``in_ports`` and ``gui_meta``, by id, of those nodes of a drawing that change."""
    old = {f"{n.get('id')}:{key}" for n in nodes if is_old_loader(n) for key in _LOADER}
    found = {}
    for node in nodes:
        before, look = node.get("in_ports") or {}, node.get("gui_meta") or {}
        ports, gui = dict(before), dict(look)
        if node.get("node_name") == "node_saver" and any(key in ports for key in _SAVER):
            taken = {key: ports.pop(key, None) for key in _SAVER}
            used = next((key for key in _SAVER if taken[key]), None)  # the one that was saved
            if used and not ports.get("Result"):
                ports["Result"] = taken[used]
                if used in (gui.get("marked_inputs") or []):
                    gui["marked_inputs"] = ["Result"]
        for key, ref in ports.items():
            if ref in old:
                ports[key] = f"{ref.partition(':')[0]}:result"
        if ports != before or gui != look:
            found[node["id"]] = {"in_ports": ports, "gui_meta": gui}
    return found
