"""The user's own note on an exercise: saved once, there every time they do it."""
import pytest

from tests.conftest import COOKIE_NAME, _seed_session, _test_session_token

HTML = {"Accept": "text/html"}


async def _bench(client):
    lib = (await client.get("/api/exercises")).json()
    return next(e["id"] for e in lib["exercises"] if e["name"] == "Bench Press")


async def _notes(client):
    return (await client.get("/api/exercises")).json()["notes"]


@pytest.mark.asyncio
async def test_save_change_and_remove(client):
    bench = await _bench(client)
    url = f"/exercises/{bench}/note"
    assert await _notes(client) == {}
    assert (await client.put(url, json={"note": "  Seat 4\nnarrow grip "})).json() == {"note": "Seat 4\nnarrow grip"}
    assert await _notes(client) == {str(bench): "Seat 4\nnarrow grip"}
    assert (await client.put(url, json={"note": "Seat 5"})).status_code == 200
    assert await _notes(client) == {str(bench): "Seat 5"}
    assert '"Seat 5"' in (await client.get(f"/exercises/{bench}", headers=HTML)).text
    assert (await client.put(url, json={"note": "  "})).json() == {"note": ""}
    assert await _notes(client) == {}


@pytest.mark.asyncio
async def test_bad_requests(client):
    bench = await _bench(client)
    assert (await client.put(f"/exercises/{bench}/note", json={"note": "x" * 300})).status_code == 200
    assert (await client.put(f"/exercises/{bench}/note", json={"note": "x" * 301})).status_code == 422
    assert (await client.put("/exercises/999999/note", json={"note": "x"})).status_code == 404


@pytest.mark.asyncio
async def test_the_page_escapes_a_note_with_sets_logged_too(client, db):
    bench = await _bench(client)
    await db.execute("INSERT INTO workouts(id, user_id) VALUES (1, 1)")
    await db.execute("INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, user_id) VALUES (1, ?, 5, 80, 1)", (bench,))
    await client.put(f"/exercises/{bench}/note", json={"note": "</script><b>seat 4"})
    page = (await client.get(f"/exercises/{bench}", headers=HTML)).text
    assert "seat 4" in page and "</script><b>" not in page


@pytest.mark.asyncio
async def test_a_note_is_only_its_owners(client, db):
    bench = await _bench(client)
    await client.put(f"/exercises/{bench}/note", json={"note": "Mine"})
    await db.execute("INSERT INTO users(id, username, password_hash) VALUES (2, 'other', 'x')")
    await _seed_session(db, user_id=2, sid="sid-2")
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, _test_session_token(user_id=2, sid="sid-2"))
    assert await _notes(client) == {}
    await client.put(f"/exercises/{bench}/note", json={"note": "Theirs"})
    async with db.execute("SELECT user_id, note FROM exercise_notes ORDER BY user_id") as cur:
        assert [tuple(r) for r in await cur.fetchall()] == [(1, "Mine"), (2, "Theirs")]
