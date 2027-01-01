"""管理面只接收白名单业务字段，拒绝显式空值和空修改。"""
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.common.schemas import StrictModel
from app.modules.collaboration.schemas import Identifier, Reason

Role = Literal["TEACHER", "STUDENT"]
Name = Annotated[str, Field(min_length=1, max_length=80)]
LoginName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.@-]{1,80}$")]


class Fields(StrictModel):
    @model_validator(mode="after")
    def present(self) -> Self:
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("字段不可为空")
        return self


class Assignment(Fields):
    role: Role
    college_id: Identifier | None = None
    class_id: Identifier | None = None

    @model_validator(mode="after")
    def assigned(self) -> Self:
        if (self.role == "TEACHER") != bool(self.college_id) or (self.role == "STUDENT") != bool(self.class_id):
            raise ValueError("归属与身份不符")
        return self


class NewUser(Assignment):
    username: LoginName
    display_name: Name


class Access(Assignment):
    can_create_course: bool
    reason: Reason

    @model_validator(mode="after")
    def permission(self) -> Self:
        if self.role != "TEACHER" and self.can_create_course:
            raise ValueError("学生不能建课")
        return self


class UserPatch(Fields):
    display_name: Name | None = None
    active: bool | None = None
    college_id: Identifier | None = None
    class_id: Identifier | None = None


class NewOrg(Fields):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=100)
    college_id: Identifier | None = None
    major_id: Identifier | None = None


class OrgPatch(Fields):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    active: bool | None = None


class Publish(StrictModel):
    instruction_version: Name
    model_id: Name
    max_input_tokens: int = Field(ge=1, le=16000)
    max_output_tokens: int = Field(ge=1, le=2048)
    timeout_ms: int = Field(ge=1, le=40000)
    reason: Reason
