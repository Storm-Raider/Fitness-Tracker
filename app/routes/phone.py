"""What the phone app (mobile/) talks to when someone keeps their training on this server.

Accounts are the website's own, so they start with an invite. The app signs in once and
gets a key of its own, sent as "Authorization: Bearer …". It doesn't expire, because
training logged by someone signed out without noticing would stay on their phone; signing
out, a password reset and deleting the account all end it.
"""
import hashlib
import secrets
from typing import Any, Literal

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.db import get_db, write_tx
from app.routes.auth import _is_rate_limited, _verify_password
from app.utils import phone_sync
from app.utils.coach_plan import invalidate_exercise_caches
from app.utils.training_profile import invalidate_profile

router = APIRouter(prefix="/api/phone")


class ConnectIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)
    # They read, in the app, who runs this server and what is kept, and said yes.
    agreed: bool = False


class RecordIn(BaseModel):
    kind: Literal["session", "exercise"]
    id: str = Field(min_length=1, max_length=100)
    updatedAt: int = Field(ge=0, le=4_102_444_800_000)
    deleted: bool
    data: Any = None


class SyncIn(BaseModel):
    since: int = Field(default=0, ge=0)
    records: list[RecordIn] = Field(default_factory=list, max_length=phone_sync.PAGE)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def phone_link(request: Request, conn: aiosqlite.Connection = Depends(get_db)):
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and key:
        async with conn.execute("SELECT id, user_id FROM phone_links WHERE key_hash = ?", (_hash(key),)) as cur:
            row = await cur.fetchone()
        if row:
            return row
    raise HTTPException(status_code=401, detail="Signed out")


@router.post("/connect")
async def connect(body: ConnectIn, request: Request, conn: aiosqlite.Connection = Depends(get_db)):
    if not body.agreed:
        raise HTTPException(status_code=400, detail="Agree to your training being kept on this server first.")
    if _is_rate_limited(request.client.host if request.client else "unknown", "phone-connect"):
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait 15 minutes.")
    async with conn.execute(
        "SELECT id, username, password_hash FROM users WHERE LOWER(username) = LOWER(?)", (body.username.strip(),)
    ) as cur:
        user = await cur.fetchone()
    if not user or not _verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=403, detail="Invalid username or password")
    key = secrets.token_urlsafe(32)
    await conn.execute("INSERT INTO phone_links(user_id, key_hash) VALUES (?, ?)", (user["id"], _hash(key)))
    await conn.commit()
    return {"key": key, "username": user["username"]}


@router.post("/sync")
async def sync(body: SyncIn, conn: aiosqlite.Connection = Depends(get_db), link=Depends(phone_link)):
    async with write_tx(conn):
        out = await phone_sync.sync(conn, link["user_id"], body.since, [r.model_dump() for r in body.records])
        await conn.execute("UPDATE phone_links SET last_sync_at = datetime('now','localtime') WHERE id = ?", (link["id"],))
    if out.pop("changed"):
        invalidate_profile(link["user_id"])
    if out.pop("newExercises"):
        invalidate_exercise_caches()
    return out


@router.post("/disconnect", status_code=204)
async def disconnect(conn: aiosqlite.Connection = Depends(get_db), link=Depends(phone_link)):
    """This phone stops syncing. What is on the server stays there."""
    await conn.execute("DELETE FROM phone_links WHERE id = ?", (link["id"],))
    await conn.commit()
    return Response(status_code=204)
