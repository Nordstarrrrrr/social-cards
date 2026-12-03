from datetime import date, datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Category(SQLModel, table=True):
    __tablename__ = "categories"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    description: str | None = None
    is_active: bool = True


class Benefit(SQLModel, table=True):
    __tablename__ = "benefits"

    id: int | None = Field(default=None, primary_key=True)
    name: str
    type: str  # transport / discount / payment
    description: str | None = None
    is_active: bool = True


class CategoryBenefit(SQLModel, table=True):
    __tablename__ = "category_benefits"

    category_id: int = Field(foreign_key="categories.id", primary_key=True)
    benefit_id: int = Field(foreign_key="benefits.id", primary_key=True)
    valid_from: date
    valid_to: date | None = None


class EligibilityRule(SQLModel, table=True):
    __tablename__ = "eligibility_rules"

    id: int | None = Field(default=None, primary_key=True)
    category_id: int = Field(foreign_key="categories.id", index=True)
    required_doc_type: str | None = None
    min_age: int | None = None
    max_age: int | None = None
    description: str | None = None


class VerificationRequest(SQLModel, table=True):
    __tablename__ = "verification_requests"

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(index=True)  # заявление хранится в application-service
    citizen_id: int
    category_id: int = Field(foreign_key="categories.id")
    status: str = "pending"  # pending / passed / failed
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None


class VerificationResult(SQLModel, table=True):
    __tablename__ = "verification_results"

    id: int | None = Field(default=None, primary_key=True)
    request_id: int = Field(foreign_key="verification_requests.id", index=True)
    check_type: str  # documents / age / category
    passed: bool
    details: str | None = None
    checked_at: datetime = Field(default_factory=utcnow)


class ExternalRequest(SQLModel, table=True):
    __tablename__ = "external_requests"

    id: int | None = Field(default=None, primary_key=True)
    request_id: int = Field(foreign_key="verification_requests.id", index=True)
    system_name: str
    sent_at: datetime = Field(default_factory=utcnow)
    response_status: str | None = None
    response_at: datetime | None = None
