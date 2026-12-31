from datetime import timedelta

import aiosqlite
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.db import get_db
from app.routes.auth import get_current_user
from app.utils import home_story, oura, oura_sync, weekly_recap
from app.utils import challenges as ch
from app.utils.charts import generate_progress_plot
from app.utils.render import render

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]

    async with conn.execute(
        """
        SELECT w.id, w.started_at, COUNT(s.id) AS set_count,
               CAST(ROUND((JULIANDAY('now','localtime') - JULIANDAY(w.started_at)) * 1440) AS INTEGER) AS elapsed_min
        FROM workouts w
        LEFT JOIN work_sets s ON s.workout_id = w.id AND s.user_id = ?
        WHERE w.user_id = ? AND w.ended_at IS NULL
        GROUP BY w.id
        ORDER BY w.started_at DESC
        LIMIT 1
        """,
        (uid, uid),
    ) as cur:
        active_workout = await cur.fetchone()
        active_workout = dict(active_workout) if active_workout else None

    async with conn.execute(
        "SELECT weekly_goal_sessions FROM user_settings WHERE user_id = ?", (uid,)
    ) as cur:
        _gs = await cur.fetchone()
    weekly_goal = _gs["weekly_goal_sessions"] if _gs else None

    # Opening Home ends a challenge whose run is over, so Achievements counts it.
    today = ch.today_local()
    async with conn.execute(
        "SELECT * FROM challenge_attempts WHERE user_id=? AND status='active'", (uid,)
    ) as cur:
        attempts = [dict(r) for r in await cur.fetchall()]
    if attempts:
        train = await ch.training_dates(conn, uid)
        for row in attempts:
            await ch.evaluate_attempt(conn, row, today, train)

    # Today's daily log — used for dashboard nudge
    today_iso = today.isoformat()
    async with conn.execute(
        "SELECT id FROM daily_logs WHERE user_id=? AND log_date=?", (uid, today_iso)
    ) as cur:
        today_log_filled = (await cur.fetchone()) is not None

    # The redesign's three blocks: the strength story, the next plan day, this week.
    story = await home_story.strength_story(conn, uid, today)
    story_plot = (generate_progress_plot(story["points"], story["target"], story["eta"], width=590, height=230)
                  if story else "")
    story_plot_phone = (generate_progress_plot(story["points"], story["target"], story["eta"], width=340, height=150)
                        if story else "")
    up_next = await home_story.next_up(conn, uid)
    monday = today - timedelta(days=today.weekday())
    async with conn.execute(
        "SELECT DISTINCT DATE(started_at) AS d FROM workouts WHERE user_id=? AND DATE(started_at) BETWEEN ? AND ?",
        (uid, monday.isoformat(), (monday + timedelta(days=6)).isoformat()),
    ) as cur:
        trained = {r["d"] for r in await cur.fetchall()}
    week_days = [
        {"letter": "MTWTFSS"[i], "date": d.isoformat(), "done": d.isoformat() in trained, "today": d == today,
         "name": d.strftime("%A")}
        for i, d in enumerate(monday + timedelta(days=k) for k in range(7))
    ]

    return render(
        request,
        "dashboard",
        {
            "story": story,
            "story_plot": story_plot,
            "story_plot_phone": story_plot_phone,
            "up_next": up_next,
            "week_days": week_days,
            "today_label": today.strftime("%a %-d %b"),
            "today_log_filled": today_log_filled,
            "active_workout": active_workout,
            "oura": await _oura_card(conn, uid),
            "recap": await weekly_recap.last_week_recap(conn, uid),
            "weekly_goal": weekly_goal,
            "user": dict(current_user),
        },
    )


async def _oura_card(conn, uid: int) -> dict | None:
    """Home's recovery card: today's Oura day (or why there isn't one). None
    when Oura is off or this user hasn't connected a ring."""
    if not oura.is_configured():
        return None
    status = await oura_sync.connection(conn, uid)
    if not status:
        return None
    return {"needs_reconnect": bool(status["needs_reconnect"]), "day": await oura_sync.today_for(conn, uid)}
