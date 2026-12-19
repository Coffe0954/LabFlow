from datetime import datetime, timedelta

import pytest

from app.core.config import settings
from app.demo_data import DEFENSE_SESSION, MOSCOW, PRACTICE_DISCIPLINE, PROJECTOR_DISCIPLINE
from app.models import DemoSeed
from app.seed import seed
from tests.conftest import Api


async def test_demo_seed_playthrough_and_repeat(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "seed_demo", True)
    for role in ("ADMIN", "TEACHER", "STUDENT"):
        monkeypatch.setenv(f"SEED_{role}_PASSWORD", "local-test-password")
    assert (await api.client.get("http://test/ready")).status_code == 503
    await seed(api.factory)
    ready = await api.client.get("http://test/ready")
    assert ready.status_code == 200 and ready.headers["X-LabFlow-Demo-Seed"] == "ready"

    async def login(role: str) -> dict[str, str]:
        auth = await api.ok(
            "POST", "/auth/login", {}, json={"email": role, "password": "local-test-password"}
        )
        return {"Authorization": f"Bearer {auth['access_token']}"}

    teacher, student = await login("teacher"), await login("student")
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


async def test_defense_session_updates_existing_demo_once(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    for role in ("TEACHER", "STUDENT"):
        monkeypatch.setenv(f"SEED_{role}_PASSWORD", "local-test-password")
    await seed(api.factory)
    auth = await api.ok(
        "POST", "/auth/login", {}, json={"email": "teacher", "password": "local-test-password"}
    )
    teacher = {"Authorization": f"Bearer {auth['access_token']}"}
    old = await api.ok("GET", "/queues?mine=true", teacher)
    old_ids = {row["id"] for row in old}
    old_archive = await api.ok("GET", "/queues?mine=true&status=closed", teacher)
    async with api.factory() as db:
        marker = await db.get(DemoSeed, DEFENSE_SESSION)
        assert marker is not None
        await db.delete(marker)
        await db.commit()

    before = datetime.now(MOSCOW)
    await seed(api.factory)
    after = datetime.now(MOSCOW)
    await seed(api.factory)
    queues = await api.ok("GET", "/queues?mine=true", teacher)
    fresh = [row for row in queues if row["id"] not in old_ids]
    assert len(queues) == 4 and len(fresh) == 2
    assert [row for row in queues if row["id"] in old_ids] == old
    assert await api.ok("GET", "/queues?mine=true&status=closed", teacher) == old_archive
    for row in fresh:
        ends = datetime.fromisoformat(f"{row['date']}T{row['ends_at']}").replace(tzinfo=MOSCOW)
        assert before + timedelta(hours=2) <= ends <= after + timedelta(hours=2)
    projector = next(row for row in fresh if row["discipline_title"] == PROJECTOR_DISCIPLINE)
    state = await api.ok("GET", f"/queues/{projector['id']}", teacher)
    assert len(state["in_progress"]) == 6 and len(state["waiting"]) == 24
    practice = next(row for row in fresh if row["discipline_title"] == PRACTICE_DISCIPLINE)
    assert practice["waiting_count"] == 3
