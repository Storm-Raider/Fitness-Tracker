"""A session keeps the routine it was started from, and routines keep what they hold."""
import json
import re

import pytest

from app.db import init_db
from app.utils import home_story

HTML = {"Accept": "text/html"}


async def _ex(db, name):
    return (await (await db.execute("SELECT id FROM exercises WHERE name=?", (name,))).fetchone())["id"]


async def _routine(db, name, exercises, user_id=1):
    """exercises: [(id, target or None)]"""
    rid = (await db.execute("INSERT INTO routines(name, user_id) VALUES (?,?)", (name, user_id))).lastrowid
    for i, (ex, target) in enumerate(exercises):
        await db.execute("INSERT INTO routine_exercises(routine_id, exercise_id, order_idx, target_json) VALUES (?,?,?,?)",
                         (rid, ex, i, json.dumps(target) if target else None))
    return rid


async def _plan(db, rids, title="My plan", with_ids=True, exercises=(None, None)):
    days = [{"focus": f"Focus {i}", "exercises": [{"exercise_id": e, "name": "x", "sets": 3, "reps": "5"}] if e else []}
            for i, e in zip(range(1, len(rids) + 1), exercises)]
    plan = {"days": days, **({"routine_ids": rids} if with_ids else {})}
    return (await db.execute("INSERT INTO coach_plans(user_id, title, goal, days_per_week, plan_json, status) "
                             "VALUES (1,?,'strength',2,?,'saved')", (title, json.dumps(plan)))).lastrowid


def _planned(page):
    return [e["name"] for e in json.loads(re.search(r"let _planned = (\[.*?\]);", page).group(1))]


@pytest.mark.asyncio
async def test_resumed_session_still_follows_its_routine(client, db):
    bench, row = await _ex(db, "Bench Press"), await _ex(db, "Barbell Row")
    rid = await _routine(db, "Mine", [(bench, None), (row, None)])
    w = (await client.post("/workouts", json={"routine_id": rid})).json()["id"]
    page = (await client.get(f"/workouts/{w}", headers=HTML)).text
    assert _planned(page) == ["Bench Press", "Barbell Row"]
    assert f"const ROUTINE_ID = {rid};" in page


@pytest.mark.asyncio
async def test_resumed_repeat_still_knows_what_it_repeats(client, db):
    w1 = (await client.post("/workouts", json={})).json()["id"]
    w2 = (await client.post("/workouts", json={"repeat_of": w1})).json()["id"]
    assert f"const REPEAT_ID = {w1};" in (await client.get(f"/workouts/{w2}", headers=HTML)).text


@pytest.mark.asyncio
async def test_routine_picked_mid_session_is_kept_and_notes_survive(client, db):
    rid = await _routine(db, "Mine", [(await _ex(db, "Bench Press"), None)])
    w = (await client.post("/workouts", json={"notes": "leg day"})).json()["id"]
    assert (await client.patch(f"/workouts/{w}", json={"routine_id": rid})).status_code == 204
    saved = await (await db.execute("SELECT routine_id, notes FROM workouts WHERE id=?", (w,))).fetchone()
    assert (saved["routine_id"], saved["notes"]) == (rid, "leg day")
    await client.patch(f"/workouts/{w}", json={"notes": "push"})
    saved = await (await db.execute("SELECT routine_id, notes FROM workouts WHERE id=?", (w,))).fetchone()
    assert (saved["routine_id"], saved["notes"]) == (rid, "push")


@pytest.mark.asyncio
async def test_a_session_cannot_start_from_a_missing_or_foreign_routine(client, db):
    await db.execute("INSERT INTO users(id, username, password_hash) VALUES (77,'other','x')")
    theirs = await _routine(db, "Theirs", [(await _ex(db, "Bench Press"), None)], user_id=77)
    their_workout = (await db.execute("INSERT INTO workouts(user_id) VALUES (77)")).lastrowid
    for body in ({"routine_id": theirs}, {"routine_id": 999999}, {"repeat_of": their_workout}):
        assert (await client.post("/workouts", json=body)).status_code == 404, body
    w = (await client.post("/workouts", json={})).json()["id"]
    assert (await client.patch(f"/workouts/{w}", json={"routine_id": theirs})).status_code == 404
    n = await (await db.execute("SELECT COUNT(*) AS n FROM workouts WHERE user_id=1")).fetchone()
    assert n["n"] == 1


@pytest.mark.asyncio
async def test_starting_asks_when_a_session_is_open(client):
    first = (await client.post("/workouts", json={"ask_if_open": True})).json()["id"]
    again = await client.post("/workouts", json={"ask_if_open": True})
    assert again.status_code == 409
    assert (await client.post("/workouts", json={})).status_code == 201    # the answer was "Start new"
    assert first


