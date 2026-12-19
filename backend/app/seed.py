"""Подготовить демонстрацию: python -m app.seed.

Создаёт демо-аккаунты и три очереди. Повторный запуск сохраняет состояние очередей.
"""

import asyncio
import os

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.db.base import utcnow
from app.db.session import SessionLocal
from app.demo_data import populate_demo_scenarios, refresh_defense_session
from app.models import User, UserRole

# Демо-аккаунты с простыми логинами — ТОЛЬКО для локальной разработки.
# (логин, ФИО, роль, переменная окружения с паролем, старый email для переименования)
DEMO_PASSWORD = "1234"
USERS = [
    ("admin", "Администратор", UserRole.admin, "SEED_ADMIN_PASSWORD", "admin@labflow.local"),
    (
        "teacher",
        "Петров Пётр Петрович",
        UserRole.teacher,
        "SEED_TEACHER_PASSWORD",
        "teacher@labflow.local",
    ),
    (
        "student",
        "Иванов Иван",
        UserRole.student,
        "SEED_STUDENT_PASSWORD",
        "student@labflow.local",
    ),
]


async def seed(session_factory: async_sessionmaker[AsyncSession] = SessionLocal) -> None:
    async with session_factory() as db:
        if db.get_bind().dialect.name == "postgresql":
            # Два контейнера при выкладке не должны одновременно загрузить один набор.
            await db.execute(text("SELECT pg_advisory_xact_lock(1280197580)"))

        users: dict[UserRole, User] = {}
        for login, name, role, env, old_email in USERS:
            password = os.environ.get(env) or (
                "" if settings.environment == "production" else DEMO_PASSWORD
            )
            user = await db.scalar(select(User).where(User.email == login))
            if user is None:
                user = await db.scalar(select(User).where(User.email == old_email))
            if user is not None:
                if user.role != role:
                    print(f"Пропускаю «{login}»: роль существующего аккаунта не совпадает")
                    continue
                if password:
                    user.email = login
                    if not verify_password(password, user.password_hash):
                        user.password_hash = hash_password(password)
            else:
                if not password:
                    print(f"Пропускаю «{login}»: не задана переменная {env}")
                    continue
                user = User(
                    email=login,
                    password_hash=hash_password(password),
                    full_name=name,
                    group="М8О-312БВ-24" if role == UserRole.student else None,
                    role=role,
                )
                db.add(user)
            users[role] = user

        teacher, student = users.get(UserRole.teacher), users.get(UserRole.student)
        if teacher is None or student is None:
            raise RuntimeError(
                "Для демо-очередей нужны аккаунты teacher и student. "
                "При первом запуске задайте SEED_TEACHER_PASSWORD и SEED_STUDENT_PASSWORD."
            )
        now = utcnow()
        added = await populate_demo_scenarios(db, teacher, student, now)
        refreshed = not added and await refresh_defense_session(db, teacher, now)
        await db.commit()
    if refreshed:
        print("Подготовлены две свежие очереди на двухчасовой показ.")
    else:
        print("Добавлены три демо-очереди." if added else "Демо-очереди уже были загружены.")


if __name__ == "__main__":
    asyncio.run(seed())
