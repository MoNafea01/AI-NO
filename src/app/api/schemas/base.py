"""Base Pydantic schemas with common configuration."""

from typing import Any, Union

from pydantic import BaseModel, ConfigDict, EmailStr  # noqa: F401


class BaseSchema(BaseModel):
    """Base schema with common configuration."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        arbitrary_types_allowed=True,
    )


# A node given either as its id or as an object
JSONOrId = Union[dict, str, Any]
