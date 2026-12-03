from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class IssueIn(BaseModel):
    citizen_id: int
    application_id: int | None = None
    benefit_ids: list[int] = Field(min_length=1)
    valid_years: int = Field(default=5, ge=1, le=10)


class ReasonIn(BaseModel):
    reason: str | None = None


class RenewIn(BaseModel):
    years: int = Field(default=5, ge=1, le=10)


class ReissueIn(BaseModel):
    application_id: int | None = None
    valid_years: int = Field(default=5, ge=1, le=10)
    reason: str | None = None


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    reason: str | None
    changed_at: datetime
    changed_by: int | None


class CardOut(BaseModel):
    id: int
    citizen_id: int
    application_id: int | None
    card_number: str
    status: str
    issued_at: datetime
    valid_until: date
    benefit_ids: list[int]
    history: list[HistoryOut]
