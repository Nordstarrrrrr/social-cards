from datetime import date, datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    # храним время в UTC без привязки к часовому поясу
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role(SQLModel, table=True):
    __tablename__ = "roles"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)  # citizen / employee / admin


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    phone: str
    password_hash: str
    role_id: int = Field(foreign_key="roles.id")
    status: str = Field(default="active")  # active / blocked
    created_at: datetime = Field(default_factory=utcnow)


class Citizen(SQLModel, table=True):
    __tablename__ = "citizens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True)
    last_name: str
    first_name: str
    middle_name: str | None = None
    birth_date: date
    snils: str
    address: str


class RefreshToken(SQLModel, table=True):
    __tablename__ = "refresh_tokens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(index=True)
    expires_at: datetime
    revoked: bool = Field(default=False)
