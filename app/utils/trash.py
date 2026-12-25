"""
Recoverable deletes ("recycle bin").

Rather than a `deleted_at` column on every table — which would force a
`WHERE deleted_at IS NULL` filter onto every one of the app's analytical
queries over `sets` (stats, PRs, dashboard, coach, achievements, export), and
silently miscount if any were missed — deletes here CAPTURE the full row(s)
into `deleted_items` and remove them from the live tables. Every existing query
stays correct untouched. Undo re-inserts the captured rows.

Each delete returns a (token, label); POST /undo/{token} restores it. Captured
items older than TRASH_TTL_DAYS are purged opportunistically on each delete.
"""

import json
import uuid

import aiosqlite

TRASH_TTL_DAYS = 7


class RestoreError(Exception):
    """Raised when a captured item can no longer be restored cleanly."""


async def _columns(conn: aiosqlite.Connection, table: str) -> list[str]:
    async with conn.execute(f"PRAGMA table_info({table})") as cur:
        return [r["name"] for r in await cur.fetchall()]


async def _row(conn, table: str, row_id: int, uid: int) -> dict | None:
    async with conn.execute(
        f"SELECT * FROM {table} WHERE id = ? AND user_id = ?", (row_id, uid)
    ) as cur:
        r = await cur.fetchone()
    return dict(r) if r else None


async def _exists(conn, table: str, row_id, uid: int) -> bool:
    async with conn.execute(
        f"SELECT 1 FROM {table} WHERE id = ? AND user_id = ?", (row_id, uid)
    ) as cur:
        return await cur.fetchone() is not None


async def _exercise_name(conn, exercise_id) -> str | None:
    if exercise_id is None:
        return None
    async with conn.execute("SELECT name FROM exercises WHERE id = ?", (exercise_id,)) as cur:
        r = await cur.fetchone()
    return r["name"] if r else None


def _insert(table: str, row: dict, cols: list[str], keep_id: bool = False) -> tuple[str, list]:
    """Build an INSERT from a captured row, skipping any column that no longer
    exists in the table. `id` is kept only when keep_id (see _id_free)."""
    keys = [k for k in row if k in cols and (keep_id or k != "id")]
    placeholders = ", ".join("?" for _ in keys)
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({placeholders})"
    return sql, [row[k] for k in keys]


async def _id_free(conn, table: str, row: dict) -> bool:
    """Undo puts a row back under its own id: these tables are AUTOINCREMENT,
    so a deleted id is never handed out again. Same id = same place: a set
    keeps its position in the session (sets are ordered by id), and a restored
    old session's sets don't become the newest "Last time" (MAX(id))."""
    if row.get("id") is None:
        return False
    async with conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (row["id"],)) as cur:
        return await cur.fetchone() is None


async def _purge_old(conn, uid: int) -> None:
    await conn.execute(
        "DELETE FROM deleted_items WHERE user_id = ? "
        "AND deleted_at < datetime('now', 'localtime', ?)",
        (uid, f"-{TRASH_TTL_DAYS} days"),
    )


async def _store(conn, uid: int, kind: str, label: str, payload: dict) -> str:
    token = uuid.uuid4().hex
    await _purge_old(conn, uid)
    await conn.execute(
        "INSERT INTO deleted_items (token, user_id, kind, label, payload) VALUES (?,?,?,?,?)",
        (token, uid, kind, label, json.dumps(payload)),
    )
    return token


# ── Capture + delete ─────────────────────────────────────────────────
# Callers verify ownership/existence first; these capture the row(s), delete
# them, and return (undo_token, human_label). They do NOT commit — the caller
# commits so the delete + capture land atomically.

async def soft_delete_set(conn, uid: int, set_id: int) -> tuple[str, str]:
    row = await _row(conn, "sets", set_id, uid)
    label = (await _exercise_name(conn, row["exercise_id"]) or "Set") if row else "Set"
    await conn.execute("DELETE FROM sets WHERE id = ? AND user_id = ?", (set_id, uid))
    token = await _store(conn, uid, "set", f"{label} set", {"set": row})
    return token, f"{label} set"


async def soft_delete_cardio(conn, uid: int, log_id: int) -> tuple[str, str]:
    row = await _row(conn, "cardio_logs", log_id, uid)
    label = (await _exercise_name(conn, row["exercise_id"]) or "Cardio") if row else "Cardio"
    await conn.execute("DELETE FROM cardio_logs WHERE id = ? AND user_id = ?", (log_id, uid))
    token = await _store(conn, uid, "cardio", f"{label} session", {"cardio": row})
    return token, f"{label} session"


