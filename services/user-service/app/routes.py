from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from .db import get_session
from .deps import get_current_user, require_admin
from .models import Citizen, RefreshToken, Role, User, utcnow
from .schemas import (CitizenOut, LoginIn, RefreshIn, RegisterIn, TokenOut,
                      UserOut, UserUpdateIn)
from .security import (REFRESH_TTL, create_access_token, hash_password,
                       hash_token, new_refresh_token, verify_password)

auth_router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])


def _role_by_name(session: Session, name: str) -> Role:
    return session.exec(select(Role).where(Role.name == name)).one()


def _user_out(session: Session, user: User) -> UserOut:
    role = session.get(Role, user.role_id)
    citizen = session.exec(select(Citizen).where(Citizen.user_id == user.id)).first()
    citizen_out = None
    if citizen:
        citizen_out = CitizenOut(
            last_name=citizen.last_name, first_name=citizen.first_name,
            middle_name=citizen.middle_name, birth_date=citizen.birth_date,
            snils=citizen.snils, address=citizen.address,
        )
    return UserOut(
        id=user.id, email=user.email, phone=user.phone, role=role.name,
        status=user.status, created_at=user.created_at, citizen=citizen_out,
    )


def _issue_tokens(session: Session, user: User) -> TokenOut:
    role = session.get(Role, user.role_id)
    refresh = new_refresh_token()
    session.add(RefreshToken(user_id=user.id, token_hash=hash_token(refresh),
                             expires_at=utcnow() + REFRESH_TTL))
    session.commit()
    return TokenOut(access_token=create_access_token(user.id, role.name), refresh_token=refresh)


def _revoke_all_tokens(session: Session, user_id: int) -> None:
    for rt in session.exec(select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked == False)):  # noqa: E712
        rt.revoked = True
        session.add(rt)


# UC1.1 Зарегистрироваться
@auth_router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterIn, session: Session = Depends(get_session)):
    email = data.email.lower()
    if session.exec(select(User).where(User.email == email)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Пользователь с таким email уже есть")
    user = User(email=email, phone=data.phone, password_hash=hash_password(data.password),
                role_id=_role_by_name(session, "citizen").id)
    session.add(user)
    session.flush()
    session.add(Citizen(user_id=user.id, last_name=data.last_name, first_name=data.first_name,
                        middle_name=data.middle_name, birth_date=data.birth_date,
                        snils=data.snils, address=data.address))
    session.commit()
    session.refresh(user)
    return _user_out(session, user)


# UC1.2 Войти в систему
@auth_router.post("/login", response_model=TokenOut)
def login(data: LoginIn, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == data.email.lower())).first()
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный email или пароль")
    if user.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Учётная запись заблокирована")
    return _issue_tokens(session, user)


@auth_router.post("/refresh", response_model=TokenOut)
def refresh(data: RefreshIn, session: Session = Depends(get_session)):
    rt = session.exec(select(RefreshToken).where(
        RefreshToken.token_hash == hash_token(data.refresh_token))).first()
    if rt is None or rt.revoked or rt.expires_at < utcnow():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный refresh-токен")
    user = session.get(User, rt.user_id)
    if user is None or user.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь недоступен")
    rt.revoked = True  # старый токен больше не работает
    session.add(rt)
    return _issue_tokens(session, user)


@users_router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return _user_out(session, user)


# UC1.3 Управлять пользователями и ролями
@users_router.get("", response_model=list[UserOut])
def list_users(_: User = Depends(require_admin), session: Session = Depends(get_session)):
    return [_user_out(session, u) for u in session.exec(select(User).order_by(User.id))]


@users_router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserUpdateIn, admin: User = Depends(require_admin),
                session: Session = Depends(get_session)):
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
    if user.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нельзя менять свою роль и статус")
    if data.role is not None:
        user.role_id = _role_by_name(session, data.role).id
    if data.status is not None:
        user.status = data.status
    session.add(user)
    _revoke_all_tokens(session, user.id)  # после изменений старые токены отзываются
    session.commit()
    session.refresh(user)
    return _user_out(session, user)
