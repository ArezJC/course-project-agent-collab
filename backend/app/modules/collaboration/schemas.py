"""协作命令的字段边界。"""
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.common.schemas import StrictModel

Identifier = Annotated[int, Field(gt=0, le=2**53 - 1)]
Reason = Annotated[str, Field(min_length=1, max_length=300)]


class Course(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    term: str = Field(min_length=1, max_length=40)


class Policy(StrictModel):
    mode: Literal["OFF", "SCAFFOLD_ONLY", "FULL"]


class Enrollment(StrictModel):
    active: bool
    can_create: bool


class Profile(StrictModel):
    weekly_hours: int = Field(ge=0, le=168)
    skills: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(max_length=20)

    @field_validator("skills")
    @classmethod
    def unique(cls, skills: list[str]) -> list[str]:
        return list(dict.fromkeys(skills))


class Transfer(StrictModel):
    target_id: Identifier
    reason: Reason | None = None


class Assignment(StrictModel):
    withdraw: bool = False
    assignee_id: Identifier | None
    reason: Reason


class Start(StrictModel):
    task_version: Identifier
