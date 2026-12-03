from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CategoryIn(BaseModel):
    name: str = Field(min_length=1)
    description: str | None = None


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    is_active: bool | None = None


class CategoryOut(ORM):
    id: int
    name: str
    description: str | None
    is_active: bool


class BenefitIn(BaseModel):
    name: str = Field(min_length=1)
    type: Literal["transport", "discount", "payment"]
    description: str | None = None


class BenefitUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    is_active: bool | None = None


class BenefitOut(ORM):
    id: int
    name: str
    type: str
    description: str | None
    is_active: bool


class LinkIn(BaseModel):
    benefit_id: int
    valid_from: date
    valid_to: date | None = None


class RuleIn(BaseModel):
    required_doc_type: str | None = None
    min_age: int | None = Field(default=None, ge=0)
    max_age: int | None = Field(default=None, ge=0)
    description: str | None = None


class RuleOut(ORM):
    id: int
    category_id: int
    required_doc_type: str | None
    min_age: int | None
    max_age: int | None
    description: str | None


class BenefitPeriodOut(BaseModel):
    id: int
    name: str
    type: str
    description: str | None
    valid_from: date
    valid_to: date | None


class CategoryBenefitsOut(BaseModel):
    category: CategoryOut
    benefits: list[BenefitPeriodOut]
    rules: list[RuleOut]


class VerificationIn(BaseModel):
    application_id: int
    citizen_id: int
    category_id: int
    birth_date: date
    document_types: list[str] = []


class ExternalCheckIn(BaseModel):
    system_name: str = "ПФР (заглушка)"


class ResultOut(ORM):
    check_type: str
    passed: bool
    details: str | None
    checked_at: datetime


class ExternalOut(ORM):
    system_name: str
    sent_at: datetime
    response_status: str | None
    response_at: datetime | None


class VerificationOut(BaseModel):
    id: int
    application_id: int
    citizen_id: int
    category_id: int
    status: str
    started_at: datetime
    finished_at: datetime | None
    results: list[ResultOut]
    external_requests: list[ExternalOut]
