import aiosqlite
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.db import get_db
from app.routes.auth import (
    _EMAIL_RE,
    _hash_password,
    _password_error,
    _verify_password,
    get_current_user,
    require_admin,
)
from app.utils import backup, oura, oura_sync
from app.utils.render import templates

router = APIRouter()


async def _oura_card(conn, uid: int, request: Request) -> dict:
    """What the Settings page's Oura card shows (never the tokens)."""
    return {
        "configured": oura.is_configured(),
        "connection": await oura_sync.connection(conn, uid) if oura.is_configured() else None,
        "flash": request.query_params.get("oura"),
        "redirect_uri": oura.redirect_uri(),
    }


class GoalIn(BaseModel):
    sessions: int = Field(ge=1, le=14)


@router.post("/settings/goal")
async def set_weekly_goal(
    body: GoalIn,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    await conn.execute(
        "INSERT INTO user_settings(user_id, weekly_goal_sessions) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET weekly_goal_sessions=excluded.weekly_goal_sessions",
        (current_user["id"], body.sessions),
    )
    await conn.commit()
    return JSONResponse({"sessions": body.sessions})


@router.delete("/settings/goal", status_code=204)
async def delete_weekly_goal(
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    await conn.execute(
        "UPDATE user_settings SET weekly_goal_sessions = NULL WHERE user_id = ?",
        (current_user["id"],),
    )
    await conn.commit()


@router.get("/settings")
async def settings_get(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    async with conn.execute(
        "SELECT id, username, email FROM users WHERE id = ?", (current_user["id"],)
    ) as cur:
        user_row = dict(await cur.fetchone())

    async with conn.execute(
        "SELECT coach_plan_ack_at, coach_chat_ack_at FROM user_settings WHERE user_id = ?", (current_user["id"],)
    ) as cur:
        acks = await cur.fetchone()

    success = request.query_params.get("success")
    return templates.TemplateResponse(request, "settings.html", {
        "user": dict(current_user),
        "profile": user_row,
        "success": success,
        "email_errors": {},
        "password_errors": {},
        "oura": await _oura_card(conn, current_user["id"], request),
        "sends_to_google": bool(acks and any(acks)),
        "backups": backup.status(backup.db_path()) if current_user["is_admin"] else None,
    })


@router.post("/settings/backup")
async def backup_now(admin=Depends(require_admin)):
    """Admin: make a backup now (the nightly one runs by itself)."""
    try:
        await backup.run_now(backup.db_path())
    except backup.MirrorError as exc:
        return JSONResponse({"detail": f"Backed up here, but the second copy failed: {exc}"}, status_code=500)
    except backup.BackupError as exc:
        return JSONResponse({"detail": f"The backup failed: {exc}"}, status_code=500)
    return {"ok": True}


@router.get("/settings/backup/latest")
async def backup_download(admin=Depends(require_admin)):
    """Admin: download the newest backup, to keep a copy off this server."""
    local = backup.status(backup.db_path())["local"]
    if not local["newest"]:
        return JSONResponse({"detail": "There is no backup yet."}, status_code=404)
    return FileResponse(local["path"], filename=local["newest"], media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store"})


@router.post("/settings/email")
async def settings_email_post(
    request: Request,
    email: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    email = email.strip().lower()
    errors = {}

    if not _EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address"

    if errors:
        async with conn.execute(
            "SELECT id, username, email FROM users WHERE id = ?", (current_user["id"],)
        ) as cur:
            user_row = dict(await cur.fetchone())
        return templates.TemplateResponse(request, "settings.html", {
            "user": dict(current_user),
            "profile": user_row,
            "success": None,
            "email_errors": errors,
            "password_errors": {},
            "oura": await _oura_card(conn, current_user["id"], request),
        })

    try:
        await conn.execute(
            "UPDATE users SET email = ? WHERE id = ?", (email, current_user["id"])
        )
        await conn.commit()
    except aiosqlite.IntegrityError:
        async with conn.execute(
            "SELECT id, username, email FROM users WHERE id = ?", (current_user["id"],)
        ) as cur:
            user_row = dict(await cur.fetchone())
        return templates.TemplateResponse(request, "settings.html", {
            "user": dict(current_user),
            "profile": user_row,
            "success": None,
            "email_errors": {"email": "An account with that email already exists"},
            "password_errors": {},
            "oura": await _oura_card(conn, current_user["id"], request),
        })

    return RedirectResponse(url="/settings?success=email", status_code=303)


@router.post("/settings/password")
async def settings_password_post(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    new_password_confirm: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    async with conn.execute(
        "SELECT id, username, email, password_hash FROM users WHERE id = ?",
        (current_user["id"],),
    ) as cur:
        user_row = dict(await cur.fetchone())

    errors = {}
    if not _verify_password(current_password, user_row["password_hash"]):
        errors["current_password"] = "Current password is incorrect"
    elif password_error := _password_error(new_password):
        errors["new_password"] = password_error
    elif new_password != new_password_confirm:
        errors["new_password_confirm"] = "Passwords do not match"

    if errors:
        return templates.TemplateResponse(request, "settings.html", {
            "user": dict(current_user),
            "profile": user_row,
            "success": None,
            "email_errors": {},
            "password_errors": errors,
            "oura": await _oura_card(conn, current_user["id"], request),
        })

    hashed = _hash_password(new_password)
    await conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?", (hashed, current_user["id"])
    )
    # Sign out every other device, as a password reset does: a changed
    # password is often a response to someone else having it.
    await conn.execute(
        "DELETE FROM sessions WHERE user_id = ? AND id != ?",
        (current_user["id"], getattr(request.state, "sid", None) or ""),
    )
    await conn.commit()
    return RedirectResponse(url="/settings?success=password", status_code=303)
