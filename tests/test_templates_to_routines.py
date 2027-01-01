"""Workout templates became routines (2026-12-31): each is copied once, for its owner."""
import pytest

from app.db import init_db, open_db


async def _own(conn):
    async with conn.execute(
        """SELECT r.id, r.user_id, r.name, re.exercise_id FROM routines r
           LEFT JOIN routine_exercises re ON re.routine_id = r.id
           WHERE r.user_id IS NOT NULL ORDER BY r.id, re.order_idx"""
    ) as cur:
        return [tuple(r) for r in await cur.fetchall()]


@pytest.mark.asyncio
async def test_templates_are_copied_once_and_kept(tmp_path):
    conn = await open_db(str(tmp_path / "t.db"))
    try:
        # A database from before the change: templates, no marker.
        await conn.execute("DELETE FROM app_meta WHERE key = 'templates_to_routines'")
        await conn.executescript("""
            INSERT INTO users(id, username, password_hash) VALUES (50, 'a', 'x'), (51, 'b', 'x');
            INSERT INTO workout_templates(id, user_id, name) VALUES (1, 50, 'Push'), (2, 51, 'Legs'), (3, 50, 'Empty');
            INSERT INTO workout_template_exercises(template_id, exercise_id, order_idx)
                VALUES (1, 9, 0), (1, 4, 1), (2, 7, 0);
        """)
        await init_db(conn)
        rows = await _own(conn)
        assert [r[1:] for r in rows] == [(50, "Push", 9), (50, "Push", 4), (51, "Legs", 7)]
        async with conn.execute("SELECT COUNT(*) FROM workout_templates") as cur:
            assert (await cur.fetchone())[0] == 3

        await conn.execute("DELETE FROM routines WHERE id = ?", (rows[0][0],))
        await init_db(conn)                                    # a restart brings nothing back
        assert [r[2] for r in await _own(conn)] == ["Legs"]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_old_templates_link_opens_routines(client):
    r = await client.get("/templates", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/routines/manage"


@pytest.mark.asyncio
async def test_finished_session_offers_save_as_routine_only_with_sets(client):
    H = {"Accept": "text/html"}
    w = (await client.post("/workouts", json={})).json()["id"]
    ex = (await client.post("/exercises", json={"name": "Copy Lift"})).json()["id"]
    await client.post(f"/workouts/{w}/sets", json={"exercise_id": ex, "reps": 5, "weight_kg": 50})
    await client.post(f"/workouts/{w}/finish")
    page = (await client.get(f"/workouts/{w}", headers=H)).text
    assert 'id="save-routine-wrap"' in page and "Save as template" not in page
