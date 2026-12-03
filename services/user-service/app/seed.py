import os

from sqlmodel import Session, SQLModel, select

from .db import engine
from .models import Role, User
from .security import hash_password

ROLES = ("citizen", "employee", "admin")


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        for name in ROLES:
            if session.exec(select(Role).where(Role.name == name)).first() is None:
                session.add(Role(name=name))
        session.commit()

        # первый администратор создаётся из переменных окружения
        email = os.getenv("ADMIN_EMAIL")
        password = os.getenv("ADMIN_PASSWORD")
        if email and password and session.exec(select(User).where(User.email == email.lower())).first() is None:
            admin_role = session.exec(select(Role).where(Role.name == "admin")).one()
            session.add(User(email=email.lower(), phone="-", password_hash=hash_password(password),
                             role_id=admin_role.id))
            session.commit()
