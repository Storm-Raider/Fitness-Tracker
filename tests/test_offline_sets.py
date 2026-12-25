"""Sets logged without signal (2026-12-25): the phone keeps them and sends them
later (app/static/set_queue.js), possibly more than once and possibly long after
the session looked abandoned."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.routes.workouts import set_http_client

CID = "q0123456789abcdef"


async def _bench(client) -> int:
    items = (await client.get("/api/exercises")).json()["exercises"]
    return next(e["id"] for e in items if e["name"] == "Bench Press")


async def _start(client) -> int:
    return (await client.post("/workouts", json={})).json()["id"]


async def _sets(db, wid) -> list[dict]:
    async with db.execute("SELECT * FROM sets WHERE workout_id = ? ORDER BY id", (wid,)) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def _age(db, wid, hours=2):
    await db.execute("UPDATE workouts SET started_at = datetime('now','localtime',?) WHERE id = ?",
                     (f"-{hours} hours", wid))
    await db.commit()


@pytest.mark.asyncio
async def test_a_resent_set_is_saved_once_with_the_latest_numbers(client, db):
    ex, wid = await _bench(client), await _start(client)
    body = {"exercise_id": ex, "reps": 5, "weight_kg": 60, "client_id": CID}
    first = await client.post(f"/workouts/{wid}/sets", json=body)
    again = await client.post(f"/workouts/{wid}/sets", json={**body, "reps": 6, "rpe": 9})
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    rows = await _sets(db, wid)
    assert len(rows) == 1 and rows[0]["reps"] == 6 and rows[0]["rpe"] == 9


@pytest.mark.asyncio
async def test_a_resent_record_is_still_a_record_but_announced_once(client, monkeypatch):
    monkeypatch.setenv("WEBHOOK_URL", "http://hook.test/x")
    http = MagicMock()
    http.post = AsyncMock(return_value=MagicMock(status_code=200))
    set_http_client(http)
    try:
        ex, wid = await _bench(client), await _start(client)
        body = {"exercise_id": ex, "reps": 5, "weight_kg": 60, "client_id": CID}
        assert (await client.post(f"/workouts/{wid}/sets", json=body)).json()["is_pr"] is True
        assert (await client.post(f"/workouts/{wid}/sets", json=body)).json()["is_pr"] is True
        assert http.post.await_count == 1
    finally:
        set_http_client(None)


@pytest.mark.asyncio
async def test_sets_without_a_client_id_are_never_merged(client, db):
    ex, wid = await _bench(client), await _start(client)
    for _ in range(2):
        await client.post(f"/workouts/{wid}/sets", json={"exercise_id": ex, "reps": 5, "weight_kg": 60})
    assert len(await _sets(db, wid)) == 2


@pytest.mark.asyncio
async def test_removing_an_unconfirmed_set_works_whether_or_not_it_arrived(client, db):
    ex, wid = await _bench(client), await _start(client)
    url = f"/workouts/{wid}/sets/by-client/{CID}"
    assert (await client.delete(url)).status_code == 204
    await client.post(f"/workouts/{wid}/sets",
                      json={"exercise_id": ex, "reps": 5, "weight_kg": 60, "client_id": CID})
    assert (await client.delete(url)).status_code == 204
    assert await _sets(db, wid) == []


@pytest.mark.asyncio
async def test_a_session_cleared_as_empty_comes_back_with_its_first_set(client, db):
    """Started with signal, every set logged without: opening Sessions first
    must not cost the workout."""
    ex, wid = await _bench(client), await _start(client)
    await _age(db, wid)
    async with db.execute("SELECT started_at FROM workouts WHERE id = ?", (wid,)) as cur:
        started = (await cur.fetchone())["started_at"]
    await client.get("/workouts")
    async with db.execute("SELECT 1 FROM workouts WHERE id = ?", (wid,)) as cur:
        assert await cur.fetchone() is None

    r = await client.post(f"/workouts/{wid}/sets",
                          json={"exercise_id": ex, "reps": 5, "weight_kg": 60, "client_id": CID})
    assert r.status_code == 201
    async with db.execute("SELECT started_at, ended_at FROM workouts WHERE id = ?", (wid,)) as cur:
        row = await cur.fetchone()
    assert row["started_at"] == started and row["ended_at"] is None
    await client.get("/workouts")
    assert len(await _sets(db, wid)) == 1


@pytest.mark.asyncio
async def test_a_session_the_user_deleted_stays_deleted(client, db):
    ex, wid = await _bench(client), await _start(client)
    await client.delete(f"/workouts/{wid}")
    r = await client.post(f"/workouts/{wid}/sets",
                          json={"exercise_id": ex, "reps": 5, "weight_kg": 60, "client_id": CID})
    assert r.status_code == 404 and r.json()["detail"] == "Session not found"


@pytest.mark.asyncio
async def test_another_users_cleared_session_cannot_be_revived(client, db):
    ex, wid = await _bench(client), await _start(client)
    await _age(db, wid)
    await client.get("/workouts")
    await db.execute("INSERT INTO users(id, username, password_hash) VALUES (99, 'other', 'x')")
    await db.execute("UPDATE deleted_items SET user_id = 99")
    await db.commit()
    r = await client.post(f"/workouts/{wid}/sets", json={"exercise_id": ex, "reps": 5, "weight_kg": 60})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_pages_carry_the_queue_for_the_signed_in_user_only(client, anon_client):
    html = (await client.get("/workouts", headers={"Accept": "text/html"})).text
    assert "set_queue.js" in html and 'data-user="1"' in html
    assert "set_queue.js" not in (await anon_client.get("/login")).text
