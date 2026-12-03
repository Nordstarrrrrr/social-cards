from datetime import date, datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Card(SQLModel, table=True):
    __tablename__ = "cards"

    id: int | None = Field(default=None, primary_key=True)
    citizen_id: int = Field(index=True)
    application_id: int | None = Field(default=None, index=True)
    card_number: str = Field(unique=True, index=True)
    status: str = "active"  # active / blocked / expired / replaced
    issued_at: datetime = Field(default_factory=utcnow)
    valid_until: date


class CardBenefit(SQLModel, table=True):
    __tablename__ = "card_benefits"

    card_id: int = Field(foreign_key="cards.id", primary_key=True)
    benefit_id: int = Field(primary_key=True)  # льгота из benefit-service


class CardStatusHistory(SQLModel, table=True):
    __tablename__ = "card_status_history"

    id: int | None = Field(default=None, primary_key=True)
    card_id: int = Field(foreign_key="cards.id", index=True)
    status: str
    reason: str | None = None
    changed_at: datetime = Field(default_factory=utcnow)
    changed_by: int | None = None
