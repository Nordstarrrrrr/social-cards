import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from .db import get_session
from .models import Role, User
from .security import decode_access_token

bearer = HTTPBearer()


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    session: Session = Depends(get_session),
) -> User:
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен")
    user = session.get(User, int(payload["sub"]))
    if user is None or user.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь недоступен")
    return user


def require_admin(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> User:
    role = session.get(Role, user.role_id)
    if role is None or role.name != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Нужна роль администратора")
    return user
