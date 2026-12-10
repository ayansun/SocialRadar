from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from app.schemas.common import normalize_phrases
from app.schemas.tracker import check_no_overlap, clean_name


class SuggestRequest(BaseModel):
    description: str = Field(min_length=10, max_length=800)
    language: Literal["ru", "en"] = "ru"

    @field_validator("description")
    @classmethod
    def strip_description(cls, value):
        value = " ".join(value.split())
        if len(value) < 10:
            raise ValueError("Describe your service in at least 10 characters")
        return value


class Suggestion(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    keywords: list[str] = Field(min_length=1, max_length=3)
    excluded_keywords: list[str] = Field(max_length=8)
    explanation: str = Field(min_length=1, max_length=600)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value):
        return clean_name(value)

    @field_validator("keywords", "excluded_keywords")
    @classmethod
    def normalize_words(cls, value):
        return normalize_phrases(value)

    @model_validator(mode="after")
    def validate_words(self):
        if not self.keywords:
            raise ValueError("Empty keywords")
        check_no_overlap(self.keywords, self.excluded_keywords)
        if any(excluded in keyword for excluded in self.excluded_keywords for keyword in self.keywords):
            raise ValueError("An exclusion would block a suggested keyword")
        return self


class SuggestResponse(Suggestion):
    model: str
    cached: bool = False
