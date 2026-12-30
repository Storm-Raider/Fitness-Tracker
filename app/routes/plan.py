"""
Unified plan page — merges AI Coach and Mesocycle Planner into one /plan route.

GET /plan renders plan.html with context from both planning modes.
Write endpoints (POST /coach/generate, POST /planner/plans, etc.) stay
on their original routes in coach.py and planner.py.
"""


import json as _json
import logging

import aiosqlite
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.db import get_db, write_tx
from app.routes import coach
from app.routes.auth import get_current_user
from app.utils import coach_budget, gemini, plan_setup, progression
from app.utils.render import render
from app.utils.coach_program import volume_note
from app.utils.training_profile import build_profile

router = APIRouter()


@router.get("/plan", response_class=HTMLResponse)
async def plan_page(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    uid = current_user["id"]

    # Training profile (for AI mode pills + prompt context)
    profile = await build_profile(conn, uid)

    # Top e1RM lifts for mesocycle lift table pre-population
    async with conn.execute(
        """
        SELECT e.name, MAX(ROUND(e1rm(s.weight_kg, s.reps),1)) AS e1rm
        FROM work_sets s
        JOIN exercises e ON e.id=s.exercise_id
        WHERE s.user_id=? AND e.category NOT IN ('Cardio')
        GROUP BY s.exercise_id
        ORDER BY e1rm DESC
        LIMIT 20
        """,
        (uid,),
    ) as c:
        top_lifts = [dict(r) for r in await c.fetchall()]

    # Clean stale drafts (> 7 days old) before fetching plans.
    # created_at is stored in localtime, so compare in localtime. Check with a
    # plain read first so ordinary page loads never take the write lock.
    async with conn.execute(
        "SELECT 1 FROM coach_plans WHERE user_id=? AND status='draft' "
        "AND COALESCE(updated_at, created_at) < datetime('now','localtime','-7 days') LIMIT 1",
        (uid,),
    ) as c:
        has_stale = await c.fetchone() is not None
    if has_stale:
        async with write_tx(conn):
            await conn.execute(
                "DELETE FROM coach_plans WHERE user_id=? AND status='draft' "
                "AND COALESCE(updated_at, created_at) < datetime('now','localtime','-7 days')",
                (uid,),
            )

    # Fetch the latest pending draft so the template can auto-render it.
    draft_plan = None
    async with conn.execute(
        """SELECT id, title, created_at, plan_json, rev
           FROM coach_plans WHERE user_id=? AND status='draft'
           ORDER BY created_at DESC LIMIT 1""",
        (uid,),
    ) as c:
        draft_row = await c.fetchone()
    if draft_row:
        try:
            draft_plan = {
                "id": draft_row["id"],
                "rev": draft_row["rev"],
                "title": draft_row["title"],
                "created_at": draft_row["created_at"],
                "plan": _json.loads(draft_row["plan_json"] or "{}"),
            }
        except (ValueError, TypeError):
            pass

    # Saved AI coach plans (exclude drafts)
    async with conn.execute(
        """
        SELECT id, title, goal, days_per_week, model, created_at, plan_json, feedback
        FROM coach_plans
        WHERE user_id=? AND (status IS NULL OR status='saved')
        ORDER BY created_at DESC LIMIT 10
        """,
        (uid,),
    ) as c:
        coach_plans = []
        newest_days = None             # the newest saved AI plan: where weight suggestions show
        for r in await c.fetchall():
            p = dict(r)
            # Parse plan_json to get routine_ids (new plans have it; legacy plans don't)
            plan_data = {}
            try:
                plan_data = _json.loads(p.pop("plan_json") or "{}")
            except (ValueError, TypeError):
                pass

            if newest_days is None and plan_data.get("days"):
                newest_days = (p["id"], plan_data)
            if "routine_ids" in plan_data:
                p["routine_ids"] = plan_data["routine_ids"]
            else:
                # Legacy fallback: query routines matching "{title} · Day %"
                async with conn.execute(
                    "SELECT id FROM routines WHERE user_id=? AND name LIKE ? ORDER BY id",
                    (uid, f"{p['title']} · Day %"),
                ) as rc:
                    p["routine_ids"] = [row["id"] for row in await rc.fetchall()]

            coach_plans.append(p)

    # Weight suggestions for the newest saved plan. Never breaks the page.
    progress = None
    if newest_days:
        try:
            items = await coach.plan_items(conn, newest_days[1])
            seen, ready = set(), []
            for r in await progression.check_items(conn, uid, items):
                if r and r["exercise_id"] not in seen:
                    seen.add(r["exercise_id"])
                    ready.append(r)
            if ready:
                progress = {"plan_id": newest_days[0], "items": ready}
        except Exception:
            logging.warning("plan: weight suggestions failed for uid=%d", uid, exc_info=True)

    # Saved mesocycle plans
    async with conn.execute(
        "SELECT id, name, goal, weeks, created_at FROM mesocycle_plans WHERE user_id=? ORDER BY created_at DESC LIMIT 10",
        (uid,),
    ) as c:
        meso_plans = [dict(r) for r in await c.fetchall()]

    # Merged saved plans panel — normalise column name mismatch:
    # coach_plans.title vs mesocycle_plans.name → both become display_name
    saved_plans = sorted(
        [{"type": "ai",   "display_name": p["title"], **p} for p in coach_plans] +
        [{"type": "meso", "display_name": p["name"],  **p} for p in meso_plans],
        key=lambda p: p["created_at"],
        reverse=True,
    )[:15]

    async with conn.execute("SELECT plan_setup FROM user_settings WHERE user_id = ?", (uid,)) as cur:
        r = await cur.fetchone()
    try:
        last_setup = _json.loads(r["plan_setup"]) if r and r["plan_setup"] else None
    except ValueError:
        last_setup = None

    active_job = coach.active_job_id(uid)
    return render(
        request,
        "plan",
        {
            "user": dict(current_user),
            "profile": profile,
            "top_lifts": top_lifts,
            "saved_plans": saved_plans,
            "draft_plan": draft_plan,
            "progress": progress,
            "llm_available": gemini.is_configured(),
            "may_send_training": await coach.may_send_training(conn, uid),
            # Shown under the profile: how recovery moves the next plan's accessory volume.
            "volume_note": volume_note(profile) if profile else None,
            # The chat panel is not rendered at all when switched off (COACH_CHAT_ENABLED=false)
            # or when there is no key to talk to.
            "coach_chat_enabled": coach_budget.chat_enabled() and gemini.is_configured(),
            "active_job_id": active_job,
            # The setup controls (plan_setup) and what this athlete chose last time.
            "setup": {
                "equipment": plan_setup.EQUIPMENT, "presets": plan_setup.PRESETS,
                "minutes": plan_setup.SESSION_MINUTES, "muscles": list(plan_setup.FOCUS_MUSCLES),
                "last": last_setup,
            },
            "failed_generation": None if active_job else coach.take_unseen_failure(uid),
        },
    )
