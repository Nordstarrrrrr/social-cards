import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterIn(BaseModel):
    email: EmailStr
    phone: str
    password: str = Field(min_length=8)
    last_name: str
    first_name: str
    middle_name: str | None = None
    birth_date: date
    snils: str
    address: str

    @field_validator("snils")
    @classmethod
    def check_snils(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v)
        if len(digits) != 11:
            raise ValueError("СНИЛС должен содержать 11 цифр")
        return digits


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class CitizenOut(BaseModel):
    last_name: str
    first_name: str
    middle_name: str | None
    birth_date: date
    snils: str
    address: str


class UserOut(BaseModel):
    id: int
    email: str
    phone: str
    role: str
    status: str
    created_at: datetime
    citizen: CitizenOut | None = None


class UserUpdateIn(BaseModel):
    role: Literal["citizen", "employee", "admin"] | None = None
    status: Literal["active", "blocked"] | None = None
