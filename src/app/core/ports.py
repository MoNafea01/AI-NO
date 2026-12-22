"""Port-reference helpers.

A port reference is the string ``"node_id:key"`` stored in a node's ``in_ports``:
an output of that node, by its key in the catalog.
These helpers are pure string work with no engine or DB dependencies.
"""

from app.core.ids import parse_id


def ref_node_id(ref) -> str:
    """Return the node id part of a port reference."""
    node_id = str(ref).partition(":")[0]
    return parse_id(node_id) or node_id


def remap_port_refs(ports: dict | None, mapping: dict[str, str]) -> dict:
    """Rewrite the ``node_id`` prefix of each port ref through ``mapping``.

    ``mapping`` is old id → new id.  Refs whose node id is absent from the
    mapping, and non-string refs, are copied through unchanged.  Used when
    cloning a workflow or restoring a snapshot with freshly generated node ids.
    """
    if not ports:
        return {}
    remapped: dict = {}
    for port_name, ref in ports.items():
        if not isinstance(ref, str):
            remapped[port_name] = ref
            continue
        _, separator, port = ref.partition(":")
        node_id = ref_node_id(ref)
        remapped[port_name] = mapping.get(node_id, node_id) + separator + port
    return remapped


def without_subflow_ports(in_ports: dict | None, subflow_ports: dict) -> dict:
    """The connections as if the inputs and outputs of subflows were not there.

    ``subflow_ports`` has those nodes by id.  Each hands over what is connected to it, so what is
    connected to one counts as connected to its own source; if that has none, it is left out.
    """
    found = {}
    for key, ref in (in_ports or {}).items():
        seen = set()
        while ref and (node_id := ref_node_id(ref)) in subflow_ports:
            if node_id in seen:
                ref = None
                break
            seen.add(node_id)
            ref = (subflow_ports[node_id].in_ports or {}).get("Value")
        if ref:
            found[key] = ref
    return found
