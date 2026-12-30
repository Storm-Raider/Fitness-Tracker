"""Strength goals: a weight and a date per lift, and the set to aim for today."""
import json
from datetime import date, timedelta

import pytest

from app.utils import progression
from app.utils.goals import MAX_GAIN, _e, goals, pick_step
from tests.test_progression import _ex, _session, _sets


async def _goal(db, ex, kg=100.0, days=None):
    by = (date.today() + timedelta(days=days)).isoformat() if days is not None else None
    await db.execute("INSERT INTO exercise_goals(user_id, exercise_id, target_kg, target_date) VALUES (1,?,?,?)",
                     (ex["id"], kg, by))
    await db.commit()


async def _get(db, ex, **kw):
    return (await goals(db, 1, **kw))[ex["id"]]


# ── The step ───────────────────────────────────────────────────────────

def test_the_step_is_small_and_grows_with_the_date():
    assert pick_step(80, 5, 0, 2.5, None, 100) == (82.5, 4)        # no hurry: the smallest step
    w, r = pick_step(80, 5, 0.5, 2.5, None, 100)                   # an impossible date
    assert (w, r) == (82.5, 5) and _e(w, r) <= _e(80, 5) * MAX_GAIN


@pytest.mark.parametrize("weight", [10, 22.5, 60, 100, 180])
@pytest.mark.parametrize("reps", range(1, 16))
@pytest.mark.parametrize("gain", [0, 0.01, 0.3])
def test_every_step_is_up_and_at_most_a_plate_or_a_rep(weight, reps, gain):
    w, r = pick_step(weight, reps, gain, 2.5, None, 500)
    assert _e(w, r) > _e(weight, reps) and weight <= w <= weight + 2.5 and r <= reps + 1


def test_the_step_follows_the_plans_rep_range():
    w, r = pick_step(80, 10, 0, 2.5, (3, 5), 120)
    assert 3 <= r <= 5 and _e(80, 10) < _e(w, r) <= _e(80, 10) * MAX_GAIN


def test_the_step_never_passes_the_goal():
    assert pick_step(100, 1, 0, 2.5, None, 101)[0] <= 101


# ── Today's aim ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_aim_steps_up_from_the_last_top_set(db):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, days=90)
    assert (await _get(db, bench))["aim"]["kind"] == "start"
    wid = await _session(db, 3, _sets(bench["id"], 80, 5))
    aim = (await _get(db, bench))["aim"]
    assert aim["kind"] == "step" and aim["kg"] == [82.5, 4]
    assert aim["lbs"][0] in (176.4, 181.4)                         # 80 kg, or 5 lbs more
    # the session on screen doesn't move its own aim
    assert (await _get(db, bench, exclude_workout=wid))["aim"]["kind"] == "start"


@pytest.mark.asyncio
@pytest.mark.parametrize("extra, days_ago, kind, kg", [
    ({"rpe": 10}, 3, "repeat", [80, 5]),
    ({"notes": "sharp shoulder pain"}, 3, "pain", None),
    ({}, 30, "ease", [70, 5]),
])
async def test_aim_holds_back(db, extra, days_ago, kind, kg):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, days=90)
    await _session(db, days_ago, _sets(bench["id"], 80, 5, **extra))
    aim = (await _get(db, bench))["aim"]
    assert aim["kind"] == kind and aim.get("kg") == kg and aim["why"]


@pytest.mark.asyncio
async def test_not_yet_and_the_plans_range_are_respected(db):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, kg=120, days=90)
    await _session(db, 3, _sets(bench["id"], 80, 10))
    cur = await db.execute("INSERT INTO routines(name, user_id) VALUES ('Plan', 1)")
    await db.execute("INSERT INTO routine_exercises(routine_id, exercise_id, order_idx, target_json) VALUES (?,?,0,?)",
                     (cur.lastrowid, bench["id"], json.dumps({"sets": 3, "reps": "3-5", "load_kg": 80})))
    assert 3 <= (await _get(db, bench))["aim"]["kg"][1] <= 5
    await progression.snooze(db, 1, bench["id"])
    assert (await _get(db, bench))["aim"]["kg"] == [80, 10]


@pytest.mark.asyncio
async def test_ready_to_try_then_reached(db):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, days=90)
    await _session(db, 5, _sets(bench["id"], 92.5, 4))             # est. 1RM 104.8
    assert (await _get(db, bench))["aim"]["kg"] == [100, 1]
    await _session(db, 2, _sets(bench["id"], 100, 1, n=1))
    g = await _get(db, bench)
    assert g["reached"] and g["aim"] is None


@pytest.mark.asyncio
async def test_a_warm_up_neither_reaches_the_goal_nor_sets_the_aim(db):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, days=90)
    await _session(db, 3, _sets(bench["id"], 100, 5))
    await db.execute("UPDATE sets SET is_warmup = 1")
    g = await _get(db, bench)
    assert not g["reached"] and g["aim"]["kind"] == "start"


# ── Pace ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("days, on_time", [(300, True), (14, False)])
async def test_pace_against_the_date(db, days, on_time):
    bench = await _ex(db, "Bench Press")
    await _goal(db, bench, kg=110, days=days)
    for i, kg in enumerate([75, 77.5, 80, 82.5, 85]):
        await _session(db, 37 - 7 * i, _sets(bench["id"], kg, 5))
    p = (await _get(db, bench))["pace"]
    assert p["on_time"] is on_time and p["gain_week"] == 2.9 and p["need_week"] > 0


@pytest.mark.asyncio
async def test_a_past_date_and_bodyweight(db):
    bench, pull = await _ex(db, "Bench Press"), await _ex(db, "Pull-up")
    await _goal(db, bench, days=-1)
    await _goal(db, pull)
    await _session(db, 3, _sets(bench["id"], 80, 5))
    got = await goals(db, 1)
    assert set(got) == {bench["id"]}
    assert got[bench["id"]]["overdue"] and got[bench["id"]]["aim"]["kind"] == "step"


# ── Pages and API ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_set_edit_and_remove(client):
    lib = (await client.get("/api/exercises")).json()
    assert lib["goals"] == {}
    bench = next(e["id"] for e in lib["exercises"] if e["name"] == "Bench Press")
    url, by = f"/exercises/{bench}/goal", (date.today() + timedelta(days=60)).isoformat()
    assert (await client.put(url, json={"target_kg": 100, "target_date": "2020-01-01"})).status_code == 422
    assert (await client.put(url, json={"target_kg": 100, "target_date": by})).status_code == 200
    assert (await client.get("/api/exercises")).json()["goals"][str(bench)]["date"] == by
    html = {"Accept": "text/html"}
    assert 'id="goal-card"' in (await client.get(f"/exercises/{bench}", headers=html)).text
    assert (await client.put(url, json={"target_kg": 102.06})).json() == {"target_kg": 102.06, "target_date": None}
    assert (await client.delete(url)).status_code == 204
    assert "Set a goal" in (await client.get(f"/exercises/{bench}", headers=html)).text
