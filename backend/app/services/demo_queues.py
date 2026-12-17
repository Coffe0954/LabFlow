"""Поддержка показательных очередей. Вызывается под блокировкой строки очереди."""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ACTIVE_STATUSES,
    EntryStatus,
    Lab,
    Queue,
    QueueEntry,
    QueueStatus,
    User,
    UserRole,
)

REPLAY_AFTER = timedelta(hours=6)


async def replenish(db: AsyncSession, queue: Queue, now: datetime) -> bool:
    if queue.demo_capacity is None or queue.status != QueueStatus.open:
        return False

    active = set(
        await db.scalars(
            select(QueueEntry.student_id)
            .join(QueueEntry.student)
            .where(
                QueueEntry.queue_id == queue.id,
                QueueEntry.status.in_(ACTIVE_STATUSES),
                User.demo_fixture.is_(True),
            )
        )
    )
    missing = queue.demo_capacity - len(active)
    if missing <= 0:
        return False

    labs = list(
        await db.scalars(
            select(Lab).where(Lab.discipline_id == queue.discipline_id).order_by(Lab.number)
        )
    )
    if not labs:
        return False

    # Сначала берём тех, кто ещё не сдавал; затем тех, чьи записи самые старые.
    history = (
        select(QueueEntry.student_id, func.max(QueueEntry.id).label("last_entry"))
        .where(QueueEntry.queue_id == queue.id)
        .group_by(QueueEntry.student_id)
        .subquery()
    )
    available = await db.execute(
        select(User.id, history.c.last_entry)
        .outerjoin(history, history.c.student_id == User.id)
        .where(User.demo_fixture.is_(True), User.role == UserRole.student, User.id.not_in(active))
        .order_by(history.c.last_entry.asc().nulls_first(), User.id)
        .limit(missing)
        .with_for_update(of=User, read=True, key_share=True, skip_locked=True)
    )
    new_entries = [
        QueueEntry(
            queue_id=queue.id,
            student_id=student_id,
            created_at=now,
            labs=[labs[(student_id + (last_entry or 0)) % len(labs)]],
        )
        for student_id, last_entry in available.all()
    ]
    db.add_all(new_entries)
    return bool(new_entries)


async def refresh_timers(db: AsyncSession, queue: Queue, now: datetime) -> bool:
    if queue.demo_capacity is None or queue.status != QueueStatus.open:
        return False
    entries = list(
        await db.scalars(
            select(QueueEntry)
            .join(QueueEntry.student)
            .where(
                QueueEntry.queue_id == queue.id,
                QueueEntry.demo_replay.is_(True),
                QueueEntry.status == EntryStatus.called,
                QueueEntry.called_at <= now - REPLAY_AFTER,
                User.demo_fixture.is_(True),
            )
            .order_by(QueueEntry.id)
        )
    )
    for index, entry in enumerate(entries):
        assert entry.called_at is not None
        waited = entry.called_at - entry.created_at
        entry.called_at = now - timedelta(minutes=6 - index % 6)
        entry.created_at = entry.called_at - waited
    return bool(entries)
