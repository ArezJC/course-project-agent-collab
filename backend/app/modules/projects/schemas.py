from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    course_id: int = Field(gt=0, le=2**53 - 1)
    title: str = Field(min_length=1, max_length=160)
    initial_requirement: str = Field(default="", max_length=12000)

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value):
        return value.strip() if isinstance(value, str) else value
