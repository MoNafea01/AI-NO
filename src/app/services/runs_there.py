"""Running a workflow of this computer on the server (local edition).

The project is synced, so the server has the same nodes with the same ids. Its results stay there,
and are only shown here. Data files are no part of syncing: a run needs them on the server, so they
are sent first, if the user agrees.
"""

import asyncio
import os
from urllib.parse import quote

from app.core.storage import resolve_dataset_path, sha256_of
from app.db.sql.repositories.node import NodeRepository
from app.services.account import AccountError, account_link
from app.services.sync import SyncError, sync


class FilesMissingError(Exception):
    """The server does not have these files as they are here."""

    def __init__(self, files: list[dict]):
        super().__init__("The server needs the data of this workflow")
        self.files = files


def _files_of(project_id: str, nodes: list) -> dict[str, list]:
    """The path of each data file that the workflow reads here, and the nodes that read it."""
    found: dict[str, list] = {}
    for node in nodes:
        name = str((node.params or {}).get("dataset_path") or "")
        # The synced node has only the file's name; inside a folder the server does not find it.
        if not name or (os.path.dirname(name) and not os.path.isabs(name)):
            continue
        try:
            path = resolve_dataset_path(name, project_id)
        except (PermissionError, FileNotFoundError):
            continue  # it can be on the server only
        if os.path.isfile(path):
            found.setdefault(path, []).append(node.id)
    return found


def _reason(answer) -> str:
    detail = answer.get("detail") if isinstance(answer, dict) else None
    return detail if isinstance(detail, str) else "The server did not do this"


class RunsThere:
    def __init__(self, link=account_link, sync=sync):
        self._link, self._sync = link, sync

    async def ask(self, method: str, path: str, body=None):
        """``(status, answer)`` of the server."""
        who = await self._who()
        return await asyncio.to_thread(self._link.request, who, method, path, body)

    async def pass_on(self, method: str, path: str, body, content_type: str | None):
        """``(status, headers, answer)`` of the server, to bytes that are sent as they are."""
        who = await self._who()
        return await asyncio.to_thread(self._link.pass_on, who, method, path, body, content_type)

    async def send_now(self, project_id: str) -> None:
        await self._sync.send_now(project_id)

    async def download(self, path: str, into) -> tuple[int, str | None]:
        who = await self._who()
        return await asyncio.to_thread(self._link.download, who, path, into)

    async def start(
        self, db, project_id: str, workflow_id: str, node_ids: list[str], send_files: bool
    ):
        """``(status, answer)`` of the server, which has everything the run needs by then.

        Raises ``FilesMissingError`` if files have to be sent and ``send_files`` does not allow it.
        """
        await self._sync.send_now(project_id)
        nodes = await NodeRepository(db).get_by_workflow(
            workflow_id=workflow_id, project_id=project_id
        )
        files = await asyncio.to_thread(_files_of, project_id, nodes)
        missing, replaced = await self._missing(project_id, files) if files else ([], [])
        if missing and not send_files:
            raise FilesMissingError(
                [{"name": os.path.basename(p), "size": os.path.getsize(p)} for p in missing]
            )
        for path in missing:
            await self._send(project_id, path)
        workflow = f"/workflows/{project_id}/{workflow_id}"
        if replaced and not node_ids:
            # A node that is done there does not run again because its file is another one.
            _, results = await self._checked("GET", f"{workflow}/results")
            node_ids = [r["node_id"] for r in results if r["status"] != "completed"]
        readers = [node_id for path in replaced for node_id in files[path]]
        return await self.ask("POST", f"{workflow}/run", sorted({*node_ids, *readers}))

    # ── Inside ──

    async def _who(self):
        who = await asyncio.to_thread(self._link.who)
        if not who:
            raise AccountError("Sign in first", 401)
        return who

    async def _checked(self, method: str, path: str, body=None):
        status, answer = await self.ask(method, path, body)
        if status >= 400:
            raise SyncError(_reason(answer), status)
        return status, answer

    async def _missing(self, project_id: str, files) -> tuple[list[str], list[str]]:
        """The files to send, and those of them that take the place of another one."""
        _, listed = await self._checked("GET", f"/files/?project_id={project_id}&digest=true")
        there = {f["name"]: f for f in listed}
        missing, replaced = [], []
        for path in files:
            known = there.get(os.path.basename(path))
            if known and known["size"] == os.path.getsize(path):
                if known["sha256"] == await asyncio.to_thread(sha256_of, path):
                    continue
            missing.append(path)
            if known:
                replaced.append(path)
        return missing, replaced

    async def _send(self, project_id: str, path: str) -> None:
        who = await self._who()
        query = f"/files/?project_id={quote(project_id)}&overwrite=true"
        status, answer = await asyncio.to_thread(self._link.upload, who, query, path)
        if status >= 400:
            raise SyncError(f"{os.path.basename(path)} was not sent: {_reason(answer)}", status)


runs_there = RunsThere()
