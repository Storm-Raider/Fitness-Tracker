"""The routines Zenkai ships (app/data/routines.py)."""
import re
from datetime import date, timedelta

import pytest

from app.data.routines import GROUPS, ROUTINES

HTML = {"Accept": "text/html"}


@pytest.mark.asyncio
async def test_every_built_in_exercise_is_seeded_in_order_with_its_target(client):
    got = {r["name"]: r["exercises"] for r in (await client.get("/routines")).json()}
    assert set(got) == {r["name"] for r in ROUTINES} and len(got) == len(ROUTINES) == 19
    for r in ROUTINES:
        # An exercise missing from the library would be dropped silently.
        assert [(e["name"], e["target"]["sets"], e["target"]["reps"], e["target"]["rest_sec"]) for e in got[r["name"]]] \
            == [tuple(e) for e in r["exercises"]], r["name"]


def test_targets_are_sensible():
    for r in ROUTINES:
        names = [e[0] for e in r["exercises"]]
        assert len(names) == len(set(names)), r["name"]
        for name, sets, reps, rest in r["exercises"]:
            assert 2 <= sets <= 5 and 60 <= rest <= 180, (r["name"], name)
            lo, hi = re.fullmatch(r"(\d+)-(\d+)s?", reps).groups()
            assert int(lo) < int(hi), (r["name"], name)
            assert reps.endswith("s") == (name in ("Plank", "Side Plank")), (r["name"], name)


@pytest.mark.asyncio
async def test_routines_page_groups_the_built_ins_and_shows_sets_and_time(client):
    page = (await client.get("/routines/manage", headers=HTML)).text
    at = [page.index(f">{g['name']}</h3>") for g in GROUPS]
    assert at == sorted(at)
    assert all(g["about"] in page for g in GROUPS)
    legs = page[page.index(">Legs</span>"):page.index(">Upper A</span>")]
    assert "4 × 5-8" in legs and "About 50 min" in legs


@pytest.mark.asyncio
async def test_a_built_in_routine_says_when_you_are_ready_for_more(client, db):
    bench = (await (await db.execute("SELECT id FROM exercises WHERE name='Bench Press'")).fetchone())["id"]
    for ago in (7, 3):
        day = (date.today() - timedelta(days=ago)).isoformat()
        w = (await db.execute("INSERT INTO workouts(user_id, started_at, ended_at) VALUES (1,?,?)",
                              (f"{day} 10:00:00", f"{day} 11:00:00"))).lastrowid
        for _ in range(4):
            await db.execute("INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, user_id) VALUES (?,?,8,60,1)", (w, bench))
    push = next(r for r in (await client.get("/routines")).json() if r["name"] == "Push")
    assert push["exercises"][0]["target"]["ready"]["to_kg"] == 62.5
