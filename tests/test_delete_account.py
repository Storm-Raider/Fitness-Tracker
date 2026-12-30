"""Deleting an account removes every row that belongs to it and nobody else's."""
import asyncio

import pytest

from app.routes import auth, coach, rest_alert
from app.utils import account, oura_sync
from tests.conftest import TEST_PASSWORD, TEST_USERNAME

FORM = {"username": TEST_USERNAME, "password": TEST_PASSWORD}


@pytest.fixture(autouse=True)
def _fresh_limits():
    auth._attempts.clear()
    yield
    auth._attempts.clear()


async def _user_tables(db):
    """(table, owner column) for every table with one, found independently of the code."""
    async with db.execute(
        "SELECT m.name AS t, c.name AS c FROM sqlite_master m, pragma_table_info(m.name) c "
        "WHERE m.type = 'table' AND c.name IN ('user_id', 'created_by')"
    ) as cur:
        return [(r["t"], r["c"]) for r in await cur.fetchall()]


async def _fill(db, uid: int) -> None:
    """At least one row in every table that belongs to a user."""
    async def add(sql, *args):
        cur = await db.execute(sql, args)
        return cur.lastrowid

    w = await add("INSERT INTO workouts(user_id) VALUES (?)", uid)
    await add("INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, user_id) VALUES (?, 1, 5, 100, ?)", w, uid)
    await add("INSERT INTO workout_enrichments(workout_id) VALUES (?)", w)
    await add("INSERT INTO cardio_logs(user_id, duration_minutes, workout_id) VALUES (?, 20, ?)", uid, w)
    r = await add("INSERT INTO routines(name, user_id) VALUES ('Mine', ?)", uid)
    await add("INSERT INTO routine_exercises(routine_id, exercise_id) VALUES (?, 1)", r)
    t = await add("INSERT INTO workout_templates(user_id, name) VALUES (?, 'T')", uid)
    await add("INSERT INTO workout_template_exercises(template_id, exercise_id) VALUES (?, 1)", t)
    p = await add("INSERT INTO coach_plans(user_id, title, goal, days_per_week, plan_json) "
                  "VALUES (?, 'P', 'general', 2, '{}')", uid)
    await add("INSERT INTO coach_messages(plan_id, user_id, role, content) VALUES (?, ?, 'user', 'hi')", p, uid)
    await add("INSERT INTO coach_notes(user_id, text, source_plan_id) VALUES (?, 'left knee', ?)", uid, p)
    await add("INSERT INTO password_reset_tokens(token, user_id, expires_at) VALUES (?, ?, '2099-01-01')", f"r{uid}", uid)
    await add("INSERT INTO invite_tokens(token, created_by, expires_at) VALUES (?, ?, '2099-01-01')", f"i{uid}", uid)
    await add("INSERT INTO oura_connections(user_id, access_token, expires_at) VALUES (?, 'tok', '2099-01-01')", uid)
    await _fill_the_rest(db, uid)


async def _fill_the_rest(db, uid: int) -> None:
    """Any user table not filled by hand above, with a made-up value per required column,
    so a table added later is covered too."""
    for table, owner in await _user_tables(db):
        async with db.execute(f"SELECT 1 FROM {table} WHERE {owner} = ?", (uid,)) as cur:
            if await cur.fetchone():
                continue
        async with db.execute(f"PRAGMA table_info({table})") as cur:
            cols = await cur.fetchall()
        async with db.execute(f"PRAGMA foreign_key_list({table})") as cur:
            refs = {r["from"]: r["table"] for r in await cur.fetchall()}
        values = {owner: uid}
        for c in cols:
            if c["name"] in values or not (c["notnull"] or c["pk"]) or c["dflt_value"] is not None:
                continue
            if c["pk"] and c["type"] == "INTEGER" and c["name"] == "id":
                continue
            if c["name"] in refs:
                async with db.execute(f"SELECT MAX(rowid) AS id FROM {refs[c['name']]}") as cur:
                    values[c["name"]] = (await cur.fetchone())["id"]
            else:
                values[c["name"]] = f"x{uid}" if c["type"] == "TEXT" else 1
        await db.execute(
            f"INSERT INTO {table}({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
            tuple(values.values()))


async def _counts(db, uid: int) -> dict:
    out = {}
    for table, owner in await _user_tables(db):
        async with db.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {owner} = ?", (uid,)) as cur:
            out[table] = (await cur.fetchone())["n"]
    return out


