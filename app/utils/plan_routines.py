"""The routines a saved coach plan made, one per day.

A plan stores their ids (`routine_ids`); plans from before that are matched by the
name they gave them, "<title> · Day N: <focus>". A day whose routine is gone is None,
so nothing offers to start it."""

import json

import aiosqlite


async def day_routines(conn: aiosqlite.Connection, uid: int, title: str, plan: dict) -> list[int | None]:
    async with conn.execute("SELECT id, name FROM routines WHERE user_id = ? ORDER BY id", (uid,)) as cur:
        mine = {r["id"]: r["name"] for r in await cur.fetchall()}
    if "routine_ids" in plan:
        return [rid if rid in mine else None for rid in plan["routine_ids"] or []]
    return [
        next((rid for rid, name in mine.items() if name.startswith(f"{title} · Day {i}:")), None)
        for i in range(1, len(plan.get("days") or []) + 1)
    ]


async def plan_using(conn: aiosqlite.Connection, uid: int, routine_id: int) -> str | None:
    """The title of the saved plan this routine is a day of, if any."""
    async with conn.execute(
        "SELECT title, plan_json FROM coach_plans WHERE user_id = ? AND (status IS NULL OR status = 'saved')", (uid,)
    ) as cur:
        plans = await cur.fetchall()
    for p in plans:
        try:
            plan = json.loads(p["plan_json"] or "{}")
        except ValueError:
            continue
        if routine_id in await day_routines(conn, uid, p["title"], plan):
            return p["title"]
    return None
