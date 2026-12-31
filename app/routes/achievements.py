import logging
import time
from datetime import datetime

import aiosqlite
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.db import get_db
from app.routes.auth import get_current_user
from app.utils import oura_sync
from app.utils.render import render
from app.utils.streak import max_streak

router = APIRouter()

ACHIEVEMENTS = [
    # Sets
    {"id": "first_set",    "name": "First Rep",          "desc": "Log your first set",                    "icon": "zap",            "tier": "bronze", "category": "Sets"},
    {"id": "sets_100",     "name": "Centurion",           "desc": "Log 100 sets",                          "icon": "hash",           "tier": "bronze", "category": "Sets"},
    {"id": "sets_1000",    "name": "Iron Veteran",        "desc": "Log 1,000 sets",                        "icon": "layers",         "tier": "silver", "category": "Sets"},
    {"id": "sets_10000",   "name": "Legendary",           "desc": "Log 10,000 sets",                       "icon": "infinity",       "tier": "gold",   "category": "Sets"},
    # Weight Lifted
    {"id": "lift_60kg",    "name": "First Plate",         "desc": "Log a set with 60 kg+",                 "icon": "dumbbell",       "tier": "bronze", "category": "Weight lifted"},
    {"id": "lift_100kg",   "name": "Century Lift",        "desc": "Log a set with 100 kg+",                "icon": "dumbbell",       "tier": "silver", "category": "Weight lifted"},
    {"id": "lift_150kg",   "name": "Beast Mode",          "desc": "Log a set with 150 kg+",                "icon": "flame",          "tier": "silver", "category": "Weight lifted"},
    {"id": "lift_200kg",   "name": "Elite",               "desc": "Log a set with 200 kg+",                "icon": "crown",          "tier": "gold",   "category": "Weight lifted"},
    # Volume
    {"id": "vol_10k",      "name": "Volume King",         "desc": "10,000 kg in one session",              "icon": "trending-up",    "tier": "silver", "category": "Volume"},
    {"id": "vol_100k",     "name": "Hundred Tonnes",      "desc": "100,000 kg total volume lifted",        "icon": "bar-chart-2",    "tier": "silver", "category": "Volume"},
    {"id": "vol_1m",       "name": "Tonne Club",          "desc": "1,000,000 kg total volume",             "icon": "mountain",       "tier": "gold",   "category": "Volume"},
    # Workouts
    {"id": "w_1",          "name": "First Session",       "desc": "Complete your first workout",           "icon": "play",           "tier": "bronze", "category": "Workouts"},
    {"id": "w_10",         "name": "Getting Started",     "desc": "Complete 10 workouts",                  "icon": "calendar",       "tier": "bronze", "category": "Workouts"},
    {"id": "w_50",         "name": "Consistent",          "desc": "Complete 50 workouts",                  "icon": "calendar-check", "tier": "silver", "category": "Workouts"},
    {"id": "w_100",        "name": "Dedicated",           "desc": "Complete 100 workouts",                 "icon": "medal",          "tier": "gold",   "category": "Workouts"},
    {"id": "w_200",        "name": "Iron Habit",          "desc": "Complete 200 workouts",                 "icon": "award",          "tier": "gold",   "category": "Workouts"},
    {"id": "w_500",        "name": "Five Hundred",        "desc": "Complete 500 workouts",                 "icon": "gem",            "tier": "gold",   "category": "Workouts"},
    {"id": "template",     "name": "Planner",             "desc": "Save a routine",                        "icon": "layout-template","tier": "bronze", "category": "Workouts"},
    {"id": "long_session", "name": "Marathon Session",    "desc": "Complete a 2-hour workout",             "icon": "clock",          "tier": "silver", "category": "Workouts"},
    # Streaks
    {"id": "streak_3",     "name": "Three in a Row",      "desc": "3-day training streak",                 "icon": "zap",            "tier": "bronze", "category": "Streaks"},
    {"id": "streak_7",     "name": "Week Warrior",        "desc": "7-day training streak",                 "icon": "activity",       "tier": "silver", "category": "Streaks"},
    {"id": "streak_14",    "name": "Two Weeks Strong",    "desc": "14-day training streak",                "icon": "target",         "tier": "silver", "category": "Streaks"},
    {"id": "streak_30",    "name": "Iron Discipline",     "desc": "30-day training streak",                "icon": "shield",         "tier": "gold",   "category": "Streaks"},
    # Personal Records
    {"id": "prs_1",        "name": "First Record",        "desc": "Set your first personal record",        "icon": "plus-circle",    "tier": "bronze", "category": "Personal records"},
    {"id": "prs_10",       "name": "PR Machine",          "desc": "Set 10 personal records",               "icon": "trophy",         "tier": "bronze", "category": "Personal records"},
    {"id": "prs_50",       "name": "Record Breaker",      "desc": "Set 50 personal records",               "icon": "star",           "tier": "silver", "category": "Personal records"},
    {"id": "prs_100",      "name": "Century PR",          "desc": "Set 100 personal records",              "icon": "sparkles",       "tier": "gold",   "category": "Personal records"},
    # Variety
    {"id": "variety_5",    "name": "Well Rounded",        "desc": "5 different exercises in one session",  "icon": "shuffle",        "tier": "bronze", "category": "Variety"},
    {"id": "variety_7",    "name": "Variety Pack",        "desc": "7 different exercises in one session",  "icon": "shuffle",        "tier": "silver", "category": "Variety"},
    # Cardio
    {"id": "cardio",       "name": "All-Rounder",         "desc": "Log a cardio session",                  "icon": "wind",           "tier": "bronze", "category": "Cardio"},
    {"id": "cardio_10",    "name": "Cardio Habit",        "desc": "Log 10 cardio sessions",                "icon": "heart",          "tier": "bronze", "category": "Cardio"},
    {"id": "cardio_50",    "name": "Endurance Builder",   "desc": "Log 50 cardio sessions",                "icon": "wind",           "tier": "silver", "category": "Cardio"},
    {"id": "cardio_100km", "name": "Century Runner",      "desc": "Log 100 km total cardio distance",      "icon": "navigation",     "tier": "silver", "category": "Cardio"},
    # Body & Metrics
    {"id": "measurement",  "name": "Body Tracker",        "desc": "Log a body measurement",                "icon": "ruler",          "tier": "bronze", "category": "Body & metrics"},
    {"id": "bw_log_7",     "name": "Scale Watcher",       "desc": "Log bodyweight 7 times",                "icon": "scale",          "tier": "bronze", "category": "Body & metrics"},
    {"id": "bw_log_30",    "name": "Scale Devotee",       "desc": "Log bodyweight 30 times",               "icon": "scale",          "tier": "silver", "category": "Body & metrics"},
    # Journal
    {"id": "journal_7",    "name": "Mindful",             "desc": "Write 7 journal entries",               "icon": "book-open",      "tier": "bronze", "category": "Journal"},
    {"id": "journal_30",   "name": "Reflective",          "desc": "Write 30 journal entries",              "icon": "book",           "tier": "silver", "category": "Journal"},
    # Challenges
    {"id": "ch_attempted", "name": "Challenge Accepted",  "desc": "Start your first challenge",            "icon": "flag",           "tier": "bronze", "category": "Challenges"},
    {"id": "ch_75medium",  "name": "75 Medium",           "desc": "Complete a 75 Medium challenge",        "icon": "flame",          "tier": "silver", "category": "Challenges"},
    {"id": "ch_75hard",    "name": "75 Hard",             "desc": "Complete a 75 Hard challenge",          "icon": "flame",          "tier": "gold",   "category": "Challenges"},
    {"id": "ch_complete_3","name": "Three-peat",          "desc": "Complete 3 challenges total",           "icon": "award",          "tier": "gold",   "category": "Challenges"},
]