async def test_everything_of_theirs_goes_and_nothing_of_anyone_elses(client, user_b, db_conn):
    await _fill(db_conn, 1)
    await _fill(db_conn, 2)
    before = await _counts(db_conn, 2)
    assert all(before.values()) and all((await _counts(db_conn, 1)).values())
    async with db_conn.execute("SELECT COUNT(*) AS n FROM exercises") as cur:
        exercises = (await cur.fetchone())["n"]

    r = await client.post("/delete-account", data=FORM)
    assert r.status_code == 200 and "are deleted" in r.text

    assert not any((await _counts(db_conn, 1)).values())
    assert await _counts(db_conn, 2) == before
    async with db_conn.execute("SELECT id FROM users ORDER BY id") as cur:
        assert [r["id"] for r in await cur.fetchall()] == [2]
    # Child rows that have no owner of their own.
    for table in ("workout_enrichments", "routine_exercises", "workout_template_exercises"):
        parent = {"workout_enrichments": ("workout_id", "workouts"), "routine_exercises": ("routine_id", "routines"),
                  "workout_template_exercises": ("template_id", "workout_templates")}[table]
        async with db_conn.execute(
            f"SELECT COUNT(*) AS n FROM {table} WHERE {parent[0]} NOT IN (SELECT id FROM {parent[1]})") as cur:
            assert (await cur.fetchone())["n"] == 0, table
    async with db_conn.execute("PRAGMA foreign_key_check") as cur:
        assert await cur.fetchall() == []
    async with db_conn.execute("SELECT COUNT(*) AS n FROM exercises") as cur:
        assert (await cur.fetchone())["n"] == exercises
    assert (await client.get("/settings")).status_code == 302      # signed out


async def test_works_without_being_signed_in(anon_client, db_conn):
    assert (await anon_client.get("/delete-account")).status_code == 200
    assert (await anon_client.post("/delete-account", data=FORM)).status_code == 200
    async with db_conn.execute("SELECT COUNT(*) AS n FROM users") as cur:
        assert (await cur.fetchone())["n"] == 0


async def test_wrong_password_deletes_nothing(client, db_conn):
    r = await client.post("/delete-account", data={**FORM, "password": "wrong"})
    assert r.status_code == 401 and "Invalid username or password" in r.text
    async with db_conn.execute("SELECT COUNT(*) AS n FROM users") as cur:
        assert (await cur.fetchone())["n"] == 1


async def test_password_guesses_are_limited(anon_client, db_conn):
    for _ in range(auth._MAX_ATTEMPTS):
        await anon_client.post("/delete-account", data={**FORM, "password": "wrong"})
    assert (await anon_client.post("/delete-account", data=FORM)).status_code == 429
    async with db_conn.execute("SELECT COUNT(*) AS n FROM users") as cur:
        assert (await cur.fetchone())["n"] == 1


async def test_the_admin_account_stays(admin_client, db_conn):
    assert 'id="delete-account"' not in (await admin_client.get("/settings")).text
    r = await admin_client.post("/delete-account", data={"username": "adminuser", "password": "admin-password"})
    assert r.status_code == 403 and "runs the server" in r.text
    async with db_conn.execute("SELECT COUNT(*) AS n FROM users WHERE id = 3") as cur:
        assert (await cur.fetchone())["n"] == 1


async def test_settings_links_to_it(client):
    assert f'href="/delete-account?username={TEST_USERNAME}"' in (await client.get("/settings")).text


async def test_oura_being_down_does_not_stop_it(client, db_conn, monkeypatch):
    async def down(*a, **kw):
        raise RuntimeError("Oura is down")
    monkeypatch.setattr(oura_sync, "disconnect", down)
    await db_conn.execute("INSERT INTO oura_connections(user_id, access_token, expires_at) VALUES (1, 't', '2099-01-01')")
    assert (await client.post("/delete-account", data=FORM)).status_code == 200
    async with db_conn.execute("SELECT COUNT(*) AS n FROM oura_connections") as cur:
        assert (await cur.fetchone())["n"] == 0


async def test_a_running_plan_and_a_waiting_alert_are_dropped(client):
    task = asyncio.create_task(asyncio.sleep(60), name="job1")
    alert = asyncio.create_task(asyncio.sleep(60))
    coach._TASKS.add(task)
    coach._JOBS["job1"] = {"status": "queued", "user_id": 1}
    coach._QUEUE.append("job1")
    coach._ACTIVE_BY_USER[1] = "job1"
    rest_alert._waiting[(1, "phone")] = alert
    try:
        await client.post("/delete-account", data=FORM)
        await asyncio.sleep(0)
        assert task.cancelled() and alert.cancelled()
        assert "job1" not in coach._JOBS and "job1" not in coach._QUEUE and 1 not in coach._ACTIVE_BY_USER
        assert not rest_alert._waiting
    finally:
        coach._TASKS.discard(task)


def test_backup_days_counts_the_longer_kept_copy(monkeypatch, tmp_path):
    monkeypatch.delenv("MIRROR_DIR", raising=False)
    monkeypatch.setenv("KEEP_DAYS", "7")
    assert account.backup_days() == 7
    monkeypatch.setenv("MIRROR_DIR", str(tmp_path))
    monkeypatch.setenv("MIRROR_KEEP", "30")
    assert account.backup_days() == 30
