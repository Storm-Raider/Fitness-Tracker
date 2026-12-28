"""Keeps one training history between the phone app (mobile/) and this server.

The app stores records with a time stamp: a finished session is one record, an exercise
someone added is one, and a deletion is a record too. Here a session is a row in
`workouts` with its `sets`. `phone_records` ties the two together: which record is which
workout, the record as last sent or received, and `seen`, what the workout looked like
in the tables then.

A sync first compares every workout with its `seen`. Whatever the website changed since
(any page, now or later, without that page having to know about the phone) becomes a new
version of the record. Then the phone's changes are written into the tables, and the
phone gets everything numbered after the last number it saw. The newest version of a
record wins, by the same rule as merge() in mobile/src/lib/records.ts.

A session still going isn't sent either way, and neither is cardio, which the app
doesn't have.
"""
import json
import logging
import re
import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.data.exercises import infer_muscle_and_category
from app.utils import trash
from app.utils.coach_plan import is_safe_exercise_name

logger = logging.getLogger(__name__)

PAGE = 200                     # records per answer; the phone asks again while there are more
MUSCLES = {"Chest", "Back", "Legs", "Shoulders", "Biceps", "Triceps", "Abs", "Forearms"}
DEFAULT_NAME = "Session"       # what the app calls a session not started from a routine


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class PhoneSet(_Model):
    id: str = Field(min_length=1, max_length=64)
    exercise: str = Field(min_length=1, max_length=100)
    kg: float = Field(ge=0, le=1000)
    reps: int = Field(ge=0, le=9999)
    secs: int = Field(ge=0, le=86400)
    warmup: bool
    at: int = Field(ge=0, le=4_102_444_800_000)


class PhoneSession(_Model):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(max_length=200)
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    startedAt: int = Field(ge=0, le=4_102_444_800_000)
    endedAt: int = Field(ge=0, le=4_102_444_800_000)
    plan: list[str] = Field(max_length=200)
    sets: list[PhoneSet] = Field(max_length=1000)


class PhoneExercise(_Model):
    name: str = Field(min_length=1, max_length=100)
    category: str = Field(default="", max_length=40)
    equipment: str = Field(default="", max_length=40)
    muscles: list[str] = Field(default_factory=list, max_length=20)
    also: list[str] = Field(default_factory=list, max_length=20)
    cue: str = Field(default="", max_length=1000)
    timed: bool = False
    common: bool = True
    level: str = Field(default="", max_length=40)
    steps: list[str] = Field(default_factory=list, max_length=50)
    photos: list[str] = Field(default_factory=list, max_length=20)


# ── Small conversions ────────────────────────────────────────────────

