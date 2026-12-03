import os

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

# Токен выдаёт user-service; здесь он только проверяется общим секретом
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"
STAFF = ("employee", "admin")

bearer = HTTPBearer()


class Principal(BaseModel):
    user_id: int
    role: str

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF


def get_principal(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> Principal:
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return Principal(user_id=int(payload["sub"]), role=payload["role"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен")


def require_roles(*roles: str):
    def checker(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
        return principal

    return checker
