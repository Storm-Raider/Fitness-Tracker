"""
Training-profile builder extracted from app/routes/coach.py.

build_profile() is used by the AI coach route to summarise the user's recent
training history into a compact dict for the LLM prompt.  Lives here so it
can be imported by other routes (e.g. /plan) without pulling in the full coach
router.
"""

import json
import time

import aiosqlite

from app.utils import oura_sync
from app.utils.pr_utils import stalled_lifts

# 30-minute TTL cache keyed by uid. Invalidated automatically on expiry.
# Plan generation and the chat always build fresh; the cache only serves the Plan
# page, and finishing or deleting a workout drops it (invalidate_profile()).
_PROFILE_CACHE: dict[int, tuple[dict, float]] = {}
_PROFILE_TTL = 1800.0

# Informal ways athletes flag pain/injury in a free-text note or journal entry.
# Deliberately excludes bare "sore" — normal DOMS from training is routinely
# described that way and would false-positive on nearly every logged set.
_PAIN_KEYWORDS = (
    "pain", "hurt", "injur", "twinge", "strain", "sprain", "tweak",
    "numb", "pinch", "popped", "pulled",
)


def invalidate_profile(uid: int) -> None:
    _PROFILE_CACHE.pop(uid, None)


def _has_pain_flag(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in _PAIN_KEYWORDS)


has_pain_words = _has_pain_flag   # public name for callers outside this module (the coach chat)


