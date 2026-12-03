from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Application(SQLModel, table=True):
    __tablename__ = "applications"

    id: int | None = Field(default=None, primary_key=True)
    citizen_id: int = Field(index=True)  # пользователь из user-service
    type: str  # issue / renew / reissue
    category_id: int  # категория из benefit-service
    status: str = "new"  # new / checking / on_review / approved / rejected / completed
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    reviewer_id: int | None = None
    decision_comment: str | None = None


class ApplicationDocument(SQLModel, table=True):
    __tablename__ = "application_documents"

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="applications.id", index=True)
    doc_type: str
    file_ref: str
    uploaded_at: datetime = Field(default_factory=utcnow)


class ApplicationStatusHistory(SQLModel, table=True):
    __tablename__ = "application_status_history"

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="applications.id", index=True)
    status: str
    changed_at: datetime = Field(default_factory=utcnow)
    changed_by: int