_ACH_INDEX = {a["id"]: a for a in ACHIEVEMENTS}


async def _compute_earned(conn: aiosqlite.Connection, uid: int) -> dict[str, str]:
    """Return {achievement_id: iso_datetime} for each achievement currently earned."""
    earned: dict[str, str] = {}
    now = datetime.now().isoformat(timespec="seconds")

    # Sets count
    async with conn.execute("SELECT COUNT(*) AS n FROM work_sets WHERE user_id=?", (uid,)) as c:
        n_sets = (await c.fetchone())["n"]
    if n_sets >= 1:     earned["first_set"]  = now
    if n_sets >= 100:   earned["sets_100"]   = now
    if n_sets >= 1000:  earned["sets_1000"]  = now
    if n_sets >= 10000: earned["sets_10000"] = now

    # Max weight per set. Bodyweight exercises are left out: their weight_kg is
    # the lifter's bodyweight, so push-ups at 105 kg are not a "Century Lift"
    # (as pr_utils.bw_key).
    async with conn.execute(
        "SELECT MAX(s.weight_kg) AS m FROM work_sets s JOIN exercises e ON e.id = s.exercise_id "
        "WHERE s.user_id=? AND COALESCE(e.equipment, '') != 'Bodyweight'", (uid,)
    ) as c:
        max_kg = (await c.fetchone())["m"] or 0
    if max_kg >=  60: earned["lift_60kg"]  = now
    if max_kg >= 100: earned["lift_100kg"] = now
    if max_kg >= 150: earned["lift_150kg"] = now
    if max_kg >= 200: earned["lift_200kg"] = now

    # Max session volume
    async with conn.execute(
        "SELECT MAX(v) AS m FROM (SELECT SUM(weight_kg*reps) AS v FROM work_sets WHERE user_id=? GROUP BY workout_id)",
        (uid,),
    ) as c:
        msv = (await c.fetchone())["m"] or 0
    if msv >= 10000: earned["vol_10k"] = now

    # Total volume
    async with conn.execute("SELECT SUM(weight_kg*reps) AS v FROM work_sets WHERE user_id=?", (uid,)) as c:
        total_vol = (await c.fetchone())["v"] or 0
    if total_vol >=   100_000: earned["vol_100k"] = now
    if total_vol >= 1_000_000: earned["vol_1m"]   = now

    # Finished workouts
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM workouts WHERE user_id=? AND ended_at IS NOT NULL", (uid,)
    ) as c:
        n_w = (await c.fetchone())["n"]
    if n_w >=   1: earned["w_1"]   = now
    if n_w >=  10: earned["w_10"]  = now
    if n_w >=  50: earned["w_50"]  = now
    if n_w >= 100: earned["w_100"] = now
    if n_w >= 200: earned["w_200"] = now
    if n_w >= 500: earned["w_500"] = now

    # Max streak — mirrors dashboard UNION (workouts + cardio both count)
    async with conn.execute(
        """
        SELECT DISTINCT day FROM (
            SELECT DATE(started_at) AS day FROM workouts WHERE user_id=?
            UNION
            SELECT logged_date AS day FROM cardio_logs WHERE user_id=?
        ) ORDER BY day DESC
        """,
        (uid, uid),
    ) as c:
        all_days = [r["day"] for r in await c.fetchall()]
    ms = max_streak(all_days)
    if ms >=  3: earned["streak_3"]  = now
    if ms >=  7: earned["streak_7"]  = now
    if ms >= 14: earned["streak_14"] = now
    if ms >= 30: earned["streak_30"] = now

    # PR count via window function
    async with conn.execute(
        """
        WITH sm AS (
            SELECT s.exercise_id, DATE(w.started_at) AS d, MAX(s.weight_kg) AS mk
            FROM work_sets s JOIN workouts w ON w.id=s.workout_id
            JOIN exercises e ON e.id = s.exercise_id
            WHERE s.user_id=? AND COALESCE(e.equipment, '') != 'Bodyweight'  -- weight is bodyweight
            GROUP BY s.exercise_id, DATE(w.started_at)
        ), rm AS (
            SELECT *, MAX(mk) OVER (PARTITION BY exercise_id ORDER BY d
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS pm FROM sm
        )
        SELECT COUNT(*) AS n FROM rm WHERE mk > COALESCE(pm, -1)
        """,
        (uid,),
    ) as c:
        n_prs = (await c.fetchone())["n"]
    if n_prs >=   1: earned["prs_1"]   = now
    if n_prs >=  10: earned["prs_10"]  = now
    if n_prs >=  50: earned["prs_50"]  = now
    if n_prs >= 100: earned["prs_100"] = now

    # 7 exercises in one session
    async with conn.execute(
        """
        SELECT MAX(cnt) AS m FROM (
            SELECT workout_id, COUNT(DISTINCT exercise_id) AS cnt
            FROM work_sets WHERE user_id=? GROUP BY workout_id
        )
        """,
        (uid,),
    ) as c:
        max_ex = (await c.fetchone())["m"] or 0
    if max_ex >= 5: earned["variety_5"] = now
    if max_ex >= 7: earned["variety_7"] = now

    # A saved routine (workout_templates: what templates were before 2026-12-31)
    async with conn.execute(
        "SELECT (SELECT COUNT(*) FROM routines WHERE user_id=:u)"
        "     + (SELECT COUNT(*) FROM workout_templates WHERE user_id=:u) AS n", {"u": uid}
    ) as c:
        if (await c.fetchone())["n"] >= 1: earned["template"] = now

    # Cardio
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM cardio_logs WHERE user_id=?", (uid,)
    ) as c:
        n_cardio = (await c.fetchone())["n"]
    if n_cardio >=  1: earned["cardio"]    = now
    if n_cardio >= 10: earned["cardio_10"] = now
    if n_cardio >= 50: earned["cardio_50"] = now

    async with conn.execute(
        "SELECT COALESCE(SUM(distance_km), 0) AS d FROM cardio_logs WHERE user_id=?", (uid,)
    ) as c:
        total_cardio_km = (await c.fetchone())["d"] or 0
    if total_cardio_km >= 100: earned["cardio_100km"] = now

    # Journal entries
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM daily_logs WHERE user_id=?", (uid,)
    ) as c:
        n_journal = (await c.fetchone())["n"]
    if n_journal >=  7: earned["journal_7"]  = now
    if n_journal >= 30: earned["journal_30"] = now

    # Body measurements
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM body_measurements WHERE user_id=?", (uid,)
    ) as c:
        if (await c.fetchone())["n"] >= 1: earned["measurement"] = now

    # Bodyweight logged
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM body_metrics WHERE user_id=?", (uid,)
    ) as c:
        n_bw = (await c.fetchone())["n"]
    if n_bw >=  7: earned["bw_log_7"]  = now
    if n_bw >= 30: earned["bw_log_30"] = now

    # 2-hour session
    async with conn.execute(
        """
        SELECT MAX(ROUND((JULIANDAY(ended_at)-JULIANDAY(started_at))*1440)) AS m
        FROM workouts WHERE user_id=? AND ended_at IS NOT NULL
        """,
        (uid,),
    ) as c:
        max_dur = (await c.fetchone())["m"] or 0
    if max_dur >= 120: earned["long_session"] = now

    # Challenges
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM challenge_attempts WHERE user_id=?", (uid,)
    ) as c:
        if (await c.fetchone())["n"] >= 1: earned["ch_attempted"] = now

    async with conn.execute(
        "SELECT COUNT(*) AS n FROM challenge_attempts WHERE user_id=? AND status='completed'", (uid,)
    ) as c:
        n_ch_completed = (await c.fetchone())["n"]
    if n_ch_completed >= 3: earned["ch_complete_3"] = now

    async with conn.execute(
        "SELECT DISTINCT template_key FROM challenge_attempts WHERE user_id=? AND status='completed'", (uid,)
    ) as c:
        completed = {r["template_key"] for r in await c.fetchall()}
    if "75_medium" in completed: earned["ch_75medium"] = now
    if "75_hard" in completed:   earned["ch_75hard"] = now

    return earned


