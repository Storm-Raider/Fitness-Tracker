"""Strength goals: "100 kg bench by 1 June", and what to aim for today.

A goal is a weight to lift once, with an optional date. Today's aim is one top set,
a small step up from the best set of the last session. The step is the smallest one
that keeps up with the date; behind schedule it grows, but never past what one rep
or one plate adds, so a date set too close can't ask for a jump. Deterministic, no
model call. Strength is the Epley e1RM used everywhere else (pr_utils.epley).

The aim holds back when the last session says so: the same set again after a Max
effort or a "Not yet", lighter after three weeks off, none after a pain note.
Bodyweight and timed exercises have no weight goal."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

import aiosqlite

from app.utils.coach_program import is_timed
from app.utils.home_story import MIN_SESSIONS, WINDOW_DAYS, _fit, _when
from app.utils.pr_utils import epley
from app.utils.progression import _snoozed, load_step
from app.utils.training_profile import has_pain_words

LOOKBACK_DAYS = 120       # older than this, there is nothing current to build on
RECENT_DAYS = 28          # "strength now" is the best of the four weeks up to the last session
LAYOFF_DAYS = 21
MAX_GAIN = 1.035          # a rep adds at most 3.2%, a plate on a barbell about as much
_MAX_RPE = 10
_LBS = 2.2046             # the factor the pages convert with
_TOL = 0.05               # kg: a weight typed in lbs comes back a hair off


def _e(weight: float, reps: int) -> float:
    return epley(weight, min(reps, 12))      # the estimate doesn't hold past 12 reps


def _reps_band(reps) -> tuple[int, int] | None:
    """'5-8' -> (5, 8); None for a time, AMRAP or anything past 12 reps."""
    if not reps or is_timed(str(reps)):
        return None
    nums = [int(n) for n in re.findall(r"\d+", str(reps))]
    if not nums or not 1 <= min(nums) <= 12:
        return None
    return min(nums), min(max(nums), 12)


def pick_step(weight: float, reps: int, gain: float, step: float,
              band: tuple[int, int] | None, goal: float) -> tuple[float, int]:
    """The next top set after weight x reps. `gain` is how much e1RM the date asks for
    by now, as a fraction (0 = no hurry: the smallest step up). All in one unit."""
    base = _e(weight, reps)
    lo, hi = band or (max(1, reps - 2), reps + 1)
    if lo <= reps <= hi:
        weights = [weight, weight + step]
    else:                                    # another rep range: any weight that fits it
        n = int(base / step) + 2
        weights = [i * step for i in range(1, n)]
    options = [(_e(w, r), w, r) for w in weights if w <= goal + _TOL for r in range(lo, hi + 1)]
    better = [o for o in options if o[0] > base + 0.01]
    if not better:
        return weight, reps
    fits = [o for o in better if o[0] <= base * MAX_GAIN] or [min(better)]
    want = base * (1 + gain)
    _, w, r = min(fits, key=lambda o: (abs(o[0] - want), abs(o[1] - weight)))
    return w, r


def _aim(sessions: list[dict], goal: dict, snoozed: bool, today: date) -> dict:
    """{"kind", "why", "kg": [weight, reps], "lbs": [weight, reps]}; kinds "start" and
    "pain" carry no set."""
    if not sessions:
        return {"kind": "start", "why": "Log it once and Zenkai picks your next set."}
    last = sessions[-1]
    if last["pain"]:
        return {"kind": "pain", "why": "No target today: you noted pain last time."}
    kg, reps = last["top"]
    target = goal["target_kg"]
    away = (today - last["day"]).days
    step_kg = load_step(goal["name"], goal["equipment"] or "")

    def both(fn) -> dict:
        """fn(weight, step, goal) worked out in each unit, so the plates exist in both."""
        w, r = fn(kg, step_kg, target)
        lw, lr = fn(round(kg * _LBS, 1), step_kg * 2, round(target * _LBS, 1))
        return {"kg": [round(w, 2), r], "lbs": [round(lw, 1), lr]}

    if away > LAYOFF_DAYS:
        return {"kind": "ease", "why": f"Lighter to ease back in after {away // 7} weeks off.",
                **both(lambda w, s, g: (max(s, int(w * 0.9 / s) * s) if w > s else w, reps))}
    strength = max(s["best"] for s in sessions if (last["day"] - s["day"]).days <= RECENT_DAYS)
    if last["max"]:
        return {"kind": "repeat", "why": "Same as last time, which was a Max effort.",
                **both(lambda w, s, g: (w, reps))}
    if snoozed:
        return {"kind": "repeat", "why": "Same as last time: you chose Not yet for this lift.",
                **both(lambda w, s, g: (w, reps))}
    if strength >= _e(target, 1):
        return {"kind": "try", "why": "Your recent sets say you're ready to try your goal.",
                **both(lambda w, s, g: (g, 1))}
    gain = 0.0
    if goal["days_left"] and goal["days_left"] > 0:
        # Even gains from the last session to the date; this is today's share of them.
        span = (goal["day"] - last["day"]).days
        need = _e(target, 1) / _e(kg, reps) - 1
        gain = max(0.0, need * max(1, away) / span)
    return {"kind": "step", "why": None,
            **both(lambda w, s, g: pick_step(w, reps, gain, s, goal["band"], g))}


def _pace(sessions: list[dict], goal: dict, today: date) -> dict:
    """What the date takes and what the last 12 weeks gave, in kg of e1RM a week."""
    out = {"need_week": None, "gain_week": None, "eta_label": None, "on_time": None}
    pts = [s for s in sessions if (today - s["day"]).days <= WINDOW_DAYS]
    if not pts:
        return out
    now, target = max(s["best"] for s in pts[-2:]), _e(goal["target_kg"], 1)
    if goal["days_left"] and goal["days_left"] > 0 and target > now:
        out["need_week"] = round((target - now) / max(1.0, goal["days_left"] / 7), 1)
    if len(pts) < MIN_SESSIONS or (pts[-1]["day"] - pts[0]["day"]).days < 14:
        return out
    x0 = pts[0]["day"]
    a, b = _fit([((s["day"] - x0).days, s["best"]) for s in pts])
    out["gain_week"] = round(b * 7, 1)
    if out["gain_week"] > 0 and target > now:
        days = max(1, round((target - (a + b * (today - x0).days)) / b))
        if days <= 730:
            eta = today + timedelta(days=days)
            out["eta_label"] = _when(eta) + (f" {eta.year}" if eta.year != today.year else "")
            if goal["day"]:
                out["on_time"] = eta <= goal["day"]
    return out


async def _bands(conn: aiosqlite.Connection, uid: int, ids: list[int]) -> dict[int, tuple[int, int]]:
    """The rep range the user's newest plan routine gives each exercise."""
    marks = ",".join("?" * len(ids))
    out: dict[int, tuple[int, int]] = {}
    async with conn.execute(
        f"""SELECT re.exercise_id, re.target_json FROM routine_exercises re
            JOIN routines r ON r.id = re.routine_id
            WHERE r.user_id = ? AND re.target_json IS NOT NULL AND re.exercise_id IN ({marks})
            ORDER BY r.id""",
        (uid, *ids),
    ) as cur:
        for r in await cur.fetchall():
            try:
                band = _reps_band(json.loads(r["target_json"]).get("reps"))
            except (ValueError, TypeError, AttributeError):
                band = None
            if band:
                out[r["exercise_id"]] = band
    return out


