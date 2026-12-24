"""Making a subflow out of nodes that are already in a workflow.

What the nodes take from outside becomes the subflow's inputs, and what others take from them its
outputs.  In the workflow the nodes can then become a use of the subflow.  They stay the same
rows, so their results stay; it is the reverse of ``use.unpack``.
"""

import asyncio
from collections.abc import Callable

from sqlalchemy import select

from app.core import catalog
from app.core.catalog import SUBFLOW_FRAME, SUBFLOW_INPUT, SUBFLOW_OUTPUT
from app.core.ids import new_id
from app.core.ports import ref_node_id, remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow
from app.services.subflows.blueprint import blueprint, title
from app.services.subflows.use import files_of, params_here


class FoldError(ValueError):
    """These nodes cannot become a subflow."""


def _namer() -> Callable[[str], str]:
    taken = set()

    def name(wanted: str) -> str:
        wanted = wanted.replace("_", " ")
        found, number = wanted, 2
        while found in taken:
            found, number = f"{wanted} {number}", number + 1
        taken.add(found)
        return found

    return name


def _place(node) -> tuple[float, float]:
    gui = node.gui_meta or {}
    return gui.get("location_x") or 0, gui.get("location_y") or 0


def _chosen(nodes: list[Node], ids: set[str]) -> list[Node]:
    chosen = [n for n in nodes if n.id in ids]
    if any(n.node_name == SUBFLOW_FRAME or n.parent_id for n in chosen):
        raise FoldError(
            "A subflow cannot be put in another subflow yet. Leave it out of the selection"
        )
    # One that only works for its side effect, a Saver, stays outside and takes an output.
    chosen = [n for n in chosen if (catalog.component(n.node_name) or {}).get("outputs")]
    if not chosen:
        raise FoldError("Choose at least one node that gives something")
    return chosen


def _ports(chosen: list[Node], others: list[Node]) -> tuple[dict[str, str], dict[str, str]]:
    """The name of the input for each thing taken from outside, and of the output for each given."""
    ids = {n.id for n in chosen}
    inputs, outputs = {}, {}
    name = _namer()
    for node in chosen:
        for key, ref in (node.in_ports or {}).items():
            if ref and ref_node_id(ref) not in ids and ref not in inputs:
                port = catalog.input_port(node.node_name, key)
                inputs[ref] = name(port["name"] if port else key)

    given = [r for n in others for r in (n.in_ports or {}).values() if r and ref_node_id(r) in ids]
    used = {ref_node_id(r) for n in chosen for r in (n.in_ports or {}).values() if r}
    used |= set(map(ref_node_id, given))
    for node in chosen:  # the last ones, which nothing takes from yet
        if node.id not in used:
            groups = catalog.output_groups(node.node_name, node.params)
            group = (node.gui_meta or {}).get("output_group") or 0
            group = group if group < len(groups) else 0
            given += [f"{node.id}:{p['key']}" for p in groups[group]["ports"]]
    by_id = {n.id: n for n in chosen}
    name = _namer()
    for ref in dict.fromkeys(given):
        source = by_id[ref_node_id(ref)]
        port = catalog.output_port(source.node_name, ref.partition(":")[2], source.params)
        outputs[ref] = name(port["name"] if port else title(source))
    return inputs, outputs


async def _nodes(session, project_id: str, workflow_id: str) -> list[Node]:
    rows = await session.execute(
        select(Node)
        .where(Node.workflow_id == workflow_id, Node.project_id == project_id)
        .order_by(Node.id)
    )
    return list(rows.scalars().all())


async def ports_of(
    session_factory, project_id: str, workflow_id: str, node_ids: list[str]
) -> dict[str, list[dict]]:
    """The inputs and outputs that a subflow of these nodes would have, and what each is for."""
    async with session_factory() as session:
        nodes = await _nodes(session, project_id, workflow_id)
    chosen = _chosen(nodes, set(node_ids))
    inside = {n.id for n in chosen}
    others = [n for n in nodes if n.id not in inside]
    inputs, outputs = _ports(chosen, others)
    by_id = {n.id: n for n in nodes}

    def shown(node: Node) -> str:
        """Its name on the canvas, where a node of a used subflow is only that subflow."""
        return title(by_id.get(node.parent_id, node))

    def users(ref: str) -> list[str]:
        return list(dict.fromkeys(shown(n) for n in others if ref in (n.in_ports or {}).values()))

    def source(ref: str) -> str | None:
        node = by_id.get(ref_node_id(ref))
        return shown(node) if node else None

    return {
        "inputs": [{"name": name, "source": source(ref)} for ref, name in inputs.items()],
        "outputs": [
            {"name": name, "source": source(ref), "used_by": users(ref)}
            for ref, name in outputs.items()
        ],
    }