# Daylight: an achievement is earned, so every tier wears the record amber
# (base.html --pr / --pr-dim). Gold gets the solid amber badge; bronze and
# silver the amber tint. (icon colour, badge background, badge border)
_MAX_TOASTS = 2

_TIER_COLORS = {
    "bronze": ("var(--pr)",      "var(--pr-dim)", "var(--pr)"),
    "silver": ("var(--pr)",      "var(--pr-dim)", "var(--pr)"),
    "gold":   ("var(--surface)", "var(--pr)",     "var(--pr)"),
}


_last_sync: dict[int, float] = {}
_SYNC_EVERY_S = 30


async def _sync_earned(conn: aiosqlite.Connection, uid: int) -> dict[str, str]:
    """Save any newly earned achievements (unseen, so they toast) and return
    {achievement_id: unlocked_at} for everything stored."""
    _last_sync[uid] = time.monotonic()
    earned_now = await _compute_earned(conn, uid)
    async with conn.execute(
        "SELECT achievement_id, unlocked_at FROM user_achievements WHERE user_id=?", (uid,)
    ) as c:
        stored = {r["achievement_id"]: r["unlocked_at"] for r in await c.fetchall()}
    newly = {aid: ts for aid, ts in earned_now.items() if aid not in stored}
    for aid, ts in newly.items():
        try:
            await conn.execute(
                "INSERT OR IGNORE INTO user_achievements(user_id, achievement_id, unlocked_at) VALUES (?,?,?)",
                (uid, aid, ts),
            )
        except aiosqlite.Error as exc:
            logging.warning("achievement insert failed user=%s aid=%s: %s", uid, aid, exc)
    if newly:
        await conn.commit()
        stored.update(newly)
    return stored


