"""Warm-up sets (2026-12-26): kept in the session, left out of everything that
measures training. Those queries read the view work_sets instead of `sets`."""
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.utils import progression
from app.utils.pr_utils import fetch_prs
from app.utils.training_profile import build_profile

APP = Path(__file__).resolve().parent.parent / "app"
UID = 1


async def _bench(client) -> int:
    items = (await client.get("/api/exercises")).json()["exercises"]
    return next(e["id"] for e in items if e["name"] == "Bench Press")


async def _start(client) -> int:
    return (await client.post("/workouts", json={})).json()["id"]


async def _log(client, wid, ex, kg, reps=5, **extra) -> dict:
    resp = await client.post(f"/workouts/{wid}/sets",
                             json={"exercise_id": ex, "reps": reps, "weight_kg": kg, **extra})
    assert resp.status_code == 201
    return resp.json()


@pytest.mark.asyncio
async def test_a_warmup_is_no_record_and_no_bar_to_beat(client, db):
    ex, wid = await _bench(client), await _start(client)
    assert (await _log(client, wid, ex, 60, is_warmup=True))["is_pr"] is False
    assert (await _log(client, wid, ex, 50))["is_pr"] is True          # the warm-up was heavier
    assert (await _log(client, wid, ex, 200, is_warmup=True))["is_pr"] is False
    assert (await fetch_prs(db, UID))[0]["pr_kg"] == 50


@pytest.mark.asyncio
async def test_volume_and_set_counts_leave_warmups_out(client):
    ex, wid = await _bench(client), await _start(client)
    await _log(client, wid, ex, 40, 8, is_warmup=True)
    await _log(client, wid, ex, 100, 5)
    done = (await client.post(f"/workouts/{wid}/finish")).json()
    assert (done["set_count"], done["volume_kg"]) == (1, 500)
    page = (await client.get(f"/workouts/{wid}")).text
    assert 'id="finish-sets">1<' in page and 'data-kg="500.0"' in page
    assert page.count("· Warm-up") >= 1                                # but it is still listed


@pytest.mark.asyncio
async def test_last_time_and_best_1rm_skip_warmups(client):
    ex, wid = await _bench(client), await _start(client)
    await _log(client, wid, ex, 100, 5)
    await _log(client, wid, ex, 140, 5, is_warmup=True)
    data = (await client.get("/api/exercises")).json()
    assert data["last_sets"][str(ex)]["weight_kg"] == 100
    assert data["best_e1rm"][str(ex)] == pytest.approx(116.7, abs=0.1)


@pytest.mark.asyncio
async def test_the_mark_can_change_later_and_is_kept_when_not_sent(client, db):
    ex, wid = await _bench(client), await _start(client)
    sid = (await _log(client, wid, ex, 40, is_warmup=True))["id"]
    url = f"/workouts/{wid}/sets/{sid}"
    assert (await client.patch(url, json={"reps": 6, "weight_kg": 40})).json()["is_warmup"] is True
    assert (await client.patch(url, json={"reps": 6, "weight_kg": 40, "is_warmup": False})).json()["is_warmup"] is False
    assert (await fetch_prs(db, UID))[0]["pr_kg"] == 40


@pytest.mark.asyncio
async def test_a_resend_from_the_phone_takes_the_latest_mark(client, db):
    ex, wid = await _bench(client), await _start(client)
    await _log(client, wid, ex, 40, client_id="q0123456789abcdef")
    await _log(client, wid, ex, 40, client_id="q0123456789abcdef", is_warmup=True)
    async with db.execute("SELECT is_warmup FROM sets") as cur:
        assert [r["is_warmup"] for r in await cur.fetchall()] == [1]


@pytest.mark.asyncio
async def test_undo_brings_a_warmup_back_as_one(client, db):
    ex, wid = await _bench(client), await _start(client)
    sid = (await _log(client, wid, ex, 40, is_warmup=True))["id"]
    token = (await client.delete(f"/workouts/{wid}/sets/{sid}")).headers["X-Undo-Token"]
    assert (await client.post(f"/undo/{token}")).status_code == 200
    async with db.execute("SELECT is_warmup FROM sets") as cur:
        assert (await cur.fetchone())["is_warmup"] == 1


