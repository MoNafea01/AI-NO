"""Bodies of the sign-in endpoints."""

from typing import Annotated

from pydantic import AfterValidator, EmailStr, Field, StringConstraints

from app.api.schemas.base import BaseSchema
from app.core.ids import Id

from .security import MAX_PASSWORD_BYTES


def _fits_bcrypt(value: str) -> str:
    if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
    return value


NewPassword = Annotated[str, Field(min_length=8), AfterValidator(_fits_bcrypt)]


def _trimmed(min_length: int, max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


class Name(BaseSchema):
    first_name: Annotated[str, _trimmed(1, 50)]
    last_name: Annotated[str, _trimmed(0, 50)] | None = None


class Recovery(BaseSchema):
    recovery_question: Annotated[str, _trimmed(5, 200)]
    recovery_answer: Annotated[str, _trimmed(2, 200)]


class RegisterRequest(Name, Recovery):
    email: EmailStr
    password: NewPassword


class ChangePassword(BaseSchema):
    current_password: str = Field(..., max_length=200)
    password: NewPassword


class ChangeRecovery(Recovery):
    current_password: str = Field(..., max_length=200)


class RecoveryRequest(BaseSchema):
    email: str = Field(..., max_length=255)


class RecoveryQuestion(BaseSchema):
    question: str


class ResetPasswordRequest(RecoveryRequest):
    answer: str = Field(..., max_length=200)
    password: NewPassword


class RegisterResponse(BaseSchema):
    id: Id
    email: str


class RefreshRequest(BaseSchema):
    refresh_token: str


class TokenPairResponse(BaseSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    first_name: str | None = None
    last_name: str | None = None


class AccountOut(BaseSchema):
    email: str
    first_name: str | None = None
    last_name: str | None = None