def _local(ms: int) -> str:
    """The app's milliseconds as this database writes times: local, to the second."""
    return datetime.fromtimestamp(ms // 1000).strftime("%Y-%m-%d %H:%M:%S")


def _ms(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def _same_time(ms: int, text: str) -> bool:
    return ms // 1000 == _ms(text) // 1000


def server_name(name: str) -> str:
    """An exercise's name as this server allows it (names end up in AI prompts)."""
    name = name.strip()
    if is_safe_exercise_name(name):
        return name
    return re.sub(r"\s+", " ", re.sub(r"[^\w \-'()/+&.,]|_", " ", name)).strip()[:60].strip() or "Exercise"


def _is_exercise(typed: str, name: str) -> bool:
    return name.lower() in (typed.lower(), server_name(typed).lower())


# ── Reading both sides ───────────────────────────────────────────────

async def _workouts(conn, uid: int, only: int | None = None) -> dict[int, dict]:
    """Finished sessions with at least one set, each with its sets in order."""
    out: dict[int, dict] = {}
    async with conn.execute(
        "SELECT w.id AS wid, w.started_at, w.ended_at, s.id, s.client_id, e.name, e.equipment, e.source, "
        "       s.reps, s.weight_kg, s.added_weight_kg, s.duration_seconds, s.is_warmup "
        "FROM workouts w JOIN sets s ON s.workout_id = w.id JOIN exercises e ON e.id = s.exercise_id "
        "WHERE w.user_id = ? AND w.ended_at IS NOT NULL AND (? IS NULL OR w.id = ?) ORDER BY w.id, s.id",
        (uid, only, only),
    ) as cur:
        async for r in cur:
            w = out.setdefault(r["wid"], {"started_at": r["started_at"], "ended_at": r["ended_at"], "sets": []})
            w["sets"].append(dict(r))
    return out


def _seen(w: dict) -> str:
    """Everything about a workout that the app shows, to notice a change by."""
    return json.dumps([w["started_at"], w["ended_at"], [
        [s["id"], s["name"], s["reps"], s["duration_seconds"], _kg(s), s["is_warmup"]] for s in w["sets"]]])


def _kg(s: dict) -> float:
    # The app keeps only what was added to a bodyweight exercise; here weight_kg is
    # bodyweight and load together.
    if s["added_weight_kg"] is not None:
        return s["added_weight_kg"]
    return 0 if s["equipment"] == "Bodyweight" else s["weight_kg"]


def _set_id(s: dict) -> str:
    return s["client_id"] or f"web-{s['id']}"


def _to_session(record_id: str, w: dict, before: dict | None) -> dict:
    """The app's version of a workout. What the tables don't hold (the session's name, each
    set's time, the names of its exercises as typed) is kept from the version before."""
    before = before or {}
    old = {s["id"]: s for s in before.get("sets", [])}
    same_start = before and _same_time(before["startedAt"], w["started_at"])
    started = before["startedAt"] if same_start else _ms(w["started_at"])
    same_end = before and _same_time(before["endedAt"], w["ended_at"])
    sets = []
    for i, s in enumerate(w["sets"]):
        was = old.get(_set_id(s))
        name = was["exercise"] if was and _is_exercise(was["exercise"], s["name"]) else s["name"]
        sets.append({
            "id": _set_id(s), "exercise": name, "kg": round(_kg(s), 4), "reps": s["reps"],
            "secs": s["duration_seconds"] or 0, "warmup": bool(s["is_warmup"]),
            # No time of its own here: in order, from the start of the session.
            "at": was["at"] if was else started + i * 1000,
        })
    return {
        "id": record_id, "name": before.get("name") or DEFAULT_NAME,
        "day": before["day"] if same_start else w["started_at"][:10],
        "startedAt": started, "endedAt": before["endedAt"] if same_end else _ms(w["ended_at"]),
        "plan": list(dict.fromkeys(s["exercise"] for s in sets)), "sets": sets,
    }


async def _records(conn, uid: int) -> dict[tuple[str, str], dict]:
    async with conn.execute(
        "SELECT kind, id, seq, updated_at, deleted, data, workout_id, seen FROM phone_records WHERE user_id = ?",
        (uid,),
    ) as cur:
        return {(r["kind"], r["id"]): dict(r) for r in await cur.fetchall()}


# ── The sync ─────────────────────────────────────────────────────────

class _Sync:
    """One sync of one person, inside one write transaction."""

    def __init__(self, conn, uid: int, records: dict):
        self.conn, self.uid, self.records = conn, uid, records
        self.seq = max((r["seq"] for r in records.values()), default=0)
        self.wrote = False         # whether workouts changed
        self.new_exercises = False
        self._exercise_ids: dict[str, int] = {}

    async def save(self, kind: str, id: str, *, updated_at: int, deleted: bool, data: dict | None,
                   workout_id: int | None = None, seen: str | None = None) -> None:
        self.seq += 1
        row = {"kind": kind, "id": id, "seq": self.seq, "updated_at": updated_at, "deleted": int(deleted),
               "data": json.dumps(data, ensure_ascii=False) if data is not None else None,
               "workout_id": workout_id, "seen": seen}
        self.records[(kind, id)] = row
        await self.conn.execute(
            "INSERT INTO phone_records(user_id, kind, id, seq, updated_at, deleted, data, workout_id, seen) "
            "VALUES (:uid, :kind, :id, :seq, :updated_at, :deleted, :data, :workout_id, :seen) "
            "ON CONFLICT(user_id, kind, id) DO UPDATE SET seq = excluded.seq, updated_at = excluded.updated_at, "
            "deleted = excluded.deleted, data = excluded.data, workout_id = excluded.workout_id, seen = excluded.seen",
            {"uid": self.uid, **row})

    # What the website changed since the last sync.
    async def notice_changes(self) -> None:
        now = int(time.time() * 1000)
        workouts = await _workouts(self.conn, self.uid)
        by_workout = {r["workout_id"]: r for (kind, _), r in self.records.items()
                      if kind == "session" and r["workout_id"] is not None}
        for wid, w in workouts.items():
            r, seen = by_workout.get(wid), _seen(w)
            if r and not r["deleted"] and r["seen"] == seen:
                continue
            id = r["id"] if r else f"web-{wid}"
            await self.save("session", id, updated_at=max(now, r["updated_at"] + 1 if r else 0), deleted=False,
                            data=_to_session(id, w, json.loads(r["data"]) if r and r["data"] else None),
                            workout_id=wid, seen=seen)
        for wid, r in by_workout.items():
            if wid not in workouts and not r["deleted"]:
                # The data stays here: undoing the deletion on the website brings it back whole.
                await self.save("session", r["id"], updated_at=max(now, r["updated_at"] + 1), deleted=True,
                                data=json.loads(r["data"]) if r["data"] else None, workout_id=wid)
        await self._share_own_exercises(workouts, now)

    async def _share_own_exercises(self, workouts: dict, now: int) -> None:
        """Exercises someone made on the website: the app only knows the built-in ones."""
        used = {s["name"] for w in workouts.values() for s in w["sets"] if s["source"] is None}
        known = {server_name(id).lower() for kind, id in self.records if kind == "exercise"}
        for name in sorted(n for n in used if server_name(n).lower() not in known):
            async with self.conn.execute(
                "SELECT e.category, e.equipment, e.cue, e.log_type, m.muscle, m.is_primary FROM exercises e "
                "LEFT JOIN exercise_muscles m ON m.exercise_id = e.id WHERE e.name = ?", (name,),
            ) as cur:
                rows = await cur.fetchall()
            ex = rows[0]
            await self.save("exercise", name, updated_at=now, deleted=False, data=PhoneExercise(
                name=name, category=ex["category"] or "", equipment=ex["equipment"] or "", cue=ex["cue"] or "",
                timed=ex["log_type"] == "time",
                muscles=[r["muscle"] for r in rows if r["muscle"] and r["is_primary"]],
                also=[r["muscle"] for r in rows if r["muscle"] and not r["is_primary"]]).model_dump())

    # What the phone changed.
    async def take(self, rec: dict) -> bool:
        """Write one record from the phone. False: it can't be kept here."""
        have = self.records.get((rec["kind"], rec["id"]))
        if have and not (rec["updatedAt"] > have["updated_at"]
                         or (rec["updatedAt"] == have["updated_at"] and rec["deleted"] and not have["deleted"])):
            return True                                     # the version here is as new, or newer
        if rec["deleted"]:
            if rec["kind"] == "session" and have:
                await self._delete_workout(have["workout_id"])
            await self.save(rec["kind"], rec["id"], updated_at=rec["updatedAt"], deleted=True,
                            data=json.loads(have["data"]) if have and have["data"] else None,
                            workout_id=have["workout_id"] if have else None)
            return True
        try:
            if rec["kind"] == "exercise":
                ex = PhoneExercise.model_validate(rec["data"])
                if ex.name != rec["id"]:
                    return False
                await self._exercise_id(ex.name, ex)
                await self.save("exercise", rec["id"], updated_at=rec["updatedAt"], deleted=False, data=ex.model_dump())
                return True
            s = PhoneSession.model_validate(rec["data"])
            if s.id != rec["id"] or not s.sets:
                return False
            workout_id = await self._write_workout(s, have["workout_id"] if have else None)
            w = (await _workouts(self.conn, self.uid, workout_id))[workout_id]
            await self.save("session", s.id, updated_at=rec["updatedAt"], deleted=False, data=s.model_dump(),
                            workout_id=workout_id, seen=_seen(w))
            return True
        except ValidationError as e:
            # Never the values: they are someone's training.
            logger.warning("Phone sync: %s left out (%s)", rec["kind"], [(x["loc"], x["type"]) for x in e.errors()[:3]])
            return False

    async def _delete_workout(self, workout_id: int | None) -> None:
        async with self.conn.execute(
            "SELECT 1 FROM workouts WHERE id = ? AND user_id = ?", (workout_id, self.uid)
        ) as cur:
            if not await cur.fetchone():
                return
        await trash.soft_delete_workout(self.conn, self.uid, workout_id)
        self.wrote = True

    async def _exercise_id(self, name: str, details: PhoneExercise | None = None) -> int:
        if name in self._exercise_ids:
            return self._exercise_ids[name]
        typed, name = name, server_name(name)
        async with self.conn.execute(
            "SELECT id FROM exercises WHERE LOWER(name) IN (LOWER(?), LOWER(?)) ORDER BY name = ? DESC LIMIT 1",
            (typed, name, typed)
        ) as cur:
            row = await cur.fetchone()
        if row:
            id = row["id"]
        else:
            muscle, category = infer_muscle_and_category(name)
            own = [m for m in (details.muscles if details else []) if m in MUSCLES]
            cur = await self.conn.execute(
                "INSERT INTO exercises(name, category, equipment, log_type) VALUES (?, ?, ?, ?)",
                (name, category or None, (details.equipment or None) if details else None,
                 "time" if details and details.timed else "reps"))
            id = cur.lastrowid
            for m in dict.fromkeys(own or ([muscle] if muscle else [])):
                await self.conn.execute(
                    "INSERT INTO exercise_muscles(exercise_id, muscle, is_primary) VALUES (?, ?, 1)", (id, m))
            self.new_exercises = True
        self._exercise_ids[typed] = id
        return id

    async def _write_workout(self, s: PhoneSession, workout_id: int | None) -> int:
        conn, uid = self.conn, self.uid
        self.wrote = True
        async with conn.execute(
            "SELECT started_at, ended_at FROM workouts WHERE id = ? AND user_id = ?", (workout_id, uid)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            cur = await conn.execute(
                "INSERT INTO workouts(started_at, ended_at, notes, user_id) VALUES (?, ?, ?, ?)",
                (_local(s.startedAt), _local(s.endedAt), s.name if s.name != DEFAULT_NAME else None, uid))
            workout_id = cur.lastrowid
        elif not (_same_time(s.startedAt, row["started_at"]) and row["ended_at"] and _same_time(s.endedAt, row["ended_at"])):
            await conn.execute("UPDATE workouts SET started_at = ?, ended_at = ? WHERE id = ? AND user_id = ?",
                               (_local(s.startedAt), _local(s.endedAt), workout_id, uid))

        async with conn.execute(
            "SELECT s.id, s.client_id, s.weight_kg, s.added_weight_kg FROM sets s "
            "WHERE s.workout_id = ? AND s.user_id = ?", (workout_id, uid)
        ) as cur:
            here = {_set_id(r): dict(r) for r in await cur.fetchall()}
        bodyweight = await self._bodyweight()
        for x in s.sets:
            exercise_id = await self._exercise_id(x.exercise)
            async with conn.execute("SELECT equipment FROM exercises WHERE id = ?", (exercise_id,)) as cur:
                is_bodyweight = (await cur.fetchone())["equipment"] == "Bodyweight"
            old = here.pop(x.id, None)
            added, weight = None, x.kg
            if is_bodyweight:
                # A set keeps the bodyweight it was logged at.
                own = old["weight_kg"] - old["added_weight_kg"] if old and old["added_weight_kg"] is not None else bodyweight
                added, weight = x.kg, own + x.kg
            values = (exercise_id, x.reps, weight, added, x.secs or None, x.warmup)
            if old:        # its note and effort rating stay
                await conn.execute(
                    "UPDATE sets SET exercise_id = ?, reps = ?, weight_kg = ?, added_weight_kg = ?, "
                    "duration_seconds = ?, is_warmup = ? WHERE id = ? AND user_id = ?", (*values, old["id"], uid))
            else:
                async with conn.execute(
                    "SELECT 1 FROM sets WHERE user_id = ? AND client_id = ?", (uid, x.id)
                ) as cur:
                    taken = await cur.fetchone()            # one id can't be in two workouts
                await conn.execute(
                    "INSERT INTO sets(exercise_id, reps, weight_kg, added_weight_kg, duration_seconds, is_warmup, "
                    "workout_id, user_id, client_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*values, workout_id, uid, None if taken else x.id))
        for gone in here.values():
            await trash.soft_delete_set(conn, uid, gone["id"])
        return workout_id

    async def _bodyweight(self) -> float:
        async with self.conn.execute(
            "SELECT weight_kg FROM body_metrics WHERE user_id = ? "
            "ORDER BY COALESCE(entry_date, DATE(recorded_at)) DESC, recorded_at DESC LIMIT 1", (self.uid,)
        ) as cur:
            row = await cur.fetchone()
        return row["weight_kg"] if row else 0.0


async def sync(conn, uid: int, since: int, incoming: list[dict]) -> dict:
    """Call inside write_tx. `since` is the number the phone got from its last sync, 0 for all."""
    s = _Sync(conn, uid, await _records(conn, uid))
    # A database put back from a backup has seen less than the phone has.
    start_over = since > s.seq
    await s.notice_changes()
    refused = [r["id"] for r in sorted(incoming, key=lambda r: r["kind"] != "exercise") if not await s.take(r)]
    news = sorted((r for r in s.records.values() if r["seq"] > (0 if start_over else since)), key=lambda r: r["seq"])
    page = news[:PAGE]
    return {
        "seq": page[-1]["seq"] if page else (0 if start_over else since),
        "more": len(news) > PAGE,
        "startOver": start_over,
        "refused": refused,
        "records": [{"kind": r["kind"], "id": r["id"], "updatedAt": r["updated_at"], "deleted": bool(r["deleted"]),
                     "data": None if r["deleted"] else json.loads(r["data"])} for r in page],
        "changed": s.wrote,
        "newExercises": s.new_exercises,
    }
