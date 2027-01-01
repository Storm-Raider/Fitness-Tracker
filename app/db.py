import asyncio
import contextlib
import contextvars
import os as _os
import re
import sys as _sys

# SQLCipher: replace sqlite3 with pysqlcipher3 before aiosqlite is imported.
# PRAGMA key must be the first command after connect — see open_db().
_DB_ENCRYPTION_KEY = _os.environ.get("DB_ENCRYPTION_KEY", "").strip()
if _DB_ENCRYPTION_KEY:
    try:
        import sqlcipher3.dbapi2 as _sqlcipher3  # noqa: F401
        _sys.modules.setdefault("sqlite3", _sqlcipher3)
    except ImportError:
        import logging as _early_log
        _early_log.basicConfig()
        _early_log.getLogger(__name__).warning(
            "DB_ENCRYPTION_KEY is set but sqlcipher3 is not installed — "
            "database will run UNENCRYPTED. "
            "Install: pip install sqlcipher3"
        )
        _DB_ENCRYPTION_KEY = ""

import logging
import aiosqlite
from aiosqlite.context import Result
from pathlib import Path

from app.data.exercises import EXERCISES, RETIRED_EXERCISES, infer_muscle_and_category
from app.data.routines import ROUTINES
from app.utils.pr_utils import epley

_conn: aiosqlite.Connection | None = None

# The single writer's lock for the shared connection. write_tx() holds it for
# a whole transaction, and every other write statement takes it for its one
# statement (see _gate_writes), so no write ever runs inside someone else's
# open transaction. Only write_tx opens transactions (a test enforces it).
# One global lock, not per-table/per-route: this app's real concurrency is
# low enough that serializing writes is the right amount of locking.
write_lock = asyncio.Lock()

# True while the current task is inside write_tx(). write_tx takes write_lock,
# which is not reentrant, so nested use would deadlock; the flag turns that
# into an immediate error instead.
_in_write_tx: contextvars.ContextVar[bool] = contextvars.ContextVar("in_write_tx", default=False)


class WriteConflict(Exception):
    """Raised inside write_tx() when a compare-and-set guard finds the row changed.

    write_tx COMMITs (nothing was written, the guard runs first) and re-raises;
    app.main turns it into a 409 response carrying `kind` so a client can tell, say,
    a stale tab from a replaced plan.
    """

    def __init__(self, message: str = "", kind: str = "conflict"):
        super().__init__(message)
        self.kind = kind


@contextlib.asynccontextmanager
async def write_tx(conn: aiosqlite.Connection):
    """One atomic write: write_lock + BEGIN IMMEDIATE ... COMMIT.

    Rules for the body: database statements only (never await the network or
    sleep while holding the app's single write lock), and put any
    compare-and-set UPDATE first, raising WriteConflict when it matches no row.
    Any other exception rolls the whole transaction back.
    """
    if _in_write_tx.get():
        raise RuntimeError("nested write_tx")
    async with write_lock:  # module global, so clear_db()'s fresh lock is seen
        token = _in_write_tx.set(True)
        try:
            await conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                await conn.execute("COMMIT")
            except WriteConflict:
                await conn.execute("COMMIT")
                raise
            except BaseException:
                try:
                    await conn.execute("ROLLBACK")
                except Exception:
                    logging.warning("write_tx: ROLLBACK failed", exc_info=True)
                raise
        finally:
            _in_write_tx.reset(token)


async def _commit_is_a_noop() -> None:
    return None


# Statements that only read: they run at once, even while another request's
# transaction is open. PRAGMA only tunes or inspects the connection.
_READ_ONLY = re.compile(r"^\s*(SELECT|EXPLAIN|PRAGMA)\b", re.IGNORECASE)
_WITH_WRITE = re.compile(r"\b(INSERT|UPDATE|DELETE|REPLACE)\b", re.IGNORECASE)


def _is_write(sql: str) -> bool:
    if _READ_ONLY.match(sql):
        return False
    if re.match(r"^\s*WITH\b", sql, re.IGNORECASE):
        return bool(_WITH_WRITE.search(sql))
    return True


def _gate_writes(conn: aiosqlite.Connection) -> None:
    """Make every write outside write_tx wait for write_lock.

    The connection is shared and autocommit, so a write issued while another
    request's write_tx is open would run inside that transaction and vanish if
    it rolled back. Taking the lock queues the write until the transaction
    ends. Inside write_tx the lock is already held, so statements pass through.
    """
    execute, executemany, executescript = conn.execute, conn.executemany, conn.executescript

    async def _gated(run, sql):
        if _in_write_tx.get() or not _is_write(sql):
            return await run()
        async with write_lock:   # module global: clear_db() replaces it
            return await run()

    def gated_execute(sql, parameters=None):
        return Result(_gated(lambda: execute(sql, parameters), sql))

    def gated_executemany(sql, parameters):
        return Result(_gated(lambda: executemany(sql, parameters), sql))

    def gated_executescript(sql_script):
        return Result(_gated(lambda: executescript(sql_script), "BEGIN"))

    conn.execute, conn.executemany, conn.executescript = gated_execute, gated_executemany, gated_executescript


