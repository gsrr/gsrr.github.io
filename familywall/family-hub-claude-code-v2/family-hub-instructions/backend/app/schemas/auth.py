import uuid

from pydantic import BaseModel, Field

from app.schemas.common import CleanStr, StrictModel


class RegisterIn(StrictModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    display_name: CleanStr = Field(min_length=1, max_length=50)


class LoginIn(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class MePatch(StrictModel):
    display_name: CleanStr = Field(min_length=1, max_length=50)


class UserOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str


class CsrfOut(BaseModel):
    csrf_token: str
