import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.demo_data import PRACTICE_DISCIPLINE, PROJECTOR_DISCIPLINE
from app.models import EntryStatus, QueueEntry, UserRole
from app.seed import seed
from tests.conftest import Api


async def _demo_login(api: Api, role: str) -> dict[str, str]:
    auth = await api.ok(
        "POST", "/auth/login", {}, json={"email": role, "password": "local-test-password"}
    )
    return {"Authorization": f"Bearer {auth['access_token']}"}


async def test_demo_seed_playthrough_and_repeat(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "seed_demo", True)
    for role in ("ADMIN", "TEACHER", "STUDENT"):
        monkeypatch.setenv(f"SEED_{role}_PASSWORD", "local-test-password")
    assert (await api.client.get("http://test/ready")).status_code == 503
    await seed(api.factory)
    ready = await api.client.get("http://test/ready")
    assert ready.status_code == 200 and ready.headers["X-LabFlow-Demo-Seed"] == "ready"
    assert ready.headers["X-LabFlow-Demo-Automation"] == "2"

    teacher, student = await _demo_login(api, "teacher"), await _demo_login(api, "student")
    queues = await api.ok("GET", "/queues?mine=true&status=open", teacher)
    closed = await api.ok("GET", "/queues?mine=true&status=closed", teacher)
    assert len(queues) == 2 and len(closed) == 1
    projector = next(q for q in queues if q["discipline_title"] == PROJECTOR_DISCIPLINE)
    practice = next(q for q in queues if q["discipline_title"] == PRACTICE_DISCIPLINE)
    projector_path, practice_path = f"/queues/{projector['id']}", f"/queues/{practice['id']}"

    state = await api.ok("GET", projector_path, teacher)
    assert len(state["waiting"]) == 24 and len(state["in_progress"]) == 6
    assert practice["waiting_count"] == 3
    assert await api.ok("GET", "/entries/me", student) == []

    archive = await api.ok("GET", f"/queues/{closed[0]['id']}/stats", teacher)
    assert (archive["passed"], archive["failed"], archive["left"]) == (6, 2, 1)
    history = await api.ok("GET", "/stats/me", student)
    assert [(row["status"], row["score"]) for row in history["entries"]] == [("passed", 100.0)]

    labs = await api.ok("GET", f"/labs?discipline_id={practice['discipline_id']}", student)
    entry = await api.ok(
        "POST", f"{practice_path}/entries", student, json={"lab_ids": [labs[0]["id"]]}
    )
    entry_path = f"/entries/{entry['id']}"
    await api.ok("PATCH", f"{entry_path}/status", teacher, json={"status": "called"})
    attempt = await api.ok("POST", f"{entry_path}/test/start", teacher, json={})
    active_test = await api.ok("GET", "/attempts/current", student)
    assert active_test["id"] == attempt["id"]
    assert len(active_test["questions"]) == 4
    await api.ok("PATCH", projector_path, teacher, json={"status": "closed"})

    await seed(api.factory)
    closed_after = await api.ok("GET", "/queues?mine=true&status=closed", teacher)
    assert {q["id"] for q in closed_after} == {projector["id"], closed[0]["id"]}
    assert await api.ok("GET", f"/queues/{closed[0]['id']}/stats", teacher) == archive
    practice_after = await api.ok("GET", practice_path, teacher)
    assert [row["id"] for row in practice_after["in_progress"]] == [entry["id"]]
    assert len(practice_after["waiting"]) == 3


async def test_demo_timers_and_replenishment(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    for role in ("TEACHER", "STUDENT"):
        monkeypatch.setenv(f"SEED_{role}_PASSWORD", "local-test-password")
    await seed(api.factory)
    teacher = await _demo_login(api, "teacher")
    student = await _demo_login(api, "student")
    other_teacher = await api.user(UserRole.teacher)
    queues = await api.ok("GET", "/queues?mine=true", teacher)
    projector = next(q for q in queues if q["discipline_title"] == PROJECTOR_DISCIPLINE)
    path = f"/queues/{projector['id']}"
    state = await api.ok("GET", path, teacher)
    automatic, manual = state["in_progress"][:2]
    manual_path = f"/entries/{manual['id']}/status"
    await api.ok("PATCH", manual_path, teacher, json={"status": "waiting"})
    await api.ok("PATCH", manual_path, teacher, json={"status": "called"})

    labs = await api.ok("GET", f"/labs?discipline_id={projector['discipline_id']}", student)
    real_entry = await api.ok("POST", f"{path}/entries", student, json={"lab_ids": [labs[0]["id"]]})
    async with api.factory() as db:
        postgres = db.get_bind().dialect.name == "postgresql"
        both = await db.scalars(
            select(QueueEntry).where(QueueEntry.id.in_([automatic["id"], manual["id"]]))
        )
        for entry in both:
            assert entry.called_at is not None
            entry.called_at -= timedelta(days=2)
            entry.created_at -= timedelta(days=2)
        await db.commit()
    before = await api.ok("GET", path, other_teacher)
    after = await api.ok("GET", path, teacher)
    before_calls = {row["id"]: row["called_at"] for row in before["in_progress"]}
    after_calls = {row["id"]: row["called_at"] for row in after["in_progress"]}
    assert after_calls[automatic["id"]] > before_calls[automatic["id"]]
    assert after_calls[manual["id"]] == before_calls[manual["id"]]
    same = await api.ok("GET", path, teacher)
    assert {row["id"]: row["called_at"] for row in same["in_progress"]} == after_calls

    async def finish_mock():
        return await api.client.patch(
            f"/entries/{automatic['id']}/status", headers=teacher, json={"status": "passed"}
        )

    # PostgreSQL проверяет реальную конкурентную блокировку, SQLite — повторный запрос.
    finished = (
        await asyncio.gather(finish_mock(), finish_mock())
        if postgres
        else [await finish_mock(), await finish_mock()]
    )
    assert sorted(result.status_code for result in finished) == [200, 409]
    state = await api.ok("GET", path, teacher)
    old_waiting = {row["id"] for row in before["waiting"]}
    newcomers = [row for row in state["waiting"] if row["id"] not in old_waiting]
    assert len(newcomers) == 1
    assert newcomers[0]["student_id"] != automatic["student_id"]
    assert state["finished_count"] == 1

    await api.ok("PATCH", path, teacher, json={"status": "closed"})
    leave = await api.client.delete(f"/entries/{newcomers[0]['id']}", headers=teacher)
    assert leave.status_code == 204
    await api.client.delete(f"/entries/{real_entry['id']}", headers=student)
    closed = await api.ok("GET", path, teacher)
    assert len(closed["waiting"]) + len(closed["in_progress"]) == 29
    await api.ok("PATCH", path, teacher, json={"status": "open"})
    opened = await api.ok("GET", path, teacher)
    assert len(opened["waiting"]) + len(opened["in_progress"]) == 30
    history = await api.ok("GET", "/stats/me", student)
    assert any(
        row["entry_id"] == real_entry["id"] and row["status"] == EntryStatus.left
        for row in history["entries"]
    )