async def goals(conn: aiosqlite.Connection, uid: int, exercise_id: int | None = None,
                exclude_workout: int | None = None, today: date | None = None) -> dict[int, dict]:
    """The user's goals by exercise id: target, date, whether it is reached, today's aim
    and the pace. exclude_workout is the session on screen, whose own sets must not move
    the aim."""
    today = today or date.today()
    async with conn.execute(
        """SELECT g.exercise_id, g.target_kg, g.target_date, e.name, e.equipment,
                  (SELECT MAX(s.weight_kg) FROM work_sets s
                   WHERE s.exercise_id = g.exercise_id AND s.user_id = g.user_id AND s.reps > 0
                     AND (:skip IS NULL OR s.workout_id != :skip)) AS best_kg
           FROM exercise_goals g JOIN exercises e ON e.id = g.exercise_id
           WHERE g.user_id = :uid AND (:ex IS NULL OR g.exercise_id = :ex)
             AND COALESCE(e.equipment, '') != 'Bodyweight' AND COALESCE(e.log_type, 'reps') != 'time'""",
        {"uid": uid, "ex": exercise_id, "skip": exclude_workout},
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]
    if not rows:
        return {}
    ids = [r["exercise_id"] for r in rows]
    marks = ",".join("?" * len(ids))
    # Warm-ups are read for their pain notes only (as in progression._last_two).
    async with conn.execute(
        f"""SELECT s.exercise_id, s.workout_id, s.weight_kg, s.reps, s.rpe, s.notes, s.is_warmup,
                   DATE(w.started_at) AS day
            FROM sets s JOIN workouts w ON w.id = s.workout_id
            WHERE s.user_id = ? AND DATE(w.started_at) >= ? AND s.exercise_id IN ({marks})
              AND (? IS NULL OR s.workout_id != ?)
            ORDER BY w.started_at, w.id, s.id""",
        (uid, (today - timedelta(days=LOOKBACK_DAYS)).isoformat(), *ids, exclude_workout, exclude_workout),
    ) as cur:
        set_rows = await cur.fetchall()
    history: dict[int, dict[int, dict]] = {i: {} for i in ids}
    for s in set_rows:
        d = history[s["exercise_id"]].setdefault(
            s["workout_id"], {"day": date.fromisoformat(s["day"]), "best": 0.0, "top": None, "max": False, "pain": False})
        d["pain"] = d["pain"] or bool(s["notes"] and has_pain_words(s["notes"]))
        if s["is_warmup"] or not s["weight_kg"] or not s["reps"]:
            continue
        d["max"] = d["max"] or (s["rpe"] or 0) >= _MAX_RPE
        e = _e(s["weight_kg"], s["reps"])
        if e > d["best"]:
            d["best"], d["top"] = e, (s["weight_kg"], s["reps"])

    snoozed, bands = await _snoozed(conn, uid), await _bands(conn, uid, ids)
    out = {}
    for r in rows:
        i = r["exercise_id"]
        day = date.fromisoformat(r["target_date"]) if r["target_date"] else None
        goal = {**r, "day": day, "days_left": (day - today).days if day else None, "band": bands.get(i)}
        sessions = [s for s in history[i].values() if s["top"]]
        # A session with only a warm-up and a pain note still counts as pain.
        newest = list(history[i].values())[-1:]
        if sessions and newest and newest[0]["pain"]:
            sessions[-1] = {**sessions[-1], "pain": True}
        reached = bool(r["best_kg"] and r["best_kg"] >= r["target_kg"] - _TOL)
        label = f"{day.day} {day:%b}" + (f" {day.year}" if day.year != today.year else "") if day else None
        out[i] = {
            "target_kg": r["target_kg"], "date": r["target_date"], "date_label": label,
            "overdue": bool(day and day < today and not reached), "reached": reached,
            "aim": None if reached else _aim(sessions, goal, i in snoozed, today),
            "pace": None if reached else _pace(sessions, goal, today),
        }
    return out