async def build_profile(conn: aiosqlite.Connection, uid: int, *, fresh: bool = False) -> dict:
    """Summarise the user's recent training for the coach prompt.

    Cached for _PROFILE_TTL by default (the Plan page). Plan generation and the
    chat pass fresh=True: they must see a workout logged a minute ago, and a
    build is cheap (~2 ms at 442 sets, ~170 ms at 20k). A fresh build also
    refreshes the cache."""
    _cached = _PROFILE_CACHE.get(uid)
    if not fresh and _cached and (time.monotonic() - _cached[1]) < _PROFILE_TTL:
        return _cached[0]

    # Frequency / span (finished workouts only).
    async with conn.execute(
        """
        SELECT COUNT(*) AS n,
               MIN(DATE(started_at)) AS first_day,
               MAX(DATE(started_at)) AS last_day
        FROM workouts
        WHERE user_id = ? AND ended_at IS NOT NULL
        """,
        (uid,),
    ) as cur:
        freq = dict(await cur.fetchone())

    # Most-trained movements over the last 90 days.
    async with conn.execute(
        """
        SELECT e.name, e.category, COUNT(*) AS sets
        FROM work_sets s
        JOIN exercises e ON e.id = s.exercise_id
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-90 days')
        GROUP BY e.id
        ORDER BY sets DESC
        LIMIT 15
        """,
        (uid,),
    ) as cur:
        top_exercises = [dict(r) for r in await cur.fetchall()]

    # Set count per primary muscle (coverage signal) over 90 days.
    async with conn.execute(
        """
        SELECT em.muscle, COUNT(*) AS sets
        FROM work_sets s
        JOIN exercise_muscles em ON em.exercise_id = s.exercise_id AND em.is_primary = 1
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-90 days')
        GROUP BY em.muscle
        ORDER BY sets DESC
        """,
        (uid,),
    ) as cur:
        muscle_sets = {r["muscle"]: r["sets"] for r in await cur.fetchall()}

    # Top estimated 1RMs (Epley) for loaded lifts. Bodyweight-equipment
    # exercises are excluded — this app stores weight_kg = bodyweight +
    # added weight for those (see workouts.py), so applying the Epley
    # formula to them produces a fictional "1RM" from bodyweight alone.
    async with conn.execute(
        """
        SELECT e.name, MAX(ROUND(e1rm(s.weight_kg, s.reps), 1)) AS e1rm
        FROM work_sets s
        JOIN exercises e ON e.id = s.exercise_id
        WHERE s.user_id = ? AND s.weight_kg > 0
          AND COALESCE(e.equipment, '') != 'Bodyweight'
        GROUP BY s.exercise_id
        ORDER BY e1rm DESC
        LIMIT 8
        """,
        (uid,),
    ) as cur:
        top_lifts = [dict(r) for r in await cur.fetchall()]

    # Per-exercise signals for programming (app/utils/coach_program.py), last 90 days:
    # how much the athlete trains each movement (ranks the candidates), their CURRENT best
    # e1RM (sets the loads; an all-time peak from months ago would overshoot) and every
    # equipment type they use. Bodyweight lifts get no e1RM, as in top_lifts.
    async with conn.execute(
        """
        SELECT e.name, COALESCE(e.equipment, 'Other') AS equipment, COUNT(*) AS sets,
               MAX(CASE WHEN s.weight_kg > 0 AND COALESCE(e.equipment, '') != 'Bodyweight'
                        THEN ROUND(e1rm(s.weight_kg, s.reps), 1) END) AS e1rm,
               MAX(COALESCE(s.added_weight_kg, 0)) AS max_added
        FROM work_sets s
        JOIN exercises e ON e.id = s.exercise_id
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-90 days')
        GROUP BY e.id
        """,
        (uid,),
    ) as cur:
        per_exercise = [dict(r) for r in await cur.fetchall()]
    sets_by_exercise = {r["name"].lower(): r["sets"] for r in per_exercise}
    recent_e1rm = {r["name"].lower(): r["e1rm"] for r in per_exercise if r["e1rm"]}
    equipment_used = sorted({r["equipment"] for r in per_exercise})
    # Bodyweight lifts the athlete adds load to (weighted dips/pull-ups): only these may
    # take a heavy main/secondary slot in the coach's skeleton.
    loaded_bodyweight = sorted(r["name"].lower() for r in per_exercise
                               if r["equipment"] == "Bodyweight" and (r["max_added"] or 0) > 0)

    # Sessions per week estimate.
    sessions_per_week = None
    if freq["n"] and freq["first_day"] and freq["last_day"]:
        async with conn.execute(
            "SELECT MAX(1, (JULIANDAY(?) - JULIANDAY(?)) / 7.0) AS weeks",
            (freq["last_day"], freq["first_day"]),
        ) as cur:
            weeks = (await cur.fetchone())["weeks"] or 1
        sessions_per_week = round(freq["n"] / weeks, 1)

    # Average weekly sets per muscle over the 90-day window (≈13 weeks).
    avg_weekly_sets = {m: round(n / 13.0, 1) for m, n in muscle_sets.items()}

    # Genuinely undertrained: muscles with < 50% of the peak muscle's weekly
    # volume, plus canonical muscles never touched in the 90-day window.
    _ALL_MUSCLES = {"Abs", "Back", "Biceps", "Chest", "Forearms", "Legs", "Shoulders", "Triceps"}
    if avg_weekly_sets:
        _peak = max(avg_weekly_sets.values())
        undertrained = sorted(
            {m for m, v in avg_weekly_sets.items() if _peak > 0 and v < _peak * 0.5}
            | (_ALL_MUSCLES - set(avg_weekly_sets))
        )
    else:
        undertrained = []

    # Most-used equipment types (top 3) — tells the coach what the athlete
    # actually has access to and prefers.
    async with conn.execute(
        """
        SELECT COALESCE(e.equipment, 'Other') AS equipment, COUNT(*) AS n
        FROM work_sets s
        JOIN exercises e ON e.id = s.exercise_id
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ?
          AND DATE(w.started_at) >= DATE('now','localtime','-90 days')
        GROUP BY equipment
        ORDER BY n DESC
        LIMIT 3
        """,
        (uid,),
    ) as cur:
        preferred_equipment = [r["equipment"] for r in await cur.fetchall()]

    # Muscle recovery state — days since each primary muscle was last trained.
    async with conn.execute(
        """
        SELECT em.muscle,
               CAST(julianday('now','localtime') -
                    julianday(MAX(DATE(w.started_at))) AS INTEGER) AS days_ago
        FROM work_sets s
        JOIN workouts w ON w.id = s.workout_id
        JOIN exercise_muscles em ON em.exercise_id = s.exercise_id AND em.is_primary = 1
        WHERE s.user_id = ?
        GROUP BY em.muscle
        """,
        (uid,),
    ) as cur:
        _recovery_rows = await cur.fetchall()

    muscle_recovery = {
        r["muscle"]: (
            "fatigued" if r["days_ago"] <= 1 else
            "recovering" if r["days_ago"] <= 3 else
            "fresh"
        )
        for r in _recovery_rows
    }

    # Stalled exercises (shared definition with the analytics page).
    stalled = [r["name"] for r in await stalled_lifts(conn, uid, limit=6)]

    # Average session duration — guides the model on how many exercises to include.
    async with conn.execute(
        """
        SELECT AVG((julianday(ended_at) - julianday(started_at)) * 1440) AS avg_min
        FROM workouts
        WHERE user_id = ? AND ended_at IS NOT NULL
          AND (julianday(ended_at) - julianday(started_at)) BETWEEN 0.01 AND 0.25
          AND DATE(started_at) >= DATE('now','localtime','-90 days')
        """,
        (uid,),
    ) as cur:
        dur_row = await cur.fetchone()
    avg_session_minutes = round(dur_row["avg_min"]) if dur_row and dur_row["avg_min"] else None

    # Most recent bodyweight — for BW exercise load notation.
    async with conn.execute(
        """
        SELECT weight_kg FROM body_metrics
        WHERE user_id = ? AND weight_kg > 0
        ORDER BY recorded_at DESC LIMIT 1
        """,
        (uid,),
    ) as cur:
        bw_row = await cur.fetchone()
    bodyweight_kg = bw_row["weight_kg"] if bw_row else None

    # User-set strength targets — plan should progress toward these.
    async with conn.execute(
        """
        SELECT e.name, eg.target_kg, eg.target_date
        FROM exercise_goals eg
        JOIN exercises e ON e.id = eg.exercise_id
        WHERE eg.user_id = ?
        ORDER BY eg.target_kg DESC
        LIMIT 6
        """,
        (uid,),
    ) as cur:
        exercise_goals = [dict(r) for r in await cur.fetchall()]

    # Feedback on the most recent coach plan — informs next generation's intensity.
    async with conn.execute(
        """
        SELECT feedback FROM coach_plans
        WHERE user_id = ? AND feedback IS NOT NULL
        ORDER BY created_at DESC LIMIT 1
        """,
        (uid,),
    ) as cur:
        fb_row = await cur.fetchone()
    last_plan_feedback = fb_row["feedback"] if fb_row else None

    # Was the last saved plan lighter for recovery? The next one says whether the
    # athlete bounced back. Drafts don't count: nobody trained on them.
    async with conn.execute(
        """
        SELECT plan_json, created_at FROM coach_plans
        WHERE user_id = ? AND (status IS NULL OR status = 'saved')
        ORDER BY created_at DESC, id DESC LIMIT 1
        """,
        (uid,),
    ) as cur:
        lp_row = await cur.fetchone()
    last_plan_trim = None
    if lp_row:
        try:
            trim = (json.loads(lp_row["plan_json"] or "{}") or {}).get("recovery_trim")
        except (ValueError, TypeError, AttributeError):
            trim = None
        if isinstance(trim, dict) and isinstance(trim.get("reasons"), list) and trim["reasons"]:
            last_plan_trim = {"reasons": [str(r) for r in trim["reasons"]],
                              "readiness_7d": trim.get("readiness_7d"),
                              "date": str(lp_row["created_at"])[:10]}

    # Recent per-set comments — the athlete's own in-the-moment notes (form
    # cues, how a lift felt, pain). Previously never read by the coach at all.
    # Warm-ups included: pain often shows there first.
    async with conn.execute(
        """
        SELECT e.name, s.notes,
               CAST(julianday('now','localtime') -
                    julianday(DATE(w.started_at)) AS INTEGER) AS days_ago
        FROM sets s
        JOIN exercises e ON e.id = s.exercise_id
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ? AND s.notes IS NOT NULL AND TRIM(s.notes) != ''
          AND DATE(w.started_at) >= DATE('now','localtime','-30 days')
        ORDER BY w.started_at DESC
        LIMIT 10
        """,
        (uid,),
    ) as cur:
        recent_set_notes = [dict(r) for r in await cur.fetchall()]

    # RPE trend (last 14 days) per exercise with at least 2 rated sets —
    # autoregulation signal the coach previously ignored entirely.
    async with conn.execute(
        """
        SELECT e.name, ROUND(AVG(s.rpe), 1) AS avg_rpe, COUNT(*) AS n
        FROM work_sets s
        JOIN exercises e ON e.id = s.exercise_id
        JOIN workouts w ON w.id = s.workout_id
        WHERE s.user_id = ? AND s.rpe IS NOT NULL
          AND DATE(w.started_at) >= DATE('now','localtime','-14 days')
        GROUP BY s.exercise_id
        HAVING COUNT(*) >= 2
        ORDER BY avg_rpe DESC
        """,
        (uid,),
    ) as cur:
        rpe_rows = [dict(r) for r in await cur.fetchall()]
    high_effort_lifts = [r for r in rpe_rows if r["avg_rpe"] >= 8.5][:5]
    low_effort_lifts = [r for r in rpe_rows if r["avg_rpe"] <= 5.5][:5]

    # Journal (daily_logs) wellness signal — energy, motivation, sleep, and
    # free-text notes the athlete wrote about how they're actually doing.
    async with conn.execute(
        """
        SELECT log_date, energy, motivation, sleep_hrs, notes
        FROM daily_logs
        WHERE user_id = ? AND log_date >= DATE('now','localtime','-14 days')
        ORDER BY log_date DESC
        """,
        (uid,),
    ) as cur:
        journal_rows = [dict(r) for r in await cur.fetchall()]

    sleep_vals = [r["sleep_hrs"] for r in journal_rows if r["sleep_hrs"]]
    recent_journal_notes = [
        {"date": r["log_date"], "note": r["notes"]}
        for r in journal_rows if r["notes"] and r["notes"].strip()
    ][:5]
    wellness = {
        "avg_sleep_hrs": round(sum(sleep_vals) / len(sleep_vals), 1) if sleep_vals else None,
        "low_energy_days": sum(1 for r in journal_rows if r["energy"] == "low"),
        "low_motivation_days": sum(1 for r in journal_rows if r["motivation"] == "low"),
        "recent_notes": recent_journal_notes,
    }

    # Pain/injury flags — scanned from the two comment sources above (set
    # notes + journal notes). Surfaced separately and prominently in the
    # prompt since this is a safety constraint, not just personalization.
    injury_flags: list[dict] = []
    for n in recent_set_notes:
        if _has_pain_flag(n["notes"]):
            injury_flags.append({"text": n["notes"].strip(), "exercise": n["name"], "days_ago": n["days_ago"]})
    for n in recent_journal_notes:
        if _has_pain_flag(n["note"]):
            injury_flags.append({"text": n["note"].strip(), "exercise": None, "days_ago": None})
    injury_flags = injury_flags[:5]

    # Oura recovery (readiness, sleep, HRV and resting HR trends), None without a ring.
    recovery = await oura_sync.recovery_for(conn, uid)

    profile = {
        "total_workouts": freq["n"],
        "first_day": freq["first_day"],
        "last_day": freq["last_day"],
        "sessions_per_week": sessions_per_week,
        "avg_session_minutes": avg_session_minutes,
        "top_exercises": top_exercises,
        "muscle_sets": muscle_sets,
        "avg_weekly_sets": avg_weekly_sets,
        "undertrained": undertrained,
        "preferred_equipment": preferred_equipment,
        "top_lifts": top_lifts,
        "bodyweight_kg": bodyweight_kg,
        "exercise_goals": exercise_goals,
        "muscle_recovery": muscle_recovery,
        "stalled": stalled,
        "last_plan_feedback": last_plan_feedback,
        "last_plan_trim": last_plan_trim,
        "recent_set_notes": recent_set_notes,
        "high_effort_lifts": high_effort_lifts,
        "low_effort_lifts": low_effort_lifts,
        "wellness": wellness,
        "recovery": recovery,
        "injury_flags": injury_flags,
        "sets_by_exercise": sets_by_exercise,
        "recent_e1rm": recent_e1rm,
        "loaded_bodyweight": loaded_bodyweight,
        "equipment_used": equipment_used,
    }
    _PROFILE_CACHE[uid] = (profile, time.monotonic())
    return profile