async def soft_delete_workout(conn, uid: int, workout_id: int) -> tuple[str, str]:
    workout = await _row(conn, "workouts", workout_id, uid)
    async with conn.execute(
        "SELECT * FROM sets WHERE workout_id = ? AND user_id = ?", (workout_id, uid)
    ) as cur:
        sets = [dict(r) for r in await cur.fetchall()]
    async with conn.execute(
        "SELECT * FROM cardio_logs WHERE workout_id = ? AND user_id = ?", (workout_id, uid)
    ) as cur:
        cardio = [dict(r) for r in await cur.fetchall()]

    # Delete children before the parent (no ON DELETE CASCADE in the schema).
    await conn.execute("DELETE FROM sets WHERE workout_id = ? AND user_id = ?", (workout_id, uid))
    await conn.execute("DELETE FROM cardio_logs WHERE workout_id = ? AND user_id = ?", (workout_id, uid))
    await conn.execute("DELETE FROM workouts WHERE id = ? AND user_id = ?", (workout_id, uid))

    n = len(sets)
    label = f"Workout ({n} set{'s' if n != 1 else ''})" if n else "Workout"
    token = await _store(conn, uid, "workout", label,
                         {"workout": workout, "sets": sets, "cardio": cardio})
    return token, label


# ── Abandoned sessions ───────────────────────────────────────────────
# Opening Sessions clears away sessions with nothing logged after an hour. One
# may only look empty: its sets are still on a phone without signal. So it goes
# to the trash like any delete, and the first set that arrives for it brings it
# back (add_set).

async def discard_empty_sessions(conn, uid: int) -> None:
    async with conn.execute(
        """SELECT * FROM workouts
           WHERE user_id = ?
             AND ended_at IS NULL
             AND NOT EXISTS (SELECT 1 FROM sets WHERE workout_id = workouts.id)
             AND NOT EXISTS (SELECT 1 FROM cardio_logs WHERE workout_id = workouts.id)
             AND started_at < datetime('now', 'localtime', '-1 hour')""",
        (uid,),
    ) as cur:
        empty = [dict(r) for r in await cur.fetchall()]
    for workout in empty:
        await conn.execute("DELETE FROM workouts WHERE id = ? AND user_id = ?", (workout["id"], uid))
        await _store(conn, uid, "empty_session", "Empty session", {"workout": workout})


async def revive_empty_session(conn, uid: int, workout_id: int) -> bool:
    """Put back a session discard_empty_sessions removed, under its own id.
    A session the user deleted themselves is another kind and stays deleted."""
    async with conn.execute(
        "SELECT token, payload FROM deleted_items WHERE user_id = ? AND kind = 'empty_session'", (uid,)
    ) as cur:
        rows = await cur.fetchall()
    for r in rows:
        workout = json.loads(r["payload"])["workout"]
        if workout["id"] != workout_id or not await _id_free(conn, "workouts", workout):
            continue
        sql, vals = _insert("workouts", workout, await _columns(conn, "workouts"), keep_id=True)
        await conn.execute(sql, vals)
        await conn.execute("DELETE FROM deleted_items WHERE token = ?", (r["token"],))
        return True
    return False


# ── Restore ──────────────────────────────────────────────────────────

async def restore(conn, uid: int, kind: str, payload: dict) -> str:
    if kind == "set":
        row = payload["set"]
        if not await _exists(conn, "workouts", row.get("workout_id"), uid):
            raise RestoreError("The workout this set belonged to is gone.")
        sql, vals = _insert("sets", row, await _columns(conn, "sets"), await _id_free(conn, "sets", row))
        await conn.execute(sql, vals)
        return "Set restored"

    if kind == "cardio":
        row = payload["cardio"]
        if row.get("workout_id") and not await _exists(conn, "workouts", row["workout_id"], uid):
            raise RestoreError("The workout this cardio belonged to is gone.")
        sql, vals = _insert("cardio_logs", row, await _columns(conn, "cardio_logs"),
                            await _id_free(conn, "cardio_logs", row))
        await conn.execute(sql, vals)
        return "Cardio session restored"

    if kind == "workout":
        workout = payload["workout"]
        sql, vals = _insert("workouts", workout, await _columns(conn, "workouts"),
                            await _id_free(conn, "workouts", workout))
        async with conn.execute(sql, vals) as cur:
            new_wid = cur.lastrowid
        set_cols = await _columns(conn, "sets")
        for s in payload.get("sets", []):
            child = {**s, "workout_id": new_wid}
            sql, vals = _insert("sets", child, set_cols, await _id_free(conn, "sets", child))
            await conn.execute(sql, vals)
        cardio_cols = await _columns(conn, "cardio_logs")
        for c in payload.get("cardio", []):
            child = {**c, "workout_id": new_wid}
            sql, vals = _insert("cardio_logs", child, cardio_cols, await _id_free(conn, "cardio_logs", child))
            await conn.execute(sql, vals)
        return "Workout restored"

    raise RestoreError("Unknown item type")
