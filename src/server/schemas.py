"""Bodies of the sign-in endpoints."""

from pydantic import EmailStr, Field, field_validator

from app.api.schemas.base import BaseSchema
from app.core.ids import Id

from .security import MAX_PASSWORD_BYTES


class RegisterRequest(BaseSchema):
    email: EmailStr
    password: str = Field(..., min_length=8)

    @field_validator("password")
    @classmethod
    def _fits_bcrypt(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
        return value


class RegisterResponse(BaseSchema):
    id: Id
    email: str


class RefreshRequest(BaseSchema):
    refresh_token: str


class TokenPairResponse(BaseSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
