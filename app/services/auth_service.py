from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.security import create_token, hash_password, verify_password
from app.persistence.models import Base, User


class AuthService:
    def __init__(self, db_url: str):
        if db_url.startswith("sqlite:///") and ":memory:" not in db_url:
            path = Path(db_url.removeprefix("sqlite:///"))
            path.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
        self.engine = create_engine(db_url, connect_args=connect_args)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.seed_default_admin()

    def seed_default_admin(self) -> None:
        with self.Session() as session:
            existing = session.execute(
                select(User).where(User.email == settings.admin_email)
            ).scalar_one_or_none()
            if existing is not None:
                return
            session.add(User(
                email=settings.admin_email,
                password_hash=hash_password(settings.admin_password),
                role="ADMIN",
                created_at=datetime.utcnow(),
            ))
            session.commit()

    def login(self, email: str, password: str) -> dict | None:
        if not email or not password:
            return None
        with self.Session() as session:
            user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is None or not verify_password(password, user.password_hash):
                return None
            return {
                "token": create_token({"sub": user.email, "role": user.role}),
                "user": {"email": user.email, "role": user.role},
            }

    def me(self, email: str) -> dict | None:
        with self.Session() as session:
            user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is None:
                return None
            return {"email": user.email, "role": user.role}