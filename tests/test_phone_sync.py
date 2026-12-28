"""The phone app keeping its training on this server: app/routes/phone.py, app/utils/phone_sync.py."""
import time

import pytest

from app.routes import auth
from tests.conftest import TEST_PASSWORD, TEST_USERNAME

T0 = 1_790_000_000_000          # a session's start, in the app's milliseconds
NOW = lambda: int(time.time() * 1000)


@pytest.fixture(autouse=True)
def _fresh_limits():
    auth._attempts.clear()
    yield
    auth._attempts.clear()


def a_set(id, exercise="Bench Press", kg=80.0, reps=5, secs=0, warmup=False, at=T0 + 60_000):
    return {"id": id, "exercise": exercise, "kg": kg, "reps": reps, "secs": secs, "warmup": warmup, "at": at}


def session(id="s-1", sets=None, name="Push day", **over):
    sets = sets if sets is not None else [a_set("set-0001"), a_set("set-0002", kg=85.0, reps=3)]
    data = {"id": id, "name": name, "day": "2026-09-21", "startedAt": T0 + 123, "endedAt": T0 + 3_600_456,
            "plan": ["Bench Press"], "sets": sets, **over}
    return {"kind": "session", "id": id, "updatedAt": NOW(), "deleted": False, "data": data}


class Phone:
    def __init__(self, http, key):
        self.http, self.key, self.since, self.records = http, key, 0, {}

    async def sync(self, *records, since=None):
        r = await self.http.post("/api/phone/sync", headers={"Authorization": f"Bearer {self.key}"},
                                 json={"since": self.since if since is None else since, "records": list(records)})
        assert r.status_code == 200, r.text
        out = r.json()
        self.since = out["seq"]
        for rec in out["records"]:
            self.records[rec["id"]] = rec
        return out


async def connect(http, username=TEST_USERNAME, password=TEST_PASSWORD, agreed=True):
    return await http.post("/api/phone/connect", json={"username": username, "password": password, "agreed": agreed})


@pytest.fixture
async def phone(anon_client):
    return Phone(anon_client, (await connect(anon_client)).json()["key"])


async def rows(db, sql, *args):
    async with db.execute(sql, args) as cur:
        return [dict(r) for r in await cur.fetchall()]


# ── Signing in ───────────────────────────────────────────────────────

async def test_nothing_is_kept_without_agreeing(anon_client, db):
    assert (await connect(anon_client, agreed=False)).status_code == 400
    assert await rows(db, "SELECT * FROM phone_links") == []


async def test_wrong_password_and_too_many_tries(anon_client):
    assert (await connect(anon_client, password="nope")).status_code == 403
    for _ in range(9):
        await connect(anon_client, password="nope")
    assert (await connect(anon_client)).status_code == 429


async def test_the_key_is_not_stored_and_ends_with_signing_out(phone, db):
    link = (await rows(db, "SELECT * FROM phone_links"))[0]
    assert phone.key not in str(link) and link["agreed_at"]
    r = await phone.http.post("/api/phone/disconnect", headers={"Authorization": f"Bearer {phone.key}"})
    assert r.status_code == 204
    r = await phone.http.post("/api/phone/sync", headers={"Authorization": f"Bearer {phone.key}"}, json={})
    assert r.status_code == 401


async def test_a_website_cookie_is_no_key_and_a_key_opens_no_page(client, phone):
    assert (await client.post("/api/phone/sync", json={})).status_code == 401
    r = await phone.http.get("/workouts", headers={"Authorization": f"Bearer {phone.key}"})
    assert r.status_code in (302, 303, 307, 401)


async def test_a_password_reset_signs_phones_out(phone, db):
    await db.execute("INSERT INTO password_reset_tokens(token, user_id, expires_at) VALUES ('tok', 1, '2099-01-01')")
    await phone.http.post("/reset-password/tok", data={"password": "a-new-password", "password_confirm": "a-new-password"})
    assert await rows(db, "SELECT * FROM phone_links") == []


# ── From the phone to the website ────────────────────────────────────

async def test_a_session_from_the_phone_is_a_workout_on_the_website(phone, client, db):
    out = await phone.sync(session())
    assert out["refused"] == []
    w = (await rows(db, "SELECT * FROM workouts"))[0]
    assert w["user_id"] == 1 and w["ended_at"] and w["notes"] == "Push day"
    sets = await rows(db, "SELECT s.*, e.name FROM sets s JOIN exercises e ON e.id = s.exercise_id ORDER BY s.id")
    assert [(s["name"], s["weight_kg"], s["reps"], s["client_id"]) for s in sets] == [
        ("Bench Press", 80, 5, "set-0001"), ("Bench Press", 85, 3, "set-0002")]
    assert "Push day" in (await client.get("/workouts")).text


async def test_sending_it_again_changes_nothing(phone, db):
    s = session()
    await phone.sync(s)
    out = await phone.sync(s)
    assert out["records"] == [] and len(await rows(db, "SELECT * FROM workouts")) == 1
    assert len(await rows(db, "SELECT * FROM sets")) == 2


async def test_a_correction_on_the_phone_keeps_what_the_website_added(phone, db):
    await phone.sync(session())
    await db.execute("UPDATE sets SET rpe = 9, notes = 'grindy' WHERE client_id = 'set-0002'")
    await phone.sync(session(sets=[a_set("set-0002", kg=87.5, reps=3), a_set("set-0003", kg=60, warmup=True)]))
    got = await rows(db, "SELECT client_id, weight_kg, rpe, notes, is_warmup FROM sets ORDER BY id")
    assert got == [{"client_id": "set-0002", "weight_kg": 87.5, "rpe": 9, "notes": "grindy", "is_warmup": 0},
                   {"client_id": "set-0003", "weight_kg": 60, "rpe": None, "notes": None, "is_warmup": 1}]


async def test_bodyweight_and_holds_are_stored_the_websites_way(phone, db):
    await db.execute("INSERT INTO body_metrics(weight_kg, user_id) VALUES (70, 1)")
    s = session(sets=[a_set("set-pull", "Pull-up", kg=10, reps=6), a_set("set-hold", "Plank", kg=0, reps=0, secs=90)])
    await phone.sync(s)
    got = await rows(db, "SELECT weight_kg, added_weight_kg, reps, duration_seconds FROM sets ORDER BY id")
    assert got == [{"weight_kg": 80, "added_weight_kg": 10, "reps": 6, "duration_seconds": None},
                   {"weight_kg": 70, "added_weight_kg": 0, "reps": 0, "duration_seconds": 90}]
    # A new bodyweight doesn't rewrite an old set, or look like a change to the phone.
    await db.execute("INSERT INTO body_metrics(weight_kg, user_id, entry_date) VALUES (75, 1, '2099-01-01')")
    assert (await phone.sync())["records"] == []
    s["data"]["sets"][0]["kg"] = 12.5
    await phone.sync({**s, "updatedAt": NOW() + 5})
    assert (await rows(db, "SELECT weight_kg FROM sets ORDER BY id"))[0]["weight_kg"] == 82.5


async def test_an_exercise_made_on_the_phone(phone, db):
    ex = {"kind": "exercise", "id": "Zercher Carry 🏋", "updatedAt": NOW(), "deleted": False, "data": {
        "name": "Zercher Carry 🏋", "category": "", "equipment": "Barbell", "muscles": ["Back"], "also": [], "cue": "",
        "timed": True, "common": True, "level": "", "steps": [], "photos": []}}
    # The session is sent first here; the exercise's details still count.
    s = session(sets=[a_set("set-0001", "Zercher Carry 🏋", kg=60, reps=0, secs=40)])
    assert (await phone.sync(s, ex))["refused"] == []
    got = await rows(db, "SELECT name, equipment, log_type FROM exercises WHERE name LIKE 'Zercher Carry%'")
    assert got == [{"name": "Zercher Carry", "equipment": "Barbell", "log_type": "time"}]
    # Changed on the website, it comes back under the name it has on the phone.
    await db.execute("UPDATE sets SET duration_seconds = 45")
    out = await phone.sync()
    assert [r["data"]["sets"][0]["exercise"] for r in out["records"]] == ["Zercher Carry 🏋"]


async def test_a_record_that_makes_no_sense_doesnt_block_the_rest(phone, db):
    bad = session("bad", sets=[a_set("set-000x", kg=-5)])
    out = await phone.sync(bad, session("empty", sets=[]), session("good"))
    assert sorted(out["refused"]) == ["bad", "empty"]
    assert [r["id"] for r in out["records"]] == ["good"] and len(await rows(db, "SELECT * FROM workouts")) == 1


async def test_deleted_on_the_phone_can_be_undone_on_the_website(phone, client, db):
    await phone.sync(session())
    await phone.sync({**session(), "updatedAt": NOW() + 5, "deleted": True, "data": None})
    assert await rows(db, "SELECT * FROM workouts") == [] and await rows(db, "SELECT * FROM sets") == []
    token = (await rows(db, "SELECT token FROM deleted_items"))[0]["token"]
    assert (await client.post(f"/undo/{token}")).status_code == 200
    out = await phone.sync()
    assert [(r["id"], r["deleted"], r["data"]["name"]) for r in out["records"]] == [("s-1", False, "Push day")]


# ── From the website to the phone ────────────────────────────────────

async def _on_the_website(client, ex_name="Bench Press", db=None):
    ex = (await rows(db, "SELECT id FROM exercises WHERE name = ?", ex_name))[0]["id"]
    wid = (await client.post("/workouts", json={})).json()["id"]
    sid = (await client.post(f"/workouts/{wid}/sets", json={"exercise_id": ex, "reps": 5, "weight_kg": 100})).json()["id"]
    return wid, sid


async def test_history_from_before_arrives(phone, client, db):
    wid, sid = await _on_the_website(client, db=db)
    assert (await phone.sync())["records"] == []            # still going
    await client.post(f"/workouts/{wid}/finish")
    rec = (await phone.sync())["records"][0]
    assert rec["id"] == f"web-{wid}" and rec["data"]["endedAt"] >= rec["data"]["startedAt"]
    assert [(s["id"], s["exercise"], s["kg"], s["reps"]) for s in rec["data"]["sets"]] == [
        (f"web-{sid}", "Bench Press", 100, 5)]
    assert (await phone.sync())["records"] == []


async def test_a_website_workout_corrected_on_the_phone_stays_one_workout(phone, client, db):
    wid, sid = await _on_the_website(client, db=db)
    await client.post(f"/workouts/{wid}/finish")
    rec = (await phone.sync())["records"][0]
    rec["data"]["sets"][0]["kg"] = 105
    rec["updatedAt"] += 1
    assert (await phone.sync(rec))["refused"] == []
    assert await rows(db, "SELECT id, weight_kg FROM sets") == [{"id": sid, "weight_kg": 105}]
    assert [w["id"] for w in await rows(db, "SELECT id FROM workouts")] == [wid]


async def test_a_change_on_the_website_reaches_the_phone(phone, client, db):
    sent = session()
    await phone.sync(sent)
    wid = (await rows(db, "SELECT id FROM workouts"))[0]["id"]
    sid = (await rows(db, "SELECT id FROM sets ORDER BY id"))[0]["id"]
    await client.patch(f"/workouts/{wid}/sets/{sid}", json={"reps": 6, "weight_kg": 82.5})
    rec = (await phone.sync())["records"][0]
    want = {**sent["data"], "sets": [{**sent["data"]["sets"][0], "reps": 6, "kg": 82.5}, sent["data"]["sets"][1]]}
    assert rec["data"] == want and rec["updatedAt"] > sent["updatedAt"]      # name, times and ids as they were


async def test_deleted_on_the_website(phone, client, db):
    await phone.sync(session())
    wid = (await rows(db, "SELECT id FROM workouts"))[0]["id"]
    await client.delete(f"/workouts/{wid}")
    assert [(r["id"], r["deleted"], r["data"]) for r in (await phone.sync())["records"]] == [("s-1", True, None)]


async def test_an_exercise_made_on_the_website_arrives_with_it(phone, client, db):
    await client.post("/exercises", json={"name": "Sandbag Clean", "muscle_primary": "Back"})
    wid, _ = await _on_the_website(client, "Sandbag Clean", db)
    await client.post(f"/workouts/{wid}/finish")
    recs = {r["kind"]: r for r in (await phone.sync())["records"]}
    assert recs["exercise"]["id"] == "Sandbag Clean" and recs["exercise"]["data"]["muscles"] == ["Back"]


# ── Both ─────────────────────────────────────────────────────────────

async def test_the_newest_change_wins(phone, client, db):
    old = session()
    await phone.sync(old)
    wid = (await rows(db, "SELECT id FROM workouts"))[0]["id"]
    sid = (await rows(db, "SELECT id FROM sets ORDER BY id"))[0]["id"]
    await client.patch(f"/workouts/{wid}/sets/{sid}", json={"reps": 9, "weight_kg": 80})
    stale = session(sets=[a_set("set-0001", reps=1)])
    stale["updatedAt"] = old["updatedAt"] + 1               # changed on the phone before the website
    out = await phone.sync(stale)
    assert out["records"][0]["data"]["sets"][0]["reps"] == 9
    assert len(await rows(db, "SELECT * FROM sets")) == 2


async def test_two_phones(phone, anon_client):
    other = Phone(anon_client, (await connect(anon_client)).json()["key"])
    await phone.sync(session("a"))
    await other.sync(session("b", sets=[a_set("set-000b")]))
    await phone.sync()
    assert set(phone.records) == set(other.records) == {"a", "b"}


async def test_people_dont_see_each_other(phone, user_b, db):
    await db.execute("INSERT INTO workouts(started_at, ended_at, user_id) VALUES ('2026-01-01 10:00:00', '2026-01-01 11:00:00', 2)")
    theirs = (await rows(db, "SELECT id FROM workouts"))[0]["id"]
    await db.execute("INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, user_id) VALUES (?, 1, 5, 100, 2)", (theirs,))
    assert (await phone.sync())["records"] == []
    # Naming someone else's workout makes one of your own; it never touches theirs.
    await phone.sync(session(f"web-{theirs}"))
    await phone.sync({**session(f"web-{theirs}"), "updatedAt": NOW() + 5, "deleted": True, "data": None})
    assert [w["id"] for w in await rows(db, "SELECT id FROM workouts WHERE user_id = 2")] == [theirs]
    assert len(await rows(db, "SELECT id FROM sets WHERE user_id = 2")) == 1


async def test_a_long_history_comes_in_pages(phone, db, monkeypatch):
    from app.utils import phone_sync
    monkeypatch.setattr(phone_sync, "PAGE", 2)
    for i in range(5):
        cur = await db.execute("INSERT INTO workouts(started_at, ended_at, user_id) VALUES ('2026-01-01 10:00:00', '2026-01-01 11:00:00', 1)")
        await db.execute("INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, user_id) VALUES (?, 1, 5, 100, 1)", (cur.lastrowid,))
    more = [(await phone.sync())["more"] for _ in range(3)]
    assert more == [True, True, False] and len(phone.records) == 5


async def test_a_server_put_back_from_a_backup_asks_for_everything(phone):
    await phone.sync(session())
    out = await phone.sync(since=phone.since + 50)
    assert out["startOver"] and [r["id"] for r in out["records"]] == ["s-1"]