@router.get("/achievements/unseen", response_class=HTMLResponse)
async def achievements_unseen(
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    # Every page polls here once on load: also the moment to start a background
    # Oura sync when the last one is stale (never blocks; no-op when not connected).
    from app.routes import oura as oura_routes      # late import: avoids a cycle at startup
    await oura_sync.maybe_sync(conn, oura_routes.http_client(), uid)
    # Unlocks used to be saved only by GET /achievements, so a toast appeared
    # only after the user went to look. Every page polls here, so check for new
    # ones too (at most every 30 s per user: it is ~15 queries on a Pi).
    if time.monotonic() - _last_sync.get(uid, 0) >= _SYNC_EVERY_S:
        await _sync_earned(conn, uid)
    async with conn.execute(
        "SELECT achievement_id FROM user_achievements WHERE user_id=? AND seen=0", (uid,)
    ) as c:
        unseen_ids = [r["achievement_id"] for r in await c.fetchall()]

    if not unseen_ids:
        return HTMLResponse("")

    await conn.execute(
        "UPDATE user_achievements SET seen=1 WHERE user_id=? AND seen=0", (uid,)
    )
    await conn.commit()

    # At most two toasts, best tier first; the rest fold into one "+N more"
    # card. Eight at once (a first visit, an import) used to fill the screen.
    _tier_rank = {"gold": 0, "silver": 1, "bronze": 2}
    unlocked = sorted((_ACH_INDEX[a] for a in unseen_ids if a in _ACH_INDEX),
                      key=lambda a: _tier_rank.get(a["tier"], 3))
    shown, rest = unlocked[:_MAX_TOASTS], len(unlocked) - _MAX_TOASTS

    cards = []
    for i, ach in enumerate(shown):
        color, bg, border = _TIER_COLORS.get(ach["tier"], _TIER_COLORS["bronze"])
        delay = i * 0.2
        cards.append(
            f'<div class="ach-toast" style="border:1px solid var(--pr);animation-delay:{delay}s;">'
            f'<div style="font-size:var(--t-label);'
            f'color:var(--pr);margin-bottom:0.4rem;font-weight:700;">Achievement unlocked</div>'
            f'<div style="display:flex;align-items:center;gap:0.65rem;">'
            f'<div style="width:36px;height:36px;border-radius:50%;background:{bg};'
            f'border:1.5px solid {border};display:flex;align-items:center;justify-content:center;flex-shrink:0;">'
            f'<i data-lucide="{ach["icon"]}" style="width:18px;height:18px;color:{color};"></i>'
            f'</div>'
            f'<div>'
            f'<div style="font-family:var(--f-display);font-size:var(--t-body);font-weight:700;color:var(--text);">{ach["name"]}</div>'
            f'<div style="font-size:var(--t-label);color:var(--muted);margin-top:0.1rem;">{ach["desc"]}</div>'
            f'</div></div></div>'
        )
    if rest > 0:
        cards.append(
            f'<a href="/achievements" class="ach-toast ach-toast-more" '
            f'style="animation-delay:{len(shown) * 0.2}s;">'
            f'+{rest} more achievement{"s" if rest != 1 else ""} unlocked</a>'
        )

    if not cards:
        return HTMLResponse("")

    return HTMLResponse('<div id="ach-toast-rack" role="status">' + "".join(cards) + "</div>")


@router.get("/achievements", response_class=HTMLResponse)
async def achievements_page(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]
    stored = await _sync_earned(conn, uid)

    # Build display list
    achievements = []
    for ach in ACHIEVEMENTS:
        unlocked_at = stored.get(ach["id"])
        achievements.append({**ach, "unlocked": bool(unlocked_at), "unlocked_at": unlocked_at})

    unlocked_count = sum(1 for a in achievements if a["unlocked"])

    # Group by category (preserves list order; each category first appears in list order)
    cat_map: dict[str, list] = {}
    for a in achievements:
        cat_map.setdefault(a["category"], []).append(a)
    categories = [{"name": k, "achievements": v} for k, v in cat_map.items()]

    return render(
        request,
        "achievements",
        {
            "achievements": achievements,
            "categories": categories,
            "unlocked_count": unlocked_count,
            "total_count": len(ACHIEVEMENTS),
            "user": dict(current_user),
        },
    )
