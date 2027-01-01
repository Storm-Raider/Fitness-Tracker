import logging
import os
from datetime import datetime

import aiosqlite
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.db import get_db, write_tx
from app.routes.auth import get_current_user
from app.utils import trash
from app.utils.db_utils import require_owns
from app.utils.render import render, templates
from app.utils.training_profile import invalidate_profile


def _undo_response(token: str, label: str, status_code: int = 200) -> Response:
    """Empty-body response carrying undo metadata in headers, so HTMX swaps
    still work and JS/HTMX delete handlers can surface an undo toast."""
    from urllib.parse import quote
    return Response(
        status_code=status_code,
        headers={"X-Undo-Token": token, "X-Undo-Label": quote(label)},
    )

logger = logging.getLogger(__name__)
router = APIRouter()

_http_client: httpx.AsyncClient | None = None


def set_http_client(client: httpx.AsyncClient) -> None:
    global _http_client
    _http_client = client


def get_http_client() -> httpx.AsyncClient | None:
    return _http_client


async def _fire_webhook(
    client: httpx.AsyncClient,
    url: str,
    payload: dict,
) -> None:
    try:
        resp = await client.post(url, json=payload, timeout=5.0)
        logger.info("Webhook delivered: %s %d", url, resp.status_code)
    except Exception as exc:
        logger.warning("Webhook failed (%s): %s", url, exc)


class WorkoutIn(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)
    routine_id: int | None = None     # the routine it follows
    repeat_of: int | None = None      # the session it repeats
    ask_if_open: bool = False         # answer 409 instead when another session is open


class WorkoutPatch(BaseModel):        # only the fields sent are changed
    notes: str | None = Field(default=None, max_length=2000)
    routine_id: int | None = None


class SetIn(BaseModel):
    exercise_id: int = Field(gt=0)
    reps: int = Field(ge=1, le=999)
    weight_kg: float = Field(ge=0.0, le=1000.0)  # effective load (bodyweight + added for BW sets)
    added_weight_kg: float | None = Field(default=None, ge=0.0, le=500.0)  # NULL = normal weighted set
    duration_seconds: int | None = Field(default=None, ge=1, le=7200)  # set = a timed hold (plank)
    notes: str | None = Field(default=None, max_length=500)
    rpe: int | None = Field(default=None, ge=1, le=10)
    # The phone's own id for the set, the same on every resend (set_queue.js).
    client_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    is_warmup: bool = False   # kept in the session, left out of volume, records and suggestions


class SessionCardioIn(BaseModel):
    exercise_id: int = Field(gt=0)
    duration_minutes: float = Field(gt=0, le=1440)
    distance_km: float | None = Field(default=None, ge=0, le=10_000)
    notes: str | None = Field(default=None, max_length=500)


class SetPatch(BaseModel):
    reps: int = Field(ge=1, le=999)
    weight_kg: float = Field(ge=0.0, le=1000.0)
    notes: str | None = Field(default=None, max_length=500)
    rpe: int | None = Field(default=None, ge=1, le=10)
    is_warmup: bool | None = None   # not sent = as it was