SCHEMA = Path(__file__).parent.parent / "schema.sql"


_MIGRATIONS = [
    "ALTER TABLE users ADD COLUMN email TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL",
    """CREATE TABLE IF NOT EXISTS password_reset_tokens (
        token      TEXT     PRIMARY KEY,
        user_id    INTEGER  NOT NULL REFERENCES users(id),
        created_at DATETIME NOT NULL DEFAULT (datetime('now','localtime')),
        expires_at DATETIME NOT NULL,
        used_at    DATETIME NULL
    )""",
    "ALTER TABLE exercises ADD COLUMN category TEXT",
    "ALTER TABLE exercises ADD COLUMN equipment TEXT",
    "ALTER TABLE exercises ADD COLUMN muscle_primary TEXT",
    "ALTER TABLE exercises ADD COLUMN muscle_secondary TEXT",
    "ALTER TABLE exercises ADD COLUMN cue TEXT",
    "ALTER TABLE exercises DROP COLUMN muscle_primary",
    "ALTER TABLE exercises DROP COLUMN muscle_secondary",
    "ALTER TABLE sets ADD COLUMN rpe INTEGER",
    """CREATE TABLE IF NOT EXISTS cardio_logs (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id          INTEGER NOT NULL REFERENCES users(id),
        exercise_id      INTEGER REFERENCES exercises(id),
        logged_date      TEXT    NOT NULL DEFAULT (date('now','localtime')),
        duration_minutes REAL    NOT NULL,
        distance_km      REAL,
        notes            TEXT,
        created_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "ALTER TABLE cardio_logs ADD COLUMN workout_id INTEGER REFERENCES workouts(id)",
    "ALTER TABLE body_metrics ADD COLUMN notes TEXT",
    "ALTER TABLE body_metrics ADD COLUMN entry_date TEXT",
    """CREATE TABLE IF NOT EXISTS user_settings (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        weekly_goal_sessions INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS exercise_goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        exercise_id INTEGER NOT NULL REFERENCES exercises(id),
        target_kg REAL NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        UNIQUE(user_id, exercise_id)
    )""",
    """CREATE TABLE IF NOT EXISTS workout_templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""",
    """CREATE TABLE IF NOT EXISTS workout_template_exercises (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        template_id INTEGER NOT NULL REFERENCES workout_templates(id) ON DELETE CASCADE,
        exercise_id INTEGER NOT NULL REFERENCES exercises(id),
        order_idx INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS body_measurements (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        logged_date TEXT    NOT NULL DEFAULT (date('now','localtime')),
        site        TEXT    NOT NULL,
        value_cm    REAL    NOT NULL,
        notes       TEXT,
        created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_bm_user_site ON body_measurements(user_id, site, logged_date)",
    """CREATE TABLE IF NOT EXISTS user_achievements (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        achievement_id TEXT NOT NULL,
        unlocked_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE(user_id, achievement_id)
    )""",
    """CREATE TABLE IF NOT EXISTS mesocycle_plans (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name        TEXT NOT NULL,
        goal        TEXT NOT NULL,
        weeks       INTEGER NOT NULL,
        plan_json   TEXT NOT NULL,
        created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS workout_enrichments (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workout_id   INTEGER NOT NULL UNIQUE REFERENCES workouts(id) ON DELETE CASCADE,
        form_info    TEXT    NOT NULL DEFAULT '{}',
        generated_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "ALTER TABLE user_settings ADD COLUMN pref_unit TEXT NOT NULL DEFAULT 'kg'",
    """CREATE TABLE IF NOT EXISTS coach_plans (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title         TEXT    NOT NULL,
        goal          TEXT    NOT NULL,
        days_per_week INTEGER NOT NULL,
        plan_json     TEXT    NOT NULL,
        model         TEXT,
        created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coach_plans_user ON coach_plans(user_id, created_at)",
    """CREATE TABLE IF NOT EXISTS deleted_items (
        token      TEXT    PRIMARY KEY,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind       TEXT    NOT NULL,
        label      TEXT    NOT NULL,
        payload    TEXT    NOT NULL,
        deleted_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_deleted_items_user ON deleted_items(user_id, deleted_at)",
    """CREATE TABLE IF NOT EXISTS challenge_attempts (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        template_key TEXT    NOT NULL,
        title        TEXT    NOT NULL,
        total_days   INTEGER NOT NULL,
        status       TEXT    NOT NULL DEFAULT 'active',
        started_on   TEXT    NOT NULL DEFAULT (date('now','localtime')),
        ended_on     TEXT,
        created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_challenge_attempts_user ON challenge_attempts(user_id, status)",
    """CREATE TABLE IF NOT EXISTS challenge_checkins (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        attempt_id INTEGER NOT NULL REFERENCES challenge_attempts(id) ON DELETE CASCADE,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        day_date   TEXT    NOT NULL,
        rules_json TEXT    NOT NULL DEFAULT '{}',
        updated_at TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE(attempt_id, day_date)
    )""",
    # Custom per-attempt rules for editable challenges (75 Medium).
    # NULL means "use template defaults"; JSON array means user-defined rules.
    "ALTER TABLE challenge_attempts ADD COLUMN rules_json TEXT NULL",
    # Server-side session registry for revocable logins.
    # Logout deletes the row; middleware rejects cookies whose sid is absent.
    """CREATE TABLE IF NOT EXISTS sessions (
        id         TEXT    PRIMARY KEY,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at TEXT    NOT NULL,
        created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)",
    "ALTER TABLE user_settings ADD COLUMN pref_distance TEXT NOT NULL DEFAULT 'km'",
    """CREATE TABLE IF NOT EXISTS daily_logs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        log_date     TEXT    NOT NULL,
        day_number   INTEGER,
        weight_kg    REAL,
        workout      TEXT,
        meal_1       TEXT,
        meal_2       TEXT,
        meal_3       TEXT,
        water_l      REAL,
        energy       TEXT CHECK(energy IN ('low','medium','high')),
        motivation   TEXT CHECK(motivation IN ('low','medium','high')),
        sleep_hrs    REAL,
        steps        INTEGER,
        notes        TEXT,
        created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE(user_id, log_date)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_daily_logs_user ON daily_logs(user_id, log_date)",
    # REPAIR: pref_distance was first added mid-list (index 35), which shifted the
    # daily_logs migrations and caused the live DB to skip it (its slot was already
    # marked applied by the old daily_logs-table migration). Re-add it as a fresh
    # tail entry so it runs on databases that missed it. Harmless on fresh installs
    # (the runner swallows the "duplicate column" error). Migrations are APPEND-ONLY
    # — never insert in the middle again.
    "ALTER TABLE user_settings ADD COLUMN pref_distance TEXT NOT NULL DEFAULT 'km'",
    # Bodyweight sets: weight_kg stores the EFFECTIVE load (bodyweight + added) so
    # volume math is unchanged; added_weight_kg (NULL = a normal weighted set)
    # records the extra plate/belt weight and flags the set as bodyweight for
    # display ("BW +20kg" vs a bare number).
    "ALTER TABLE sets ADD COLUMN added_weight_kg REAL",
    # Timed-hold exercises (planks): log_type='time' on the exercise; a set then
    # stores duration_seconds and reps=0 (so it stays out of the kg-volume sum,
    # which is weight×reps). Holds progress by time, not volume.
    "ALTER TABLE exercises ADD COLUMN log_type TEXT",
    "ALTER TABLE sets ADD COLUMN duration_seconds INTEGER",
    # Body measurement unit preference (cm / in) — separate from pref_unit (weight)
    "ALTER TABLE user_settings ADD COLUMN pref_body_measurement TEXT NOT NULL DEFAULT 'cm'",
    # Post-plan feedback — too_easy | just_right | too_hard | skipped_often | NULL
    "ALTER TABLE coach_plans ADD COLUMN feedback TEXT",
    # Achievement toast notifications — 0 = unseen, 1 = shown
    "ALTER TABLE user_achievements ADD COLUMN seen INTEGER NOT NULL DEFAULT 0",
    # Remove orphaned coach-created routines (from deleted plans). The coach names
    # routines "<title> · Day N: <focus>"; that middle-dot pattern is unique to
    # generated plans. Only deletes routines NOT referenced by any active coach plan.
    """DELETE FROM routines
       WHERE user_id IS NOT NULL
         AND name LIKE '% · Day %'
         AND id NOT IN (
             SELECT CAST(value AS INTEGER)
             FROM coach_plans, json_each(json_extract(plan_json, '$.routine_ids'))
             WHERE json_extract(plan_json, '$.routine_ids') IS NOT NULL
         )""",
    # idx=46 slot was consumed by a second pass of the orphaned-routines cleanup
    # after an index-shift incident. This no-op placeholder preserves index parity
    # so idx=47 is the true new migration on already-migrated databases.
    "SELECT 1",
    # Coach plan lifecycle: 'draft' = generated but not yet confirmed by user;
    # 'saved' = confirmed, routines created. Default keeps existing rows as saved.
    "ALTER TABLE coach_plans ADD COLUMN status TEXT NOT NULL DEFAULT 'saved'",
    # Multi-use invite links: an invite is valid while uses_count < max_uses.
    # DEFAULT 1 means pre-existing invite rows keep their original
    # one-time-use behavior after this migration runs.
    "ALTER TABLE invite_tokens ADD COLUMN max_uses INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE invite_tokens ADD COLUMN uses_count INTEGER NOT NULL DEFAULT 0",
    # Backfill: any invite already consumed under the old one-time-use scheme
    # (used_at set) must not become usable again just because uses_count
    # defaulted to 0. Mark it as already at its cap.
    "UPDATE invite_tokens SET uses_count = max_uses WHERE used_at IS NOT NULL",
    # used_by named a single user; multi-use invites can be used by several,
    # so a single FK column no longer makes sense. No audit trail replaces it
    # (see docs/superpowers/specs/2026-07-12-multi-use-invite-links-design.md).
    "ALTER TABLE invite_tokens DROP COLUMN used_by",
    # ── Coach chat (docs/designs/coach-chat.md). Append-only: one statement per entry. ──
    """CREATE TABLE IF NOT EXISTS coach_messages (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        plan_id      INTEGER NOT NULL REFERENCES coach_plans(id) ON DELETE CASCADE,
        user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        role         TEXT    NOT NULL CHECK(role IN ('user','model')),
        content      TEXT    NOT NULL,
        changed_days TEXT,
        changes      TEXT,
        undone       INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coach_messages_plan ON coach_messages(plan_id, id)",
    """CREATE TABLE IF NOT EXISTS coach_notes (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        text           TEXT    NOT NULL,
        source_plan_id INTEGER REFERENCES coach_plans(id) ON DELETE SET NULL,
        created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE(user_id, text COLLATE NOCASE)
    )""",
    # updated_at: last activity, used ONLY by the 7-day draft purge.
    "ALTER TABLE coach_plans ADD COLUMN updated_at TEXT",
    # rev: the compare-and-set token for stale-tab detection (a nullable timestamp
    # would never match: NULL = ? is never true).
    "ALTER TABLE coach_plans ADD COLUMN rev INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE coach_plans ADD COLUMN undo_json TEXT",
    # One row per America/Los_Angeles day: how many Gemini requests the coach made.
    """CREATE TABLE IF NOT EXISTS coach_usage (
        day   TEXT    PRIMARY KEY,
        count INTEGER NOT NULL DEFAULT 0
    )""",
    "ALTER TABLE user_settings ADD COLUMN coach_chat_ack_at TEXT",
    # The coach plan's target for this exercise (sets, reps, load, RIR, rest, cue,
    # progression) as JSON, shown in the workout logger. NULL for hand-made routines.
    "ALTER TABLE routine_exercises ADD COLUMN target_json TEXT",
    # Oura Ring (app/utils/oura_sync.py). One connection per user; tokens live
    # only here, in the encrypted database, never in the browser or the logs.
    """CREATE TABLE IF NOT EXISTS oura_connections (
        user_id         INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        access_token    TEXT    NOT NULL,
        refresh_token   TEXT,
        expires_at      TEXT    NOT NULL,
        scope           TEXT,
        connected_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
        last_sync_at    TEXT,
        last_error      TEXT,
        needs_reconnect INTEGER NOT NULL DEFAULT 0
    )""",
    # One row per user per Oura day; every value may be missing.
    """CREATE TABLE IF NOT EXISTS oura_daily (
        user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        day             TEXT    NOT NULL,
        sleep_score     INTEGER,
        readiness_score INTEGER,
        sleep_hours     REAL,
        hrv_ms          REAL,
        resting_hr      REAL,
        steps           INTEGER,
        active_calories INTEGER,
        temp_deviation  REAL,
        updated_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
        PRIMARY KEY (user_id, day)
    )""",
    # Weight suggestions (app/utils/progression.py): "Not yet" hides an
    # exercise's suggestion until this date.
    """CREATE TABLE IF NOT EXISTS progression_snoozes (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        exercise_id INTEGER NOT NULL REFERENCES exercises(id) ON DELETE CASCADE,
        until       TEXT    NOT NULL,
        PRIMARY KEY (user_id, exercise_id)
    )""",
    # Bundled exercise database (free-exercise-db, 2026-11-04): where an exercise
    # came from, its tier (1 = Common, shown first), and the database's level,
    # step-by-step instructions (JSON list) and photo paths (JSON list).
    "ALTER TABLE exercises ADD COLUMN source TEXT",
    "ALTER TABLE exercises ADD COLUMN tier INTEGER",
    "ALTER TABLE exercises ADD COLUMN level TEXT",
    "ALTER TABLE exercises ADD COLUMN instructions TEXT",
    "ALTER TABLE exercises ADD COLUMN images TEXT",
    "ALTER TABLE exercises ADD COLUMN fedb_id TEXT",
    "CREATE INDEX IF NOT EXISTS idx_exercises_tier ON exercises(tier)",
    "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT)",
    # Where an exercise's steps came from: 'fedb' (free-exercise-db) or 'zenkai' (written for the app).
    "ALTER TABLE exercises ADD COLUMN steps_source TEXT",
    # The Plan page's last setup (equipment, session length, focus muscles), as JSON.
    "ALTER TABLE user_settings ADD COLUMN plan_setup TEXT",
    # 2026-11-15 review: the per-user tables read on most pages had no index on their
    # owner, so each read scanned the whole table (cardio_logs on Home, Analytics,
    # Achievements and Challenges; routines and their exercises on Plan and in a session).
    "CREATE INDEX IF NOT EXISTS idx_cardio_logs_user_date ON cardio_logs(user_id, logged_date)",
    "CREATE INDEX IF NOT EXISTS idx_routines_user ON routines(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_routine_exercises_routine ON routine_exercises(routine_id, order_idx)",
    "CREATE INDEX IF NOT EXISTS idx_mesocycle_plans_user ON mesocycle_plans(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_workout_templates_user ON workout_templates(user_id)",
    # The id a phone gives a set before sending it (app/static/set_queue.js). A set
    # logged without signal is sent again until an answer arrives; the id is what
    # stops a resend from saving the set twice. NULL for sets logged any other way.
    "ALTER TABLE sets ADD COLUMN client_id TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_sets_user_client ON sets(user_id, client_id) "
    "WHERE client_id IS NOT NULL",
    # Warm-up sets (2026-12-26): kept in the session, but not training. Anything that
    # measures training (volume, records, set counts, suggestions, the coach) reads the
    # view work_sets; `sets` is for the session itself, export, undo and the like.
    # tests/test_warmup_sets.py lists which code may read `sets` directly.
    "ALTER TABLE sets ADD COLUMN is_warmup INTEGER NOT NULL DEFAULT 0",
    "CREATE VIEW IF NOT EXISTS work_sets AS SELECT * FROM sets WHERE is_warmup = 0",
    # When the user agreed that generating a plan sends their training to Google. Apart
    # from coach_chat_ack_at: the chat's note doesn't cover everything a plan sends.
    "ALTER TABLE user_settings ADD COLUMN coach_plan_ack_at TEXT",
    # Strength goals (app/utils/goals.py): the day to reach it by, YYYY-MM-DD, or NULL.
    "ALTER TABLE exercise_goals ADD COLUMN target_date TEXT",
    # The user's own note on an exercise (seat height, grip), shown whenever they do it.
    """CREATE TABLE IF NOT EXISTS exercise_notes (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        exercise_id INTEGER NOT NULL REFERENCES exercises(id),
        note TEXT NOT NULL,
        PRIMARY KEY (user_id, exercise_id)
    )""",
    # The routine a session follows and the session it repeats, so Resume keeps its
    # plan. Not foreign keys: undoing a deleted session must work after either is gone.
    "ALTER TABLE workouts ADD COLUMN routine_id INTEGER",
    "ALTER TABLE workouts ADD COLUMN repeat_of INTEGER",
]


def _already_applied(error: str) -> bool:
    """True when a migration's error means its change is already in the schema."""
    msg = error.lower()
    return any(s in msg for s in ("duplicate column", "no such column", "already exists"))


async def init_db(conn: aiosqlite.Connection) -> None:
    await conn.executescript(SCHEMA.read_text())

    await conn.execute(
        "CREATE TABLE IF NOT EXISTS _schema_migrations "
        "(idx INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, error TEXT)"
    )
    # A recorded failure counts as applied only when it says the change is
    # already there; anything else (e.g. "database is locked") is retried on
    # every boot until it succeeds.
    async with conn.execute("SELECT idx, error FROM _schema_migrations") as _cur:
        _applied = {row[0] for row in await _cur.fetchall()
                    if row[1] is None or _already_applied(row[1])}

    for idx, sql in enumerate(_MIGRATIONS):
        if idx in _applied:
            continue
        try:
            await conn.execute(sql)
            await conn.execute(
                "INSERT OR REPLACE INTO _schema_migrations(idx, applied_at) VALUES (?, datetime('now','localtime'))",
                (idx,),
            )
        except Exception as exc:
            if _already_applied(str(exc)):
                logging.debug("Migration %d already applied: %s", idx, exc)
            else:
                logging.warning("Migration %d failed (retried next start): %s | sql: %.120s", idx, exc, sql)
            await conn.execute(
                "INSERT OR REPLACE INTO _schema_migrations(idx, applied_at, error) VALUES (?, datetime('now','localtime'), ?)",
                (idx, str(exc)),
            )

    # OV3: validate all routine exercise names exist before any DB writes
    exercise_names = {ex["name"] for ex in EXERCISES}
    for routine in ROUTINES:
        for ex_name in routine["exercises"]:
            if ex_name not in exercise_names:
                raise ValueError(
                    f"Routine '{routine['name']}' references unknown exercise '{ex_name}'"
                )

    await conn.execute("BEGIN IMMEDIATE")
    await _copy_templates_to_routines(conn)
    for ex in EXERCISES:
        await conn.execute(
            "INSERT OR IGNORE INTO exercises(name) VALUES (?)", (ex["name"],)
        )
        await conn.execute(
            """UPDATE exercises
               SET category=?, equipment=?, cue=?, log_type=?
               WHERE name=?""",
            (
                ex["category"],
                ex["equipment"],
                ex["cue"],
                ex.get("log_type", "reps"),
                ex["name"],
            ),
        )
    for ex in EXERCISES:
        async with conn.execute("SELECT id FROM exercises WHERE name=?", (ex["name"],)) as _cur:
            row = await _cur.fetchone()
        if row:
            ex_id = row["id"]
            muscles = []
            for m in (ex.get("muscle_primary") or "").split(", "):
                m = m.strip()
                if m:
                    muscles.append((ex_id, m, 1))
            for m in (ex.get("muscle_secondary") or "").split(", "):
                m = m.strip()
                if m:
                    muscles.append((ex_id, m, 0))
            seen: dict = {}
            for (eid, muscle, is_p) in muscles:
                if muscle not in seen:
                    seen[muscle] = is_p
            await conn.execute(
                "DELETE FROM exercise_muscles WHERE exercise_id = ?", (ex_id,)
            )
            for muscle, is_p in seen.items():
                await conn.execute(
                    "INSERT INTO exercise_muscles(exercise_id, muscle, is_primary) VALUES (?,?,?)",
                    (ex_id, muscle, is_p),
                )

    # Built-in routines keep their id across starts: open sessions and the phone's
    # remembered supersets point at it. One that is no longer shipped is removed.
    async with conn.execute("SELECT id, name FROM routines WHERE user_id IS NULL ORDER BY id DESC") as cur:
        built_in = {r["name"]: r["id"] for r in await cur.fetchall()}
    keep = [built_in[r["name"]] for r in ROUTINES if r["name"] in built_in]
    await conn.execute(
        f"DELETE FROM routines WHERE user_id IS NULL AND id NOT IN ({','.join('?' * len(keep))})", keep
    )
    for routine in ROUTINES:
        routine_id = built_in.get(routine["name"])
        if routine_id is None:
            cur = await conn.execute(
                "INSERT INTO routines(name, user_id) VALUES (?, NULL)", (routine["name"],)
            )
            routine_id = cur.lastrowid
        await conn.execute("DELETE FROM routine_exercises WHERE routine_id = ?", (routine_id,))
        for idx, ex_name in enumerate(routine["exercises"]):
            await conn.execute(
                """INSERT OR IGNORE INTO routine_exercises(routine_id, exercise_id, order_idx)
                   SELECT ?, id, ? FROM exercises WHERE name=?""",
                (routine_id, idx, ex_name),
            )

    await _seed_exercise_db(conn)

    # Retire deprecated junk exercises — but ONLY when nothing references them.
    # Runs after the global routines are re-seeded above (so their stale rows are
    # gone first). Any exercise a user actually trained (sets), or that lives in a
    # user routine / template / cardio log / goal / note, is left untouched.
    for name in RETIRED_EXERCISES:
        async with conn.execute("SELECT id FROM exercises WHERE name=?", (name,)) as _c:
            _row = await _c.fetchone()
        if not _row:
            continue
        eid = _row["id"]
        async with conn.execute(
            "SELECT (SELECT COUNT(*) FROM sets WHERE exercise_id=:e)"
            "     + (SELECT COUNT(*) FROM routine_exercises WHERE exercise_id=:e)"
            "     + (SELECT COUNT(*) FROM workout_template_exercises WHERE exercise_id=:e)"
            "     + (SELECT COUNT(*) FROM cardio_logs WHERE exercise_id=:e)"
            "     + (SELECT COUNT(*) FROM exercise_goals WHERE exercise_id=:e)"
            "     + (SELECT COUNT(*) FROM exercise_notes WHERE exercise_id=:e) AS refs",
            {"e": eid},
        ) as _c:
            refs = (await _c.fetchone())["refs"]
        if refs == 0:
            await conn.execute("DELETE FROM exercise_muscles WHERE exercise_id=?", (eid,))
            await conn.execute("DELETE FROM exercises WHERE id=?", (eid,))

    # Backfill: any exercise with no muscle group (e.g. older custom exercises
    # created via the in-workout quick-add before this) gets one inferred from its
    # name, so it shows up in the muscle filter and stats coverage.
    async with conn.execute(
        """SELECT e.id, e.name, e.category FROM exercises e
           WHERE NOT EXISTS (SELECT 1 FROM exercise_muscles em WHERE em.exercise_id = e.id)"""
    ) as _c:
        _orphans = [dict(r) for r in await _c.fetchall()]
    for ex in _orphans:
        muscle, category = infer_muscle_and_category(ex["name"])
        if not ex.get("category") and category:
            await conn.execute("UPDATE exercises SET category=? WHERE id=?", (category, ex["id"]))
        if muscle:
            await conn.execute(
                "INSERT INTO exercise_muscles(exercise_id, muscle, is_primary) VALUES (?, ?, 1)",
                (ex["id"], muscle),
            )

    await conn.execute("COMMIT")
    logging.info("Seeded %d exercises, %d global routines", len(EXERCISES), len(ROUTINES))


async def open_db(path: str, *, copy_from: str | None = None) -> aiosqlite.Connection:
    """Open the shared connection and bring the schema and seed data up to date.

    copy_from (tests only): the path of a database open_db already initialised.
    Its contents are copied in and init_db is skipped, so each test gets a fresh,
    fully seeded database in milliseconds instead of re-loading 900 exercises."""
    conn = await aiosqlite.connect(path, isolation_level=None)
    conn.row_factory = aiosqlite.Row
    # The connection is shared by every request and runs in autocommit mode
    # (isolation_level=None). A stray `await conn.commit()` from one request
    # would therefore COMMIT another request's open BEGIN IMMEDIATE, and its
    # later ROLLBACK would fail with the partial writes already persisted.
    # Transactions end only with an explicit execute("COMMIT"/"ROLLBACK")
    # (write_tx and the existing BEGIN IMMEDIATE sites do), so commit() is
    # made a no-op; outside a transaction each statement already autocommits.
    conn.commit = _commit_is_a_noop
    _gate_writes(conn)
    await conn.create_function("e1rm", 2, epley, deterministic=True)
    if _DB_ENCRYPTION_KEY:
        # SQLCipher: must precede every other query, including PRAGMAs.
        # Hex-blob format avoids injection: x'<64 lowercase hex chars>'
        await conn.execute(f"PRAGMA key=\"x'{_DB_ENCRYPTION_KEY}'\"")
        try:
            await conn.execute("SELECT count(*) FROM sqlite_master")
        except Exception as exc:
            await conn.close()
            raise RuntimeError(
                "DB_ENCRYPTION_KEY is set but the database could not be opened. "
                "Either the key is wrong or the database is not yet encrypted. "
                "Run: python scripts/encrypt_db.py"
            ) from exc
    if copy_from:
        src = await aiosqlite.connect(copy_from)
        try:
            await src.backup(conn)
        finally:
            await src.close()
        await conn.execute("PRAGMA foreign_keys=ON")
        return conn
    await conn.execute("PRAGMA journal_mode=WAL")
    await conn.execute("PRAGMA foreign_keys=ON")
    await init_db(conn)
    return conn


async def get_db() -> aiosqlite.Connection:
    """FastAPI dependency — yields the shared connection."""
    assert _conn is not None, "DB not initialised; call set_db() from lifespan"
    yield _conn


def set_db(conn: aiosqlite.Connection) -> None:
    global _conn
    _conn = conn


def clear_db() -> None:
    # Recreating write_lock (not just clearing it) matters for tests: each
    # pytest-asyncio test gets its own event loop, and an asyncio.Lock binds
    # to whichever loop first awaits it — reusing one Lock across tests would
    # raise "attached to a different loop". Routes reference this via
    # `app.db.write_lock` (not `from app.db import write_lock`) specifically
    # so this reassignment is visible to them. Also runs once at production
    # shutdown (see main.py's lifespan) — harmless there, since nothing
    # acquires the lock again after the connection is closed.
    global _conn, write_lock
    _conn = None
    write_lock = asyncio.Lock()


async def _copy_templates_to_routines(conn: aiosqlite.Connection) -> None:
    """Once: every saved workout template becomes one of its owner's routines
    (2026-12-31, templates and routines did the same job). The template tables stay
    as they were, so nothing is lost. Templates without exercises are left out: a
    routine needs at least one. Runs inside
    init_db's transaction, so the copies and the marker are saved together."""
    async with conn.execute("SELECT 1 FROM app_meta WHERE key='templates_to_routines'") as cur:
        if await cur.fetchone():
            return
    async with conn.execute(
        "SELECT id, user_id, name FROM workout_templates "
        "WHERE id IN (SELECT template_id FROM workout_template_exercises) ORDER BY id"
    ) as cur:
        rows = await cur.fetchall()
    for t in rows:
        async with conn.execute("INSERT INTO routines(name, user_id) VALUES (?, ?)", (t["name"], t["user_id"])) as cur:
            routine_id = cur.lastrowid
        await conn.execute(
            "INSERT INTO routine_exercises(routine_id, exercise_id, order_idx) "
            "SELECT ?, exercise_id, order_idx FROM workout_template_exercises WHERE template_id = ?",
            (routine_id, t["id"]),
        )
    await conn.execute("INSERT INTO app_meta(key, value) VALUES ('templates_to_routines', ?)", (str(len(rows)),))
    if rows:
        logging.info("copied %d workout templates into routines", len(rows))


async def _seed_exercise_db(conn: aiosqlite.Connection) -> None:
    """Load app/data/exercise_db.json (scripts/exercise_db/build.py). Runs inside
    init_db's transaction; skipped when the file hasn't changed since last time.

    Curated exercises are enriched in place (instructions, level, photos), never
    renamed or re-tagged. Database exercises are added under their own names. An
    exercise a user created (source IS NULL) is never taken over, even when the
    database has one of the same name."""
    import hashlib
    import json as _json
    from pathlib import Path

    path = Path(__file__).parent / "data" / "exercise_db.json"
    if not path.exists():
        return
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    async with conn.execute("SELECT value FROM app_meta WHERE key='exercise_db'") as cur:
        row = await cur.fetchone()
    if row and row["value"] == digest:
        return

    data = _json.loads(raw)
    async with conn.execute("SELECT name, source FROM exercises") as cur:
        existing = {r["name"]: r["source"] for r in await cur.fetchall()}

    # Batched with executemany: ~900 rows one await at a time cost ~0.4s per
    # fresh database (every test, every cold start on the Pi).
    curated, fedb = [], []
    for ex in data["exercises"]:
        steps = _json.dumps(ex.get("instructions") or [], ensure_ascii=False)
        pics = _json.dumps(ex.get("images") or [])
        if ex["source"] == "curated":
            curated.append((ex["tier"], ex.get("level"), steps, ex.get("steps_source"), pics,
                            ex.get("fedb_id"), ex["name"]))
        elif existing.get(ex["name"], "fedb") == "fedb":
            # absent, or ours from an earlier load; a user's own exercise
            # (or a curated one) of the same name is left alone
            fedb.append((ex, steps, pics))

    await conn.executemany(
        """UPDATE exercises SET source='curated', tier=?, level=?, instructions=?,
           steps_source=?, images=?, fedb_id=? WHERE name=?""",
        curated,
    )
    await conn.executemany(
        "INSERT INTO exercises(name) VALUES (?)",
        [(ex["name"],) for ex, _, _ in fedb if ex["name"] not in existing],
    )
    await conn.executemany(
        """UPDATE exercises SET category=?, equipment=?, log_type=?, source='fedb', tier=?,
           level=?, instructions=?, steps_source=?, images=?, fedb_id=? WHERE name=?""",
        [(ex["category"], ex["equipment"], ex.get("log_type", "reps"), ex["tier"], ex.get("level"),
          steps, ex.get("steps_source"), pics, ex["fedb_id"], ex["name"]) for ex, steps, pics in fedb],
    )
    async with conn.execute("SELECT id, name FROM exercises WHERE source='fedb'") as cur:
        ids = {r["name"]: r["id"] for r in await cur.fetchall()}
    await conn.execute(
        "DELETE FROM exercise_muscles WHERE exercise_id IN "
        "(SELECT id FROM exercises WHERE source='fedb')"
    )
    await conn.executemany(
        "INSERT INTO exercise_muscles(exercise_id, muscle, is_primary) VALUES (?, ?, ?)",
        [(ids[ex["name"]], m, prim) for ex, _, _ in fedb
         for key, prim in (("muscle_primary", 1), ("muscle_secondary", 0))
         for m in ex.get(key) or []],
    )

    await conn.execute(
        "INSERT INTO app_meta(key, value) VALUES ('exercise_db', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (digest,),
    )
    logging.info("exercise db: loaded %d exercises", data.get("count", 0))

