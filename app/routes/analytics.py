import json
import aiosqlite
from datetime import date as _date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.db import get_db
from app.routes.auth import get_current_user
from app.utils import oura_sync
from app.utils.pr_utils import fetch_prs, stalled_lifts
from app.utils.heatmap import generate_heatmap_svg, heatmap_start
from app.utils.render import render

router = APIRouter()


def _time_ago(iso_date: str | None) -> tuple[str, int | None]:
    if not iso_date:
        return "—", None
    days = (_date.today() - _date.fromisoformat(iso_date)).days
    if days == 0:
        label = "today"
    elif days == 1:
        label = "yesterday"
    elif days < 7:
        label = f"{days}d ago"
    elif days < 30:
        label = f"{days // 7}w ago"
    elif days < 365:
        label = f"{days // 30}mo ago"
    else:
        label = f"{days // 365}y ago"
    return label, days


# Weeks are keyed by their Monday ("2026-12-28"), in SQL by
# DATE(x, 'weekday 0', '-6 days'). A year-week number ("%Y-%W") split the week
# spanning New Year in two, and its "week 00" days never reached the chart.


def _week_label(monday: str) -> str:
    try:
        return datetime.strptime(monday, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
    except ValueError:
        return monday


def _week_start(monday: str) -> str:
    return monday


@router.get("/analytics", response_class=HTMLResponse)
async def analytics(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]

    # ── Records (PR table + percentiles) ─────────────────────────────
    records = await fetch_prs(conn, uid)
    for r in records:
        r["time_ago"], r["days_ago"] = _time_ago(r["pr_date"])

    async with conn.execute(
        # Latest by date, as Home and Body metrics: a back-filled old entry
        # typed today must not become "your bodyweight".
        "SELECT weight_kg FROM body_metrics WHERE user_id=? "
        "ORDER BY COALESCE(entry_date, DATE(recorded_at)) DESC, recorded_at DESC LIMIT 1",
        (uid,),
    ) as c:
        bw_row = await c.fetchone()
    bodyweight_kg = float(bw_row["weight_kg"]) if bw_row else None

    # 12-week e1RM trend per exercise (sparklines)
    async with conn.execute(
        """
        SELECT s.exercise_id,
               DATE(w.started_at, 'weekday 0', '-6 days') AS week,
               ROUND(MAX(e1rm(s.weight_kg, s.reps)), 1) AS e1rm
        FROM work_sets s
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-83 days')
        GROUP BY s.exercise_id, week
        ORDER BY s.exercise_id, week
        """,
        (uid,),
    ) as cur:
        _trend_rows = await cur.fetchall()

    trend_by_ex: dict[int, list] = {}
    for row in _trend_rows:
        trend_by_ex.setdefault(row["exercise_id"], []).append(row["e1rm"])
    trend_json = json.dumps({str(k): v for k, v in trend_by_ex.items()})

    # Plateau marker for PR table rows
    async with conn.execute(
        """
        SELECT s.exercise_id
        FROM work_sets s
        JOIN workouts w ON w.id = s.workout_id AND w.ended_at IS NOT NULL
        JOIN exercises e ON e.id = s.exercise_id
        WHERE s.user_id = ?
          AND COALESCE(e.equipment, '') != 'Bodyweight'   -- as stalled_lifts()
        GROUP BY s.exercise_id
        HAVING COUNT(DISTINCT DATE(w.started_at)) >= 4
           AND MAX(CASE WHEN DATE(w.started_at) >= DATE('now','localtime','-21 days')
                        THEN e1rm(s.weight_kg, s.reps) END)
             <= MAX(CASE WHEN DATE(w.started_at) < DATE('now','localtime','-21 days')
                        THEN e1rm(s.weight_kg, s.reps) END) * 1.02
        """,
        (uid,),
    ) as cur:
        stalled_ids = {row["exercise_id"] for row in await cur.fetchall()}

    for r in records:
        r["stalled"] = r["id"] in stalled_ids

    # ── Volume trend (12 weeks) ───────────────────────────────────────
    async with conn.execute(
        """
        SELECT DATE(w.started_at, 'weekday 0', '-6 days') AS week,
               COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
        FROM workouts w
        LEFT JOIN work_sets s ON s.workout_id = w.id AND s.user_id = ?
        WHERE w.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-83 days')
        GROUP BY week ORDER BY week ASC
        """,
        (uid, uid),
    ) as cur:
        weekly_rows = [dict(r) for r in await cur.fetchall()]

    async with conn.execute(
        """
        SELECT DATE(w.started_at, 'weekday 0', '-6 days') AS week,
               COUNT(c.id) AS cardio_count
        FROM cardio_logs c
        JOIN workouts w ON w.id = c.workout_id
        WHERE c.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-83 days')
        GROUP BY week
        """,
        (uid,),
    ) as cur:
        _cardio = {r["week"]: r["cardio_count"] for r in await cur.fetchall()}

    today = _date.today()
    monday = today - timedelta(days=today.weekday())
    all_weeks = [
        (monday - timedelta(weeks=i)).isoformat()
        for i in range(11, -1, -1)
    ]
    _actual = {r["week"]: r["volume"] for r in weekly_rows}
    weekly_json = json.dumps([
        {
            "label": _week_label(w),
            "volume": _actual.get(w, 0),
            "week_start": _week_start(w),
            "cardio": _cardio.get(w, 0),
        }
        for w in all_weeks
    ])

    # ── Oura recovery (12 weeks, same Monday keys) ────────────────────
    recovery_weeks = await oura_sync.weekly_recovery(conn, uid, all_weeks)
    recovery_json = json.dumps([{**w, "label": _week_label(w["week_start"])} for w in recovery_weeks]) if recovery_weeks else None

    # ── Muscle recovery ───────────────────────────────────────────────
    async with conn.execute(
        """
        SELECT em.muscle,
               MAX(DATE(w.started_at)) AS last_date,
               CAST(julianday('now','localtime') -
                    julianday(MAX(DATE(w.started_at))) AS INTEGER) AS days_ago
        FROM work_sets s
        JOIN workouts w  ON w.id  = s.workout_id
        JOIN exercise_muscles em ON em.exercise_id = s.exercise_id AND em.is_primary = 1
        WHERE s.user_id = ?
        GROUP BY em.muscle
        ORDER BY days_ago ASC
        """,
        (uid,),
    ) as cur:
        muscle_recovery = [dict(r) for r in await cur.fetchall()]

    # ── Stalled exercises (dedicated section) ────────────────────────
    stalled = await stalled_lifts(conn, uid, limit=8)

    # ── Muscle heatmap ────────────────────────────────────────────────
    async with conn.execute(
        """
        SELECT em.muscle, SUM(s.weight_kg * s.reps) AS volume
        FROM work_sets s
        JOIN workouts w ON w.id = s.workout_id AND w.user_id = ?
        JOIN exercise_muscles em ON em.exercise_id = s.exercise_id AND em.is_primary = 1
        WHERE s.user_id = ?
        GROUP BY em.muscle
        """,
        (uid, uid),
    ) as cur:
        muscle_volumes = [dict(r) for r in await cur.fetchall()]
    muscle_data_json = json.dumps(
        {m["muscle"]: round(m["volume"] or 0, 1) for m in muscle_volumes}
    )

    # Activity heatmap (moved here from Home in the 2026-10-31 redesign).
    hs = heatmap_start().isoformat()
    async with conn.execute(
        """SELECT DISTINCT day FROM (
               SELECT DATE(started_at) AS day FROM workouts WHERE user_id = ? AND DATE(started_at) >= ?
               UNION SELECT logged_date AS day FROM cardio_logs WHERE user_id = ? AND logged_date >= ?
           ) ORDER BY day""",
        (uid, hs, uid, hs),
    ) as cur:
        heatmap_dates = [r["day"] for r in await cur.fetchall()]

    return render(
        request,
        "analytics",
        {
            "heatmap_svg": generate_heatmap_svg(heatmap_dates),
            "heatmap_svg_phone": generate_heatmap_svg(heatmap_dates, weeks=26),
            "active_days": len(heatmap_dates),
            "records": records,
            "bodyweight_kg": bodyweight_kg,
            "trend_json": trend_json,
            "weekly_json": weekly_json,
            "weekly_rows": weekly_rows,
            "has_cardio": any(_cardio.values()),
            "recovery_json": recovery_json,
            "muscle_recovery": muscle_recovery,
            "stalled": stalled,
            "muscle_data_json": muscle_data_json,
            "user": dict(current_user),
        },
    )