@pytest.mark.asyncio
async def test_a_session_with_only_warmups_stays_in_the_list(client, db):
    ex, wid = await _bench(client), await _start(client)
    await _log(client, wid, ex, 40, is_warmup=True)
    await db.execute("UPDATE workouts SET started_at = datetime('now','localtime','-3 hours')")
    listed = (await client.get("/workouts")).json()["workouts"]
    assert [(w["id"], w["set_count"]) for w in listed] == [(wid, 0)]   # not cleared away as empty
    await client.post(f"/workouts/{wid}/finish")
    assert [w["id"] for w in (await client.get("/workouts")).json()["workouts"]] == [wid]


async def _history(db, ex, warmup_note=None):
    """Two finished sessions at the top of 3 x 8-10 at 60 kg, each after a light
    warm-up that was rated Max and fell short of the reps."""
    for days in (7, 3):
        day = (date.today() - timedelta(days=days)).isoformat()
        async with db.execute("INSERT INTO workouts(user_id, started_at, ended_at) VALUES (?, ?, ?)",
                              (UID, f"{day} 10:00:00", f"{day} 11:00:00")) as cur:
            wid = cur.lastrowid
        await db.execute("INSERT INTO sets(user_id, workout_id, exercise_id, reps, weight_kg, rpe, notes, is_warmup) "
                         "VALUES (?, ?, ?, 5, 30, 10, ?, 1)", (UID, wid, ex, warmup_note))
        for _ in range(3):
            await db.execute("INSERT INTO sets(user_id, workout_id, exercise_id, reps, weight_kg) "
                             "VALUES (?, ?, ?, 10, 60)", (UID, wid, ex))


@pytest.mark.asyncio
@pytest.mark.parametrize("note,ready", [(None, True), ("felt light", True), ("shoulder pain", False)])
async def test_weight_suggestions_ignore_warmups_but_not_their_pain_notes(client, db, note, ready):
    ex = await _bench(client)
    await _history(db, ex, note)
    item = {"exercise_id": ex, "name": "Bench Press", "equipment": "Barbell",
            "target": {"sets": 3, "reps": "8-10", "load_kg": 60}}
    got = (await progression.check_items(db, UID, [item]))[0]
    assert (got is not None and got["to_kg"] == 62.5) is ready


@pytest.mark.asyncio
async def test_the_coach_counts_working_sets_only(client, db):
    ex = await _bench(client)
    await _history(db, ex, "shoulder pain")
    p = await build_profile(db, UID, fresh=True)
    assert p["sets_by_exercise"]["bench press"] == 6
    assert p["high_effort_lifts"] == []
    assert p["injury_flags"]


@pytest.mark.asyncio
async def test_export_says_which_sets_were_warmups(client):
    ex, wid = await _bench(client), await _start(client)
    await _log(client, wid, ex, 40, is_warmup=True)
    await _log(client, wid, ex, 100)
    lines = (await client.get("/export/workouts.csv")).text.splitlines()
    assert lines[0].endswith(",warmup") and lines[1].endswith(",yes") and lines[2].endswith(",")


def test_only_known_code_reads_the_raw_sets_table():
    """New statistics must read work_sets. If your query is about the session
    itself (every set in it, warm-ups too), raise the count for its file."""
    allowed = {"db.py": 2, "routes/export.py": 1, "routes/import_.py": 1, "routes/templates.py": 1,
               "routes/workouts.py": 9, "utils/phone_sync.py": 3, "utils/progression.py": 1, "utils/training_profile.py": 1,
               "utils/trash.py": 4}
    found = {}
    for f in APP.rglob("*.py"):
        n = len(re.findall(r"\b(?:FROM|JOIN)\s+sets\b", f.read_text()))
        if n:
            found[f.relative_to(APP).as_posix()] = n
    assert found == allowed