@router.get("/workouts")
async def list_workouts(
    request: Request,
    q: str | None = None,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]

    # Cleanup ghost sessions: unfinished workouts with nothing logged (no sets,
    # no cardio) older than 1 hour, recoverable if its sets are still on a phone
    # (trash.revive_empty_session). Cardio counts: cardio_logs references the
    # workout without a cascade, so deleting it would fail the whole page.
    async with write_tx(conn):
        await trash.discard_empty_sessions(conn, uid)

    search = q.strip() if q else ""
    like = f"%{search}%" if search else None

    async with conn.execute(
        """
        SELECT w.id, w.started_at, w.ended_at, w.notes,
               COUNT(s.id) AS set_count,
               COUNT(DISTINCT s.exercise_id) AS exercise_count,
               COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume_kg,
               CASE WHEN w.ended_at IS NOT NULL
                    THEN CAST(ROUND((JULIANDAY(w.ended_at) - JULIANDAY(w.started_at)) * 1440) AS INTEGER)
                    ELSE NULL END AS duration_min,
               CASE WHEN w.ended_at IS NULL
                    THEN CAST(ROUND((JULIANDAY('now','localtime') - JULIANDAY(w.started_at)) * 1440) AS INTEGER)
                    ELSE NULL END AS elapsed_min,
               (SELECT GROUP_CONCAT(ep.name, ', ')
                FROM (SELECT DISTINCT e.name
                      FROM sets ep_s
                      JOIN exercises e ON e.id = ep_s.exercise_id
                      WHERE ep_s.workout_id = w.id
                      ORDER BY ep_s.id LIMIT 3) ep
               ) AS exercise_preview
        FROM workouts w
        LEFT JOIN work_sets s ON s.workout_id = w.id AND s.user_id = ?
        WHERE w.user_id = ?
          AND (? IS NULL
               OR DATE(w.started_at) LIKE ?
               OR LOWER(COALESCE(w.notes, '')) LIKE LOWER(?)
               OR EXISTS (
                   SELECT 1 FROM sets sq
                   JOIN exercises eq ON eq.id = sq.exercise_id
                   WHERE sq.workout_id = w.id
                     AND LOWER(eq.name) LIKE LOWER(?)
               ))
        GROUP BY w.id
        HAVING w.ended_at IS NULL
            OR EXISTS (SELECT 1 FROM sets a WHERE a.workout_id = w.id)         -- warm-ups included
            OR EXISTS (SELECT 1 FROM cardio_logs c WHERE c.workout_id = w.id)  -- a cardio-only session
        ORDER BY w.started_at DESC
        """,
        (uid, uid, like, like, like, like),
    ) as cur:
        workouts = [dict(r) for r in await cur.fetchall()]

    active_workout = next((w for w in workouts if w["ended_at"] is None), None)
    if active_workout is None and search:
        # A search can filter the live session out of the list; it is still
        # live, so the page keeps its Resume card and the start-anyway warning.
        async with conn.execute(
            """SELECT w.id, w.started_at, w.ended_at, w.notes,
                      (SELECT COUNT(*) FROM work_sets s WHERE s.workout_id = w.id) AS set_count,
                      CAST(ROUND((JULIANDAY('now','localtime') - JULIANDAY(w.started_at)) * 1440) AS INTEGER) AS elapsed_min
               FROM workouts w WHERE w.user_id = ? AND w.ended_at IS NULL
               ORDER BY w.started_at DESC LIMIT 1""",
            (uid,),
        ) as cur:
            row = await cur.fetchone()
        active_workout = dict(row) if row else None
    return render(request, "workout_list", {
        "workouts": workouts,
        "weeks": _group_by_week([w for w in workouts if w["ended_at"]]),
        "active_workout": active_workout,
        "user": dict(current_user),
        "q": search,
    })


def _group_by_week(done: list[dict]) -> list[dict]:
    """Finished sessions in Monday-to-Sunday weeks, newest first, each with its
    label ("This week", "Last week", "Oct 19 – 25") and totals for the header."""
    from datetime import date, timedelta
    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    weeks: dict = {}
    for w in done:
        d = date.fromisoformat(w["started_at"][:10])
        monday = d - timedelta(days=d.weekday())
        wk = weeks.setdefault(monday, {"monday": monday, "sessions": [], "volume_kg": 0.0})
        wk["sessions"].append(w)
        wk["volume_kg"] += w.get("volume_kg") or 0
    out = []
    for monday in sorted(weeks, reverse=True):
        wk = weeks[monday]
        sunday = monday + timedelta(days=6)
        if monday == this_monday:
            label = "This week"
        elif monday == this_monday - timedelta(days=7):
            label = "Last week"
        elif monday.month == sunday.month:
            label = f"{monday.strftime('%b')} {monday.day} – {sunday.day}"
        else:
            label = f"{monday.strftime('%b')} {monday.day} – {sunday.strftime('%b')} {sunday.day}"
        out.append({"label": label, "sessions": wk["sessions"], "volume_kg": wk["volume_kg"]})
    return out


async def _require_routine(conn: aiosqlite.Connection, routine_id: int, uid: int) -> None:
    async with conn.execute(
        "SELECT 1 FROM routines WHERE id = ? AND (user_id = ? OR user_id IS NULL)", (routine_id, uid)
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="This routine no longer exists.")


