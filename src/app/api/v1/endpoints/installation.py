"""What an installed copy can change about itself (local edition only)."""

import asyncio
import multiprocessing
import os
import signal

from fastapi import APIRouter, HTTPException, status

from app.services.torch_setup import TorchSetupError, may_quit, torch_setup

from ...schemas.response import InstallationResponse, TorchChoice

installation_router = APIRouter(prefix="/installation", tags=["installation"])


async def _state() -> InstallationResponse:
    state = await asyncio.to_thread(torch_setup.state)
    return InstallationResponse(can_quit=may_quit(), torch=state)


@installation_router.get("/", response_model=InstallationResponse)
async def get_installation():
    """Which PyTorch is there, and how far a download is."""
    return await _state()


@installation_router.put("/torch", response_model=InstallationResponse)
async def put_torch(body: TorchChoice):
    """Install the CPU or GPU version in the background, or remove it."""
    change = [torch_setup.install, body.version] if body.version else [torch_setup.remove]
    try:
        await asyncio.to_thread(*change)
    except TorchSetupError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    return await _state()


@installation_router.delete("/torch/download", response_model=InstallationResponse)
async def cancel_download():
    await asyncio.to_thread(torch_setup.cancel)
    return await _state()


@installation_router.post("/quit", status_code=status.HTTP_202_ACCEPTED)
async def quit_app():
    """Close AI-NO.  There is no window to close."""
    if not may_quit():
        raise HTTPException(status.HTTP_409_CONFLICT, "Close AI-NO where you started it")
    # After the answer is sent. The server handles it like Ctrl+C.
    asyncio.get_running_loop().call_later(0.3, signal.raise_signal, signal.SIGINT)
    workers = [process.pid for process in multiprocessing.active_children()]
    return {"message": "Closing", "processes": [os.getpid(), *workers]}
