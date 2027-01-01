from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.common.schemas import StrictModel

Label = Annotated[str, Field(min_length=1, max_length=500)]
TaskId = Annotated[str, Field(pattern=r"^T[1-9][0-9]{0,5}$")]


class Edge(StrictModel):
    task_id: TaskId
    kind: Literal["HARD", "SOFT"]
    contract_ref: str | None = Field(None, max_length=48)

    @field_validator("contract_ref")
    @classmethod
    def blank_contract(cls, value):
        return value or None


class Check(StrictModel):
    id: str = Field(pattern=r"^T[1-9][0-9]{0,5}-C[1-9][0-9]{0,5}$")
    text: Label
    item_id: str = Field(min_length=1, max_length=32)
    contribution: Label


class Task(StrictModel):
    id: TaskId
    title: Label
    type: Literal["SOURCE", "REPORT"]
    delivery: Label
    skills: list[Label] = Field(min_length=1, max_length=8)
    hours: int = Field(ge=2, le=8)
    assignee_id: int | None = Field(gt=0, le=2**53-1)
    due_at: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    dependencies: list[Edge] = Field(max_length=128)
    checks: list[Check] = Field(min_length=1, max_length=512)


class Plan(StrictModel):
    architecture: Label
    interface: Label
    contract_ref: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    tasks: list[Task] = Field(min_length=1, max_length=128)


class GeneratePlan(StrictModel):
    action: Literal["GENERATE_PLAN"]
    model: Literal["deepseek-flash"] | None = None
    context_run_id: int | None = Field(None, gt=0, le=2**53-1)
    draft: Plan | None = None

    @model_validator(mode="after")
    def pair(self):
        if self.model and self.draft is None:
            return self
        if (self.context_run_id is None) != (self.draft is None):
            raise ValueError("编辑须引用当前运行")
        return self