@router.post("/workouts", status_code=201)
async def create_workout(
    body: WorkoutIn,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    if body.routine_id is not None:
        await _require_routine(conn, body.routine_id, uid)
    if body.repeat_of is not None:
        await require_owns(conn, "workouts", body.repeat_of, uid)
    if body.ask_if_open:
        # One left empty for over an hour isn't a session in progress (see list_workouts).
        async with write_tx(conn):
            await trash.discard_empty_sessions(conn, uid)
        async with conn.execute("SELECT 1 FROM workouts WHERE user_id = ? AND ended_at IS NULL", (uid,)) as cur:
            if await cur.fetchone():
                raise HTTPException(status_code=409, detail="You have a session in progress.")
    async with conn.execute(
        "INSERT INTO workouts(notes, user_id, routine_id, repeat_of) VALUES (?, ?, ?, ?)",
        (body.notes, uid, body.routine_id, body.repeat_of),
    ) as cur:
        workout_id = cur.lastrowid
    await conn.commit()
    return JSONResponse({"id": workout_id}, status_code=201)


@router.get("/workouts/{workout_id}")
async def get_workout(
    workout_id: int,
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    async with conn.execute(
        "SELECT id, started_at, ended_at, notes, routine_id, repeat_of FROM workouts WHERE id = ? AND user_id = ?",
        (workout_id, current_user["id"]),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Workout not found")

    async with conn.execute(
        """
        SELECT s.id, s.exercise_id, e.name AS exercise_name, s.reps, s.weight_kg,
               s.added_weight_kg, s.duration_seconds, s.notes, s.rpe, s.client_id, s.is_warmup
        FROM sets s
        JOIN exercises e ON e.id = s.exercise_id
        WHERE s.workout_id = ? AND s.user_id = ?
        ORDER BY s.id
        """,
        (workout_id, current_user["id"]),
    ) as cur:
        sets = [dict(r) for r in await cur.fetchall()]

    async with conn.execute(
        """
        SELECT cl.id, cl.exercise_id, e.name AS exercise_name,
               cl.duration_minutes, cl.distance_km, cl.notes
        FROM cardio_logs cl
        JOIN exercises e ON e.id = cl.exercise_id
        WHERE cl.workout_id = ? AND cl.user_id = ?
        ORDER BY cl.id
        """,
        (workout_id, current_user["id"]),
    ) as cur:
        cardio_logs = [dict(r) for r in await cur.fetchall()]

    session_volume = sum(s["weight_kg"] * s["reps"] for s in sets if not s["is_warmup"])
    is_finished = row["ended_at"] is not None
    duration_min = None
    if is_finished:
        started = datetime.fromisoformat(row["started_at"])
        ended = datetime.fromisoformat(row["ended_at"])
        duration_min = round((ended - started).total_seconds() / 60)

    # ?routine= and ?repeat= are how sessions were opened before the session kept them.
    def _from_url(name: str) -> int | None:
        value = request.query_params.get(name, "")
        return int(value) if value.isdecimal() else None
    routine_id = row["routine_id"] or _from_url("routine")
    repeat_id = row["repeat_of"] or _from_url("repeat")

    planned_exercises = []
    if routine_id and not repeat_id and not is_finished:   # a repeat's plan is what was done then
        async with conn.execute(
            """
            SELECT e.id, e.name
            FROM routine_exercises re
            JOIN routines r ON r.id = re.routine_id
            JOIN exercises e ON e.id = re.exercise_id
            WHERE re.routine_id = ? AND (r.user_id = ? OR r.user_id IS NULL)
            ORDER BY re.order_idx
            """,
            (routine_id, current_user["id"]),
        ) as cur:
            planned_exercises = [dict(r) for r in await cur.fetchall()]

    # Form info enrichment (generated nightly by scripts/enrich_workouts.py)
    enrichment = None
    if is_finished:
        import json as _json
        async with conn.execute(
            "SELECT form_info FROM workout_enrichments WHERE workout_id = ?",
            (workout_id,),
        ) as cur:
            enc_row = await cur.fetchone()
        if enc_row:
            try:
                enrichment = _json.loads(enc_row["form_info"])
            except Exception:
                enrichment = None

    # Latest bodyweight (for bodyweight-exercise volume). None → the form prompts.
    async with conn.execute(
        "SELECT weight_kg FROM body_metrics WHERE user_id = ? "
        "ORDER BY COALESCE(entry_date, DATE(recorded_at)) DESC, recorded_at DESC LIMIT 1",
        (current_user["id"],),
    ) as cur:
        _bw = await cur.fetchone()
    latest_bodyweight = _bw["weight_kg"] if _bw else None

    started_at_ms = int(datetime.fromisoformat(row["started_at"]).timestamp() * 1000)

    return templates.TemplateResponse(request, "workout_form.html", {
        "workout": dict(row),
        "sets": sets,
        "work_set_count": sum(1 for s in sets if not s["is_warmup"]),
        "cardio_logs": cardio_logs,
        "session_volume": session_volume,
        "user": dict(current_user),
        "is_finished": is_finished,
        "duration_min": duration_min,
        "planned_exercises": planned_exercises,
        "routine_id": routine_id,
        "repeat_id": repeat_id,
        "enrichment": enrichment,
        "latest_bodyweight": latest_bodyweight,
        "started_at_ms": started_at_ms,
        # Oura readiness for the line under the header before the first set
        # (live sessions only; None when Oura is off, not connected or not synced today).
        "oura_today": await _oura_today(conn, current_user["id"]) if not is_finished else None,
    })


@router.patch("/workouts/{workout_id}", status_code=204)
async def patch_workout(
    workout_id: int,
    body: WorkoutPatch,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    await require_owns(conn, "workouts", workout_id, current_user["id"])
    if body.routine_id is not None:
        await _require_routine(conn, body.routine_id, current_user["id"])
    for field in body.model_fields_set:
        await conn.execute(f"UPDATE workouts SET {field} = ? WHERE id = ?", (getattr(body, field), workout_id))
    await conn.commit()


@router.post("/workouts/{workout_id}/sets", status_code=201)
async def add_set(
    workout_id: int,
    body: SetIn,
    background_tasks: BackgroundTasks,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]

    async with conn.execute(
        "SELECT id FROM exercises WHERE id = ?", (body.exercise_id,)
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="Exercise not found")

    try:
        await require_owns(conn, "workouts", workout_id, uid)
    except HTTPException:
        # Logged without signal, and the session was cleared away as empty meanwhile.
        async with write_tx(conn):
            revived = await trash.revive_empty_session(conn, uid, workout_id)
        if not revived:
            raise HTTPException(status_code=404, detail="Session not found")

    # PR detection + INSERT in one transaction, so two sets logged at once
    # can't both read the same prior max.
    async with write_tx(conn):
        # A resend: the set arrived before but its answer never reached the phone.
        # It keeps its row, takes the numbers the phone has now (they may have been
        # fixed since), and is left out of the "prior best" it is compared with.
        resent_id = None
        if body.client_id is not None:
            async with conn.execute(
                "SELECT id FROM sets WHERE user_id = ? AND client_id = ?",
                (uid, body.client_id),
            ) as cur:
                _sent = await cur.fetchone()
            resent_id = _sent["id"] if _sent else None

        async with conn.execute(
            "SELECT MAX(weight_kg) AS max_kg FROM work_sets WHERE exercise_id = ? AND user_id = ? "
            "AND id IS NOT ?",
            (body.exercise_id, uid, resent_id),
        ) as cur:
            prior_row = await cur.fetchone()
        # "is not None": a prior best of 0 kg is a best, not "no sets yet"
        # (else every 0 kg set after the first read as a new record).
        prior_max = prior_row["max_kg"] if prior_row and prior_row["max_kg"] is not None else None

        # A bodyweight set (added_weight_kg set) is a record by its added load,
        # then reps; its weight_kg is the lifter's bodyweight (pr_utils.bw_key).
        prior_bw_best = None
        if body.added_weight_kg is not None and body.duration_seconds is None:
            async with conn.execute(
                "SELECT MAX(COALESCE(added_weight_kg, 0) * 10000 + reps) AS k FROM work_sets "
                "WHERE exercise_id = ? AND user_id = ? AND added_weight_kg IS NOT NULL "
                "AND duration_seconds IS NULL AND id IS NOT ?",
                (body.exercise_id, uid, resent_id),
            ) as cur:
                _k = await cur.fetchone()
            prior_bw_best = _k["k"] if _k else None

        # A timed hold stores reps=0 so it's excluded from the kg-volume sum
        # (weight × reps); its progression metric is duration, not volume.
        is_time = body.duration_seconds is not None
        reps_to_store = 0 if is_time else body.reps

        if resent_id is not None:
            set_id = resent_id
            await conn.execute(
                "UPDATE sets SET reps = ?, weight_kg = ?, notes = ?, rpe = ?, is_warmup = ? "
                "WHERE id = ? AND user_id = ?",
                (reps_to_store, body.weight_kg, body.notes, body.rpe, body.is_warmup, set_id, uid),
            )
        else:
            async with conn.execute(
                "INSERT INTO sets(workout_id, exercise_id, reps, weight_kg, added_weight_kg, "
                "duration_seconds, notes, rpe, user_id, client_id, is_warmup) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (workout_id, body.exercise_id, reps_to_store, body.weight_kg, body.added_weight_kg,
                 body.duration_seconds, body.notes, body.rpe, uid, body.client_id, body.is_warmup),
            ) as cur:
                set_id = cur.lastrowid

    # No weight-PR for timed holds — their progression is duration, not load —
    # and none for a warm-up.
    if body.is_warmup:
        is_pr = False
    elif body.added_weight_kg is not None and not is_time:
        is_pr = prior_bw_best is None or body.added_weight_kg * 10000 + body.reps > prior_bw_best
    else:
        is_pr = (not is_time) and (prior_max is None or body.weight_kg > prior_max)
    current_pr = body.weight_kg if is_pr else prior_max

    webhook_url = os.environ.get("WEBHOOK_URL", "").strip()
    if is_pr and resent_id is None and webhook_url and _http_client is not None:
        async with conn.execute(
            "SELECT name FROM exercises WHERE id = ?", (body.exercise_id,)
        ) as cur:
            ex_row = await cur.fetchone()
        payload = {
            "event": "pr_achieved",
            "user_id": uid,
            "username": current_user["username"],
            "exercise_name": ex_row["name"] if ex_row else str(body.exercise_id),
            "weight_kg": body.weight_kg,
            "previous_pr_kg": prior_max,
            "workout_id": workout_id,
            "timestamp": datetime.now().isoformat(),
        }
        background_tasks.add_task(_fire_webhook, _http_client, webhook_url, payload)

    return JSONResponse(
        {"id": set_id, "is_pr": is_pr, "current_pr": current_pr,
         "added_weight_kg": body.added_weight_kg,
         "duration_seconds": body.duration_seconds}, status_code=201
    )


@router.post("/workouts/{workout_id}/finish")
async def finish_workout(
    workout_id: int,
    background_tasks: BackgroundTasks,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    async with conn.execute(
        "SELECT id, started_at, ended_at FROM workouts WHERE id = ? AND user_id = ?",
        (workout_id, uid),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Workout not found")

    just_ended = not row["ended_at"]
    if just_ended:
        await conn.execute(
            "UPDATE workouts SET ended_at = datetime('now','localtime') WHERE id = ?",
            (workout_id,),
        )
        await conn.commit()
        invalidate_profile(uid)   # the profile counts finished workouts

    async with conn.execute(
        "SELECT started_at, ended_at FROM workouts WHERE id = ?", (workout_id,)
    ) as cur:
        w = dict(await cur.fetchone())

    async with conn.execute(
        """
        SELECT COUNT(*)                          AS set_count,
               COALESCE(SUM(weight_kg * reps),0) AS volume_kg
        FROM work_sets WHERE workout_id = ? AND user_id = ?
        """,
        (workout_id, uid),
    ) as cur:
        stats = dict(await cur.fetchone())

    started = datetime.fromisoformat(w["started_at"])
    ended   = datetime.fromisoformat(w["ended_at"])
    duration_minutes = round((ended - started).total_seconds() / 60, 1)

    summary = {
        "workout_id":       workout_id,
        "duration_minutes": duration_minutes,
        "set_count":        stats["set_count"],
        "volume_kg":        round(stats["volume_kg"], 1),
        "timestamp":        w["ended_at"],
    }

    webhook_url = os.environ.get("WEBHOOK_URL", "").strip()
    if just_ended and webhook_url and _http_client is not None:
        background_tasks.add_task(
            _fire_webhook, _http_client, webhook_url,
            {"event": "session_complete", "user_id": uid, "username": current_user["username"], **summary},
        )

    return JSONResponse(summary)


@router.get("/api/workouts/{workout_id}/exercises")
async def get_workout_exercise_order(
    workout_id: int,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    await require_owns(conn, "workouts", workout_id, uid)
    async with conn.execute(
        """
        SELECT s.exercise_id AS id, e.name, MIN(s.id) AS first_id
        FROM sets s
        JOIN exercises e ON e.id = s.exercise_id
        WHERE s.workout_id = ? AND s.user_id = ?
        GROUP BY s.exercise_id
        ORDER BY first_id
        """,
        (workout_id, uid),
    ) as cur:
        exercises = [{"id": r["id"], "name": r["name"]} for r in await cur.fetchall()]
    return JSONResponse(exercises)


@router.delete("/workouts/{workout_id}", status_code=200)
async def delete_workout(
    workout_id: int,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    await require_owns(conn, "workouts", workout_id, uid)
    token, label = await trash.soft_delete_workout(conn, uid, workout_id)
    await conn.commit()
    invalidate_profile(uid)
    return _undo_response(token, label)


@router.post("/workouts/{workout_id}/cardio", status_code=201)
async def add_session_cardio(
    workout_id: int,
    body: SessionCardioIn,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    await require_owns(conn, "workouts", workout_id, uid)
    async with conn.execute(
        "SELECT id FROM exercises WHERE id = ? AND category = 'Cardio'", (body.exercise_id,)
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=400, detail="Invalid cardio exercise")
    async with conn.execute(
        """INSERT INTO cardio_logs(user_id, exercise_id, workout_id, logged_date, duration_minutes, distance_km, notes)
           VALUES (?, ?, ?, date('now','localtime'), ?, ?, ?)""",
        (uid, body.exercise_id, workout_id, body.duration_minutes, body.distance_km, body.notes),
    ) as cur:
        log_id = cur.lastrowid
    await conn.commit()
    return JSONResponse({"id": log_id}, status_code=201)


@router.delete("/workouts/{workout_id}/cardio/{log_id}", status_code=200)
async def delete_session_cardio(
    workout_id: int,
    log_id: int,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    async with conn.execute(
        "SELECT id FROM cardio_logs WHERE id = ? AND workout_id = ? AND user_id = ?",
        (log_id, workout_id, uid),
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="Cardio entry not found")
    token, label = await trash.soft_delete_cardio(conn, uid, log_id)
    await conn.commit()
    return _undo_response(token, label)


@router.patch("/workouts/{workout_id}/sets/{set_id}")
async def patch_set(
    workout_id: int,
    set_id: int,
    body: SetPatch,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    async with conn.execute(
        "SELECT id, reps, weight_kg, added_weight_kg, duration_seconds, is_warmup FROM sets "
        "WHERE id = ? AND workout_id = ? AND user_id = ?",
        (set_id, workout_id, uid),
    ) as cur:
        existing = await cur.fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Set not found")
    reps, weight_kg = body.reps, body.weight_kg
    if existing["duration_seconds"] is not None or existing["added_weight_kg"] is not None:
        # A hold (reps 0, out of volume) or a bodyweight set (weight_kg is
        # bodyweight + load) keeps its numbers: only RPE and the note change.
        # Overwriting them turned a plank into 80 kg x 1 of volume.
        reps, weight_kg = existing["reps"], existing["weight_kg"]
    is_warmup = bool(existing["is_warmup"]) if body.is_warmup is None else body.is_warmup
    await conn.execute(
        "UPDATE sets SET reps = ?, weight_kg = ?, notes = ?, rpe = ?, is_warmup = ? "
        "WHERE id = ? AND user_id = ?",
        (reps, weight_kg, body.notes, body.rpe, is_warmup, set_id, uid),
    )
    await conn.commit()
    return JSONResponse({
        "id": set_id, "reps": reps, "weight_kg": weight_kg,
        "notes": body.notes, "rpe": body.rpe, "is_warmup": is_warmup,
    })


@router.delete("/workouts/{workout_id}/sets/by-client/{client_id}", status_code=204)
async def delete_unconfirmed_set(
    workout_id: int,
    client_id: str,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """A set removed on the phone before the server confirmed it. The phone can't
    tell whether it had arrived, so "not here" is a success too."""
    uid = current_user["id"]
    async with write_tx(conn):
        async with conn.execute(
            "SELECT id FROM sets WHERE user_id = ? AND client_id = ? AND workout_id = ?",
            (uid, client_id, workout_id),
        ) as cur:
            row = await cur.fetchone()
        if row:
            await trash.soft_delete_set(conn, uid, row["id"])
    return Response(status_code=204)


@router.delete("/workouts/{workout_id}/sets/{set_id}", status_code=200)
async def delete_set(
    workout_id: int,
    set_id: int,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    async with conn.execute(
        "SELECT id FROM sets WHERE id = ? AND workout_id = ? AND user_id = ?",
        (set_id, workout_id, uid),
    ) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="Set not found")

    # soft_delete_set scopes the DELETE by user_id, closing the IDOR window
    token, label = await trash.soft_delete_set(conn, uid, set_id)
    await conn.commit()
    return _undo_response(token, label)


async def _oura_today(conn, uid: int) -> dict | None:
    from app.utils import oura, oura_sync
    if not oura.is_configured() or not await oura_sync.connection(conn, uid):
        return None
    d = await oura_sync.today_for(conn, uid)
    return d if d and d["is_today"] and d["readiness_score"] is not None else None