async def make_subflow(
    session_factory,
    user_id: str,
    project_id: str,
    workflow_id: str,
    node_ids: list[str],
    name: str,
    description: str,
    replace: bool,
) -> tuple[Project, SubflowVersion, str | None]:
    """A subflow with copies of the nodes, already published.

    With ``replace`` the nodes become a use of it; also returns that use's frame.
    """
    async with session_factory() as session:
        nodes = await _nodes(session, project_id, workflow_id)
        chosen = _chosen(nodes, set(node_ids))
        inside = {n.id for n in chosen}
        others = [n for n in nodes if n.id not in inside]
        inputs, outputs = _ports(chosen, others)

        subflow = Project(
            id=new_id(), user_id=user_id, name=name, description=description, kind="subflow"
        )
        canvas = Workflow(id=new_id(), project_id=subflow.id, name="Subflow")
        ids = {n.id: new_id() for n in chosen}
        left = min(x for x, _ in map(_place, chosen))
        right = max(x for x, _ in map(_place, chosen))
        top = min(y for _, y in map(_place, chosen))

        def port(node_name: str, called: str, number: int, value: str | None) -> Node:
            x = -320 if node_name == SUBFLOW_INPUT else right - left + 320
            return Node(
                id=new_id(),
                node_name=node_name,
                params={},
                gui_meta={"displayed_name": called, "location_x": x, "location_y": number * 150},
                in_ports={"Value": value} if value else {},
            )

        # What reads something from outside reads it from the subflow's input instead.
        takes = {
            ref: port(SUBFLOW_INPUT, called, i, None)
            for i, (ref, called) in enumerate(inputs.items())
        }
        gives = {
            ref: port(SUBFLOW_OUTPUT, called, i, remap_port_refs({"": ref}, ids)[""])
            for i, (ref, called) in enumerate(outputs.items())
        }

        def moved(in_ports: dict | None) -> dict:
            found = {
                k: f"{takes[r].id}:Value" if r in takes else r for k, r in (in_ports or {}).items()
            }
            return remap_port_refs(found, ids)

        drawn = [
            Node(
                id=ids[n.id],
                node_name=n.node_name,
                params=n.params or {},
                gui_meta={
                    **(n.gui_meta or {}),
                    "location_x": _place(n)[0] - left,
                    "location_y": _place(n)[1] - top,
                },
                in_ports=moved(n.in_ports),
            )
            for n in chosen
        ]
        drawn += [*takes.values(), *gives.values()]
        for node in drawn:
            node.project_id, node.workflow_id = subflow.id, canvas.id
            node.status = "pending"
        made = await asyncio.to_thread(blueprint, drawn, project_id)
        if made.problems:
            raise FoldError(". ".join(made.problems))

        files = await asyncio.to_thread(params_here, made.nodes, project_id, subflow.id)
        for node in drawn:
            node.params = files[node.id]
        version = SubflowVersion(
            project_id=subflow.id,
            number=1,
            note="",
            nodes=[{**n, "params": files[n["id"]]} for n in made.nodes],
            inputs=made.inputs,
            outputs=made.outputs,
        )
        for step in ([subflow], [canvas], [*drawn, version]):
            session.add_all(step)
            await session.flush()

        frame_id = None
        if replace:
            # Where the last of them was: nothing else is there.
            spot = max(map(_place, chosen))
            frame = Node(
                id=new_id(),
                node_name=SUBFLOW_FRAME,
                params={
                    "subflow_id": subflow.id,
                    "version": 1,
                    "files": files_of({ids[n.id]: n.params or {} for n in chosen}),
                },
                gui_meta={"displayed_name": name, "location_x": spot[0], "location_y": spot[1]},
            )
            frame_id = frame.id
            session.add(frame)
            await session.flush()

            def copy(ref: str | None, origin: Node) -> Node:
                return Node(
                    id=new_id(),
                    node_name=origin.node_name,
                    params={},
                    gui_meta=origin.gui_meta,
                    in_ports={"Value": ref},
                    parent_id=frame_id,
                    origin_id=origin.id,
                )

            takes_here = {ref: copy(ref, origin) for ref, origin in takes.items()}
            gives_here = {ref: copy(ref, origin) for ref, origin in gives.items()}
            for node in (frame, *takes_here.values(), *gives_here.values()):
                node.project_id, node.workflow_id = project_id, workflow_id
                node.status = "pending"
            session.add_all([*takes_here.values(), *gives_here.values()])
            for group, through in ((chosen, takes_here), (others, gives_here)):
                for node in group:
                    found = {
                        k: f"{through[r].id}:Value" if r in through else r
                        for k, r in (node.in_ports or {}).items()
                    }
                    if found != (node.in_ports or {}):
                        node.in_ports = found
            origins = {n["id"]: n for n in version.nodes}
            for node in chosen:
                node.parent_id, node.origin_id = frame_id, ids[node.id]
                node.gui_meta = origins[ids[node.id]]["gui_meta"]
        await session.commit()
        await session.refresh(subflow)
        await session.refresh(version)
        return subflow, version, frame_id
