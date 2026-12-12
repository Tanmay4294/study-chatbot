from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Cited(BaseModel):
    chunk_ids: list[UUID] = Field(min_length=1)


class Definition(Cited):
    term: str = Field(min_length=1, max_length=120)
    meaning: str = Field(min_length=5, max_length=600)


class Flashcard(Cited):
    question: str = Field(min_length=5, max_length=300)
    answer: str = Field(min_length=1, max_length=600)
    difficulty: Literal["easy", "medium", "hard"] = "medium"


class Priority(Cited):
    topic: str = Field(min_length=1, max_length=120)
    level: Literal["High", "Medium", "Low"]
    reason: str = Field(min_length=10, max_length=300)


class Section(Cited):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
