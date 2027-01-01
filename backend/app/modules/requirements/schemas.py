"""需求生成、修订、确认及草案结构。"""
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.common.schemas import StrictModel

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
ItemId = Literal["F1", "N1", "A1", "A2"]
SCHEMA = {
    "F1": ("FUNCTIONAL", []),
    "N1": ("CONSTRAINT", ["F1"]),
    "A1": ("ACCEPTANCE", ["F1", "N1"]),
    "A2": ("ACCEPTANCE", ["F1", "N1"]),
}


class Decision(StrictModel):
    draft_version: int = Field(gt=0)
    decision: Literal["ACCEPT", "REJECT"]
    feedback: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def validate_feedback(self):
        if (self.decision == "REJECT") != (self.feedback is not None):
            raise ValueError("仅驳回时需要填写理由")
        return self


class Revision(StrictModel):
    model: Literal["deepseek-flash"] | None = None
    draft_version: int = Field(gt=0)
    changes: dict[ItemId, Text] = Field(min_length=1, max_length=4)


CourseId = Annotated[str, Field(pattern=r"^C(?:[1-9]|[12][0-9]|3[0-2])$")]


class Item(StrictModel):
    id: ItemId | CourseId
    kind: str
    text: Text
    related_ids: list[ItemId]


class Draft(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    scope: Text
    items: list[Item]
    missing_questions: list[str]


class GenerateSRS(StrictModel):
    model: Literal["deepseek-flash"] | None = None
    action: Literal["GENERATE_SRS"]
    context_run_id: int | None = Field(default=None, gt=0, le=2**53 - 1)
    user_input: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def check_pair(self):
        if (self.context_run_id is None) != (self.user_input is None):
            raise ValueError("补答必须同时提供前序运行和回答")
        return self