@pytest.mark.asyncio
async def test_built_in_routines_keep_their_ids_across_restarts(db):
    async def globals_():
        rows = await (await db.execute(
            """SELECT r.id, r.name, GROUP_CONCAT(re.exercise_id) AS ex FROM routines r
               JOIN routine_exercises re ON re.routine_id = r.id WHERE r.user_id IS NULL GROUP BY r.id""")).fetchall()
        return {r["name"]: (r["id"], r["ex"]) for r in rows}
    before = await globals_()
    await db.execute("INSERT INTO routines(name, user_id) VALUES ('No longer shipped', NULL)")
    await init_db(db)
    assert before and await globals_() == before
    assert not await (await db.execute("SELECT 1 FROM routines WHERE name='No longer shipped'")).fetchone()


@pytest.mark.asyncio
async def test_saving_a_session_as_a_routine_carries_the_targets(client, db):
    bench, row, squat = [await _ex(db, n) for n in ("Bench Press", "Barbell Row", "Back Squat")]
    target = {"sets": 4, "reps": "6-8", "rest_sec": 120}
    src = await _routine(db, "Source", [(bench, target), (row, None)])
    rid = (await client.post("/routines", json={"name": "Copy", "exercise_ids": [bench, row, squat],
                                                "targets_from": src})).json()["id"]
    copy = next(r for r in (await client.get("/routines")).json() if r["id"] == rid)
    assert [e["id"] for e in copy["exercises"]] == [bench, row, squat]
    assert copy["exercises"][0]["target"]["sets"] == 4 and copy["exercises"][0]["target"]["rest_sec"] == 120
    assert copy["exercises"][1]["target"] is None and copy["exercises"][2]["target"] is None


@pytest.mark.asyncio
async def test_targets_are_not_copied_from_someone_elses_routine(client, db):
    bench = await _ex(db, "Bench Press")
    await db.execute("INSERT INTO users(id, username, password_hash) VALUES (77,'other','x')")
    src = await _routine(db, "Theirs", [(bench, {"sets": 9, "reps": "9"})], user_id=77)
    rid = (await client.post("/routines", json={"name": "Copy", "exercise_ids": [bench], "targets_from": src})).json()["id"]
    got = await (await db.execute("SELECT target_json FROM routine_exercises WHERE routine_id=?", (rid,))).fetchone()
    assert got["target_json"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("with_ids", [True, False])      # older plans don't store their routines' ids
async def test_a_plan_days_routine_cannot_be_deleted_on_its_own(client, db, with_ids):
    a = await _routine(db, "My plan · Day 1: Push", [])
    b = await _routine(db, "My plan · Day 2: Pull", [])
    loose = await _routine(db, "Loose", [])
    await _plan(db, [a, b], with_ids=with_ids)
    resp = await client.delete(f"/routines/{b}")
    assert resp.status_code == 409 and "My plan" in resp.json()["detail"]
    assert await (await db.execute("SELECT 1 FROM routines WHERE id=?", (b,))).fetchone()
    assert (await client.delete(f"/routines/{loose}")).status_code == 204


@pytest.mark.asyncio
async def test_home_never_offers_a_plan_day_whose_routine_is_gone(db):
    bench, row = await _ex(db, "Bench Press"), await _ex(db, "Barbell Row")
    b = await _routine(db, "My plan · Day 2: Pull", [(row, None)])
    await _plan(db, [999999, b], exercises=(bench, row))
    up = await home_story.next_up(db, 1)
    assert up["routine_id"] == b and up["name"] == "Focus 2"
    await db.execute("DELETE FROM routines WHERE id=?", (b,))
    assert await home_story.next_up(db, 1) is None


@pytest.mark.asyncio
async def test_plan_page_leaves_out_a_day_whose_routine_is_gone(client, db):
    b = await _routine(db, "My plan · Day 2: Pull", [])
    await _plan(db, [999999, b])
    page = (await client.get("/plan", headers=HTML)).text
    assert f"startPlanDay({b}," in page and "startPlanDay(999999" not in page and "startPlanDay(None" not in page


@pytest.mark.asyncio
async def test_a_routine_cannot_be_renamed_to_nothing(client, db):
    rid = await _routine(db, "Mine", [])
    assert (await client.patch(f"/routines/{rid}", json={"name": "   "})).status_code == 422
    assert (await (await db.execute("SELECT name FROM routines WHERE id=?", (rid,))).fetchone())["name"] == "Mine"
