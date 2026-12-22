"""The node catalog, read only.

It comes from ``components.json`` with the code, so a new version of AI-NO brings
its nodes with it: there is nothing to sync or to edit through the API.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.core import catalog
from app.core.auth import get_current_user

from ...schemas.response import ComponentResponse

components_router = APIRouter(prefix="/components", tags=["components"])


@components_router.get("/", response_model=list[ComponentResponse])
async def list_components(_user: dict = Depends(get_current_user)):
    return catalog.components()


@components_router.get("/category/{category}", response_model=list[ComponentResponse])
async def get_components_by_category(category: str, _user: dict = Depends(get_current_user)):
    return [c for c in catalog.components() if c["category_name"] == category.lower()]


@components_router.get("/{id}", response_model=ComponentResponse)
async def get_component(id: int, _user: dict = Depends(get_current_user)):
    for component in catalog.components():
        if component["id"] == id:
            return component
    raise HTTPException(status_code=404, detail="Component not found")
