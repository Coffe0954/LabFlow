from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select

from app.api.deps import AdminUser, CurrentUser, DbSession, conflict, forbidden, not_found
from app.core.security import create_access_token, hash_password, verify_password
from app.models import EntryStatus, Queue, QueueEntry, User, UserRole
from app.schemas.user import LoginIn, RegisterIn, TokenOut, UserAdminUpdate, UserOut
from app.services import queue_service as qs
from app.ws.hub import hub

router = APIRouter(tags=["auth"])


def _token(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id, user.role),
        user=UserOut.model_validate(user),
    )


@router.post("/auth/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterIn, db: DbSession) -> TokenOut:
    """Регистрация. Все новые пользователи — студенты; роль меняет администратор."""
    email = data.email.lower()
    if await db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise conflict("Пользователь с таким email уже есть")
    user = User(
        email=email,
        password_hash=hash_password(data.password),
        full_name=data.full_name.strip(),
        group=data.group.strip() if data.group else None,
        role=UserRole.student,
    )
    db.add(user)
    await db.commit()
    return _token(user)


@router.post("/auth/login", response_model=TokenOut)
async def login(data: LoginIn, db: DbSession) -> TokenOut:
    user = await db.scalar(select(User).where(func.lower(User.email) == data.email.lower()))
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный email или пароль")
    return _token(user)


@router.get("/auth/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user


# --- Управление пользователями (admin) ---


@router.get("/users", response_model=list[UserOut], tags=["admin"])
async def list_users(_: AdminUser, db: DbSession) -> list[User]:
    return list(await db.scalars(select(User).order_by(User.full_name)))


@router.patch("/users/{user_id}", response_model=UserOut, tags=["admin"])
async def update_user(user_id: int, data: UserAdminUpdate, admin: AdminUser, db: DbSession) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise not_found("Пользователь не найден")
    if user.id == admin.id and data.role is not None and data.role != UserRole.admin:
        raise conflict("Нельзя снять роль администратора с самого себя")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.commit()
    return user


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["admin"],
    responses={
        401: {"description": "Требуется вход"},
        403: {"description": "Недостаточно прав"},
        404: {"description": "Пользователь не найден"},
        409: {"description": "Нельзя удалить собственную учётную запись"},
    },
)
async def delete_user(user_id: int, admin: AdminUser, db: DbSession) -> Response:
    """Удалить пользователя вместе с его записями, результатами и созданными очередями."""
    if user_id == admin.id:
        raise conflict("Нельзя удалить собственную учётную запись")

    # Блокируем обе учётные записи в одном порядке и заново проверяем роль администратора.
    locked_users = await db.scalars(
        select(User)
        .where(User.id.in_([admin.id, user_id]))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    users = {user.id: user for user in locked_users}
    actor = users.get(admin.id)
    if actor is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия истекла, войдите снова")
    if actor.role != UserRole.admin:
        raise forbidden()
    user = users.get(user_id)
    if user is None:
        raise not_found("Пользователь не найден")

    entry_queues = select(QueueEntry.queue_id).where(QueueEntry.student_id == user_id)
    queues = list(
        await db.scalars(
            select(Queue)
            .where((Queue.teacher_id == user_id) | Queue.id.in_(entry_queues))
            .order_by(Queue.id)
            .with_for_update(key_share=True)
        )
    )
    deleted_queue_ids = {queue.id for queue in queues if queue.teacher_id == user_id}
    for queue in queues:
        if queue.id in deleted_queue_ids:
            continue
        waiting_id = await db.scalar(
            select(QueueEntry.id).where(
                QueueEntry.queue_id == queue.id,
                QueueEntry.student_id == user_id,
                QueueEntry.status == EntryStatus.waiting,
            )
        )
        if waiting_id is not None:
            await qs.shift_pins_before_removal(db, queue, waiting_id)

    await db.delete(user)
    await db.commit()

    await hub.disconnect_deleted(user_id, deleted_queue_ids)
    for queue in queues:
        if queue.id not in deleted_queue_ids:
            await qs.publish(db, queue.id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
