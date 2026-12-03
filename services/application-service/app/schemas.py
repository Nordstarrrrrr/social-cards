from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DocumentIn(BaseModel):
    doc_type: str = Field(min_length=1)
    file_ref: str = Field(min_length=1)


class ApplicationIn(BaseModel):
    type: Literal["issue", "renew", "reissue"]
    category_id: int
    documents: list[DocumentIn] = Field(min_length=1)


class VerificationResultIn(BaseModel):
    passed: bool
    comment: str | None = None


class DecisionIn(BaseModel):
    approved: bool
    comment: str | None = None


class DocumentOut(ORM):
    doc_type: str
    file_ref: str
    uploaded_at: datetime


class HistoryOut(ORM):
    status: str
    changed_at: datetime
    changed_by: int


class ApplicationOut(BaseModel):
    id: int
    citizen_id: int
    type: str
    category_id: int
    status: str
    created_at: datetime
    updated_at: datetime
    reviewer_id: int | None
    decision_comment: str | None
    documents: list[DocumentOut]
    history: list[HistoryOut]
