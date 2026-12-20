"""Helper that builds, wires and runs one workflow through the API."""

import asyncio

from app.engine.repositories.execution import EnginePersistence


class Flow:
    def __init__(self, client, headers, pid, wid):
        self.c, self.h, self.pid, self.wid = client, headers, pid, wid
        self.ids: dict[str, int] = {}

    async def add(self, key, node_name, **body):
        r = await self.c.post(
            f"/api/v1/nodes/?project_id={self.pid}&workflow_id={self.wid}",
            json={"node_name": node_name, **body},
            headers=self.h,
        )
        assert r.status_code == 201, r.text
        self.ids[key] = r.json()["id"]
        return r.json()

    async def put(self, key, **body):
        r = await self.c.put(f"/api/v1/nodes/{self.ids[key]}", json=body, headers=self.h)
        assert r.status_code == 200, r.text

    async def get(self, key):
        return (await self.c.get(f"/api/v1/nodes/{self.ids[key]}", headers=self.h)).json()

    async def result(self, key):
        r = await self.c.get(f"/api/v1/nodes/{self.ids[key]}/result", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    async def wire(self, *edges, out_ports=True):
        """Each edge is ``(source, "group:port", target, target_port_name)``."""
        ins, outs = {}, {}
        for src, port, dst, name in edges:
            ins.setdefault(dst, {})[name] = f"{self.ids[src]}:{port}"
            outs.setdefault(src, {})[f"{dst}.{name}"] = f"{self.ids[dst]}:0:0"
        for key, ports in ins.items():
            await self.put(key, in_ports=ports)
        if out_ports:
            for key, ports in outs.items():
                await self.put(key, out_ports=ports)

    async def start(self, *changed):
        """Create a run without executing it; returns the task's arguments."""
        changed_ids = [self.ids[k] for k in changed]
        r = await self.c.post(
            f"/api/v1/workflows/{self.pid}/{self.wid}/run", json=changed_ids, headers=self.h
        )
        assert r.status_code == 200, r.text
        return dict(
            run_id=r.json()["run_id"],
            project_id=self.pid,
            workflow_id=self.wid,
            changed_node_ids=changed_ids,
        )

    async def execute(self, task_args):
        """Run the Celery task body in-process."""
        from app.tasks.workflow import execute_workflow

        await asyncio.to_thread(execute_workflow.apply, kwargs=task_args)

    async def status(self, run_id):
        """Return ``(run_status, {key: (step_status, error)})``."""
        run = (await self.c.get(f"/api/v1/workflows/runs/{run_id}", headers=self.h)).json()
        names = {v: k for k, v in self.ids.items()}
        return run["status"], {
            names.get(s["node_id"], s["node_id"]): (s["status"], s["error"]) for s in run["steps"]
        }

    async def run(self, *changed):
        args = await self.start(*changed)
        await self.execute(args)
        return await self.status(args["run_id"])

    def data(self, key):
        return EnginePersistence.load_data(self.ids[key], project_id=self.pid)
