import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime
from threading import Lock

import aiosqlite
import bcrypt
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import URLSafeTimedSerializer

from app.db import get_db, write_tx
from app.utils.email import send_email
from app.utils.render import render, templates

router = APIRouter()

COOKIE_NAME = "zenkai_session"
_SALT = "zenkai-session"

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,30}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")

# ── Rate limiter (login + forgot-password) ────────────────────────────────────
# Keyed by (client_ip, action) so the two endpoints don't share a bucket: a
# burst against /login (or many clients behind one NAT'd IP) must not also
# lock the same IP out of /forgot-password, and vice versa. Count and window
# are unchanged — this only isolates the two actions from each other.
_attempts: dict[tuple[str, str], list[float]] = defaultdict(list)
_attempts_lock = Lock()
_MAX_ATTEMPTS = 10
_WINDOW_SECS = 900.0  # 15 minutes


def _is_rate_limited(ip: str, action: str) -> bool:
    key = (ip, action)
    now = time.monotonic()
    with _attempts_lock:
        bucket = [t for t in _attempts[key] if now - t < _WINDOW_SECS]
        _attempts[key] = bucket
        if len(bucket) >= _MAX_ATTEMPTS:
            return True
        bucket.append(now)
        return False


_BCRYPT_MAX_BYTES = 72  # bcrypt 5 raises ValueError above this instead of truncating


def _password_error(password: str) -> str | None:
    """The validation message for a new password, or None when it is acceptable."""
    if len(password) < 8:
        return "Password must be at least 8 characters"
    if len(password.encode()) > _BCRYPT_MAX_BYTES:
        return "Password is too long (72 bytes at most)"
    return None


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def _verify_password(password: str, hashed: str) -> bool:
    if len(password.encode()) > _BCRYPT_MAX_BYTES:
        return False  # no stored hash can match; never let bcrypt raise
    return bcrypt.checkpw(password.encode(), hashed.encode())


def public_base_url(request: Request) -> str:
    """Base URL for links that leave the app (reset emails, invite links).

    PUBLIC_URL wins so a forged Host header can't redirect a reset link to
    another site; without it, fall back to the request's own base URL.
    """
    configured = os.environ.get("PUBLIC_URL", "").strip()
    return (configured or str(request.base_url)).rstrip("/")


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(os.environ["APP_SECRET"], salt=_SALT)


async def get_current_user(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
):
    user_id = getattr(request.state, "user_id", None)
    if user_id is None:
        raise HTTPException(status_code=401)
    async with conn.execute(
        """SELECT u.id, u.username, u.is_admin,
                  COALESCE(us.pref_unit, 'kg') AS pref_unit,
                  COALESCE(us.pref_distance, 'km') AS pref_distance,
                  COALESCE(us.pref_body_measurement, 'cm') AS pref_body_measurement
           FROM users u
           LEFT JOIN user_settings us ON us.user_id = u.id
           WHERE u.id = ?""",
        (user_id,)
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=401)
    return row


async def require_admin(user=Depends(get_current_user)):
    if not user["is_admin"]:
        raise HTTPException(status_code=403)
    return user


from pydantic import BaseModel

class UnitPref(BaseModel):
    unit: str

@router.patch("/api/settings/unit")
async def patch_unit_pref(
    body: UnitPref,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if body.unit not in ("kg", "lbs"):
        raise HTTPException(status_code=422, detail="unit must be 'kg' or 'lbs'")
    uid = current_user["id"]
    await conn.execute(
        """INSERT INTO user_settings(user_id, pref_unit)
           VALUES (?, ?)
           ON CONFLICT(user_id) DO UPDATE SET pref_unit = excluded.pref_unit""",
        (uid, body.unit),
    )
    await conn.commit()
    from fastapi.responses import JSONResponse
    return JSONResponse({"unit": body.unit})


class DistancePref(BaseModel):
    distance: str

@router.patch("/api/settings/distance")
async def patch_distance_pref(
    body: DistancePref,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from fastapi.responses import JSONResponse
    if body.distance not in ("km", "mi"):
        raise HTTPException(status_code=422, detail="distance must be 'km' or 'mi'")
    uid = current_user["id"]
    await conn.execute(
        """INSERT INTO user_settings(user_id, pref_distance)
           VALUES (?, ?)
           ON CONFLICT(user_id) DO UPDATE SET pref_distance = excluded.pref_distance""",
        (uid, body.distance),
    )
    await conn.commit()
    return JSONResponse({"distance": body.distance})


class BodyMeasurementPref(BaseModel):
    unit: str

@router.patch("/api/settings/body-measurement")
async def patch_body_measurement_pref(
    body: BodyMeasurementPref,
    conn: aiosqlite.Connection = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if body.unit not in ("cm", "in"):
        raise HTTPException(status_code=422, detail="unit must be 'cm' or 'in'")
    uid = current_user["id"]
    await conn.execute(
        """INSERT INTO user_settings(user_id, pref_body_measurement)
           VALUES (?, ?)
           ON CONFLICT(user_id) DO UPDATE SET pref_body_measurement = excluded.pref_body_measurement""",
        (uid, body.unit),
    )
    await conn.commit()
    from fastapi.responses import JSONResponse
    return JSONResponse({"unit": body.unit})


# ── Login ─────────────────────────────────────────────────────────────────────

@router.get("/login", response_class=HTMLResponse)
async def login_get(request: Request, next: str = "/", username: str = ""):
    return templates.TemplateResponse(
        request, "login.html",
        {"error": None, "next": next, "prefill_username": username},
    )


@router.post("/login")
async def login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/"),
    remember: bool = Form(False),
    conn: aiosqlite.Connection = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    if _is_rate_limited(client_ip, "login"):
        return templates.TemplateResponse(
            request, "login.html",
            {"error": "Too many login attempts. Please wait 15 minutes.", "next": next, "prefill_username": username},
            status_code=429,
        )

    async with conn.execute(
        "SELECT id, password_hash FROM users WHERE LOWER(username) = LOWER(?)", (username,)
    ) as cur:
        row = await cur.fetchone()

    if not row or not _verify_password(password, row["password_hash"]):
        return templates.TemplateResponse(
            request, "login.html",
            {"error": "Invalid username or password", "next": next, "prefill_username": username},
            status_code=401,
        )

    session_days = int(os.environ.get("SESSION_DAYS", "30"))

    # Create a server-side session record so logout can revoke it.
    sid = secrets.token_hex(32)
    await conn.execute(
        "INSERT INTO sessions(id, user_id, expires_at) "
        "VALUES (?, ?, datetime('now','localtime','+' || ? || ' days'))",
        (sid, row["id"], session_days),
    )
    # Lazily purge expired sessions for this user to keep the table lean.
    await conn.execute(
        "DELETE FROM sessions WHERE user_id=? AND expires_at <= datetime('now','localtime')",
        (row["id"],),
    )
    await conn.commit()

    dest = next if (next.startswith("/") and not next.startswith("//")) else "/"
    response = RedirectResponse(url=dest, status_code=303)
    token = _serializer().dumps({"user_id": row["id"], "sid": sid})
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=session_days * 86400 if remember else None,
        httponly=True,
        samesite="strict",
        secure=True,
    )
    return response


@router.post("/logout")
async def logout(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
):
    cookie = request.cookies.get(COOKIE_NAME, "")
    if cookie:
        try:
            session_days = int(os.environ.get("SESSION_DAYS", "30"))
            payload = _serializer().loads(cookie, max_age=session_days * 86400)
            if isinstance(payload, dict) and "sid" in payload:
                await conn.execute("DELETE FROM sessions WHERE id=?", (payload["sid"],))
                await conn.commit()
        except Exception:
            pass  # malformed/expired cookie — nothing to revoke
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="strict", secure=True)
    return response


# ── Forgot / reset password ───────────────────────────────────────────────────

@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_get(request: Request):
    return templates.TemplateResponse(request, "forgot_password.html", {"sent": False, "error": None})


@router.post("/forgot-password", response_class=HTMLResponse)
async def forgot_password_post(
    request: Request,
    email: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    if _is_rate_limited(client_ip, "forgot-password"):
        return templates.TemplateResponse(
            request, "forgot_password.html",
            {"sent": False, "error": "Too many requests. Please wait 15 minutes."},
            status_code=429,
        )

    email = email.strip().lower()

    # Always show the same success message to prevent email enumeration.
    async with conn.execute(
        "SELECT id FROM users WHERE lower(email) = ?", (email,)
    ) as cur:
        user_row = await cur.fetchone()

    if user_row:
        token = secrets.token_urlsafe(32)
        await conn.execute(
            "INSERT INTO password_reset_tokens(token, user_id, expires_at) "
            "VALUES (?, ?, datetime('now','localtime','+1 hour'))",
            (token, user_row["id"]),
        )
        await conn.commit()

        base = public_base_url(request)
        reset_url = f"{base}/reset-password/{token}"
        body_text = (
            f"Hi,\n\nClick the link below to reset your Zenkai password.\n"
            f"This link expires in 1 hour.\n\n{reset_url}\n\n"
            f"If you didn't request this, you can ignore this email."
        )
        body_html = (
            f"<p>Click the link below to reset your Zenkai password.<br>"
            f"This link expires in 1 hour.</p>"
            f'<p><a href="{reset_url}">{reset_url}</a></p>'
            f"<p>If you didn't request this, you can ignore this email.</p>"
        )
        await send_email(email, "Reset your Zenkai password", body_text, body_html)

    return templates.TemplateResponse(request, "forgot_password.html", {"sent": True, "error": None})


async def _fetch_valid_token(
    conn: aiosqlite.Connection, table: str, token: str, detail: str
) -> aiosqlite.Row:
    async with conn.execute(
        f"SELECT * FROM {table} WHERE token = ? AND used_at IS NULL"
        f" AND expires_at > datetime('now','localtime')",
        (token,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=400, detail=detail)
    return row


@router.get("/reset-password/{token}", response_class=HTMLResponse)
async def reset_password_get(
    token: str,
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
):
    await _fetch_valid_token(conn, "password_reset_tokens", token, "Invalid or expired password reset link")
    return templates.TemplateResponse(request, "reset_password.html", {"token": token, "errors": {}})


@router.post("/reset-password/{token}", response_class=HTMLResponse)
async def reset_password_post(
    token: str,
    request: Request,
    password: str = Form(...),
    password_confirm: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
):
    row = await _fetch_valid_token(conn, "password_reset_tokens", token, "Invalid or expired password reset link")

    errors = {}
    if password_error := _password_error(password):
        errors["password"] = password_error
    elif password != password_confirm:
        errors["password_confirm"] = "Passwords do not match"

    if errors:
        return templates.TemplateResponse(
            request, "reset_password.html", {"token": token, "errors": errors}
        )

    hashed = _hash_password(password)
    await conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?", (hashed, row["user_id"])
    )
    await conn.execute(
        "UPDATE password_reset_tokens SET used_at = datetime('now','localtime') WHERE token = ?",
        (token,),
    )
    await conn.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))
    await conn.execute("DELETE FROM phone_links WHERE user_id = ?", (row["user_id"],))   # phone apps too
    await conn.commit()
    return RedirectResponse(url="/login?reset=1", status_code=303)


# ── Delete account ────────────────────────────────────────────────────────────
# Works signed out too: Google Play wants a web address where someone who no longer
# has the app can delete their account. The password is the check either way.

def _delete_account_page(request: Request, status_code: int = 200, **ctx):
    from app.utils import account      # imports the routes that import this module
    return templates.TemplateResponse(
        request, "delete_account.html",
        {"error": None, "prefill_username": "", "deleted_id": None, "backup_days": account.backup_days(), **ctx},
        status_code=status_code,
    )


@router.get("/delete-account", response_class=HTMLResponse)
async def delete_account_get(request: Request, username: str = ""):
    return _delete_account_page(request, prefill_username=username)


@router.post("/delete-account", response_class=HTMLResponse)
async def delete_account_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
):
    from app.utils import account

    client_ip = request.client.host if request.client else "unknown"
    if _is_rate_limited(client_ip, "delete-account"):
        return _delete_account_page(request, 429, prefill_username=username,
                                    error="Too many attempts. Please wait 15 minutes.")
    async with conn.execute(
        "SELECT id, password_hash, is_admin FROM users WHERE LOWER(username) = LOWER(?)", (username.strip(),)
    ) as cur:
        row = await cur.fetchone()
    if not row or not _verify_password(password, row["password_hash"]):
        return _delete_account_page(request, 401, prefill_username=username, error="Invalid username or password")
    if row["is_admin"]:
        # It is made again from ADMIN_USERNAME at every start (app/main.py).
        return _delete_account_page(request, 403, prefill_username=username,
                                    error="This account runs the server, so it can't be deleted here.")

    await account.delete_account(conn, row["id"])
    response = _delete_account_page(request, deleted_id=row["id"])
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="strict", secure=True)
    return response


# ── Invite ────────────────────────────────────────────────────────────────────

async def _fetch_valid_invite(conn: aiosqlite.Connection, token: str) -> aiosqlite.Row:
    """Like _fetch_valid_token, but for the multi-use invite_tokens table:
    valid while uses_count < max_uses (not used_at IS NULL) and not expired."""
    async with conn.execute(
        "SELECT * FROM invite_tokens WHERE token = ? AND uses_count < max_uses"
        " AND expires_at > datetime('now','localtime')",
        (token,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="Invalid or expired invite link")
    return row


# Everyone can invite (2026-11-09). Members share small links: up to
# MEMBER_MAX_USES signups each, MEMBER_ACTIVE_LINKS at a time, and see only
# their own. Admins keep the old limits and see everyone's, with who made each.
MEMBER_MAX_USES = 5
MEMBER_ACTIVE_LINKS = 3
ADMIN_MAX_USES = 50
_PENDING = "i.uses_count < i.max_uses AND i.expires_at > datetime('now','localtime')"


async def _pending_invites(conn: aiosqlite.Connection, user, base: str) -> list[dict]:
    mine_only = "" if user["is_admin"] else " AND i.created_by = :uid"
    async with conn.execute(
        "SELECT i.token, i.created_at, i.expires_at, i.max_uses, i.uses_count, i.created_by, "
        "       u.username AS created_by_name "
        "FROM invite_tokens i LEFT JOIN users u ON u.id = i.created_by "
        f"WHERE {_PENDING}{mine_only} ORDER BY i.created_at DESC",
        {"uid": user["id"]},
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["url"] = f"{base}/invite/accept/{r['token']}"
        r["mine"] = r["created_by"] == user["id"]
        try:
            r["expires_label"] = datetime.strptime(r["expires_at"][:16], "%Y-%m-%d %H:%M").strftime("%a %b %-d")
        except (TypeError, ValueError):
            r["expires_label"] = (r["expires_at"] or "")[:10]
    return rows


def _invite_limits(user, pending: list[dict]) -> dict:
    if user["is_admin"]:
        return {"max_uses_cap": ADMIN_MAX_USES, "links_left": None}
    mine = sum(1 for r in pending if r["mine"])
    return {"max_uses_cap": MEMBER_MAX_USES, "links_left": max(0, MEMBER_ACTIVE_LINKS - mine)}


async def _invite_context(conn, request: Request, user, **extra) -> dict:
    base = public_base_url(request)
    pending = await _pending_invites(conn, user, base)
    return {"user": dict(user), "pending_invites": pending, "base_url": base,
            "is_admin": bool(user["is_admin"]), "member_active_links": MEMBER_ACTIVE_LINKS,
            **_invite_limits(user, pending), **extra}


@router.get("/invite", response_class=HTMLResponse)
async def invite_get(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    user=Depends(get_current_user),
):
    return templates.TemplateResponse(request, "invite.html", await _invite_context(conn, request, user))


@router.delete("/invite/{token}")
async def invite_delete(
    token: str,
    conn: aiosqlite.Connection = Depends(get_db),
    user=Depends(get_current_user),
):
    # A member can revoke only their own links; an admin any.
    if user["is_admin"]:
        cur = await conn.execute("DELETE FROM invite_tokens WHERE token = ?", (token,))
    else:
        cur = await conn.execute(
            "DELETE FROM invite_tokens WHERE token = ? AND created_by = ?", (token, user["id"]))
    await conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Invite not found")
    return Response(status_code=200)


@router.post("/invite")
async def invite_post(
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
    user=Depends(get_current_user),
    max_uses: int = Form(5, ge=1, le=ADMIN_MAX_USES),
):
    ctx = await _invite_context(conn, request, user)
    error = None
    if max_uses > ctx["max_uses_cap"]:
        error = f"A link can take up to {ctx['max_uses_cap']} signups."
    elif ctx["links_left"] == 0:
        error = (f"You already have {MEMBER_ACTIVE_LINKS} active links. "
                 "Revoke one, or wait for one to be used up or expire.")
    if error:
        # 200 so htmx swaps the message in; nothing was created.
        return render(request, "invite", {**ctx, "error": error, "max_uses": max_uses})

    token = secrets.token_urlsafe(32)
    await conn.execute(
        "INSERT INTO invite_tokens(token, created_by, expires_at, max_uses) "
        "VALUES (?, ?, datetime('now','localtime','+7 days'), ?)",
        (token, user["id"], max_uses),
    )
    await conn.commit()
    ctx = await _invite_context(conn, request, user)
    return render(request, "invite", {
        **ctx, "invite_url": f"{ctx['base_url']}/invite/accept/{token}", "max_uses": max_uses,
    })


@router.get("/invite/accept/{token}", response_class=HTMLResponse)
async def invite_accept_get(
    token: str,
    request: Request,
    conn: aiosqlite.Connection = Depends(get_db),
):
    await _fetch_valid_invite(conn, token)
    return templates.TemplateResponse(
        request, "invite_accept.html",
        {"token": token, "errors": {}, "form": {}},
    )


@router.post("/invite/accept/{token}")
async def invite_accept_post(
    token: str,
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    conn: aiosqlite.Connection = Depends(get_db),
):
    await _fetch_valid_invite(conn, token)

    email = email.strip().lower()
    errors = {}
    if not _USERNAME_RE.match(username):
        errors["username"] = "Username must be 3–30 characters: letters, numbers, underscores only"
    if not _EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address"
    if password_error := _password_error(password):
        errors["password"] = password_error
    elif password != password_confirm:
        errors["password_confirm"] = "Passwords do not match"
    # Login matches usernames case-insensitively, so "TestUser" next to an
    # existing "testuser" could never sign in (login finds the other row).
    if "username" not in errors:
        async with conn.execute(
            "SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)
        ) as cur:
            if await cur.fetchone():
                errors["username"] = "Username is already taken"

    if errors:
        return templates.TemplateResponse(
            request, "invite_accept.html",
            {"token": token, "errors": errors, "form": {"username": username, "email": email}},
            status_code=200,
        )

    hashed = _hash_password(password)
    try:
        async with write_tx(conn):
            await conn.execute(
                "INSERT INTO users(username, password_hash, is_admin, email) VALUES (?, ?, 0, ?)",
                (username, hashed, email),
            )
            update_cur = await conn.execute(
                "UPDATE invite_tokens "
                "SET uses_count = uses_count + 1, used_at = datetime('now','localtime') "
                "WHERE token = ? AND uses_count < max_uses AND expires_at > datetime('now','localtime')",
                (token,),
            )
            if update_cur.rowcount == 0:
                # Someone else claimed the last remaining slot between our
                # _fetch_valid_invite check and this update — raising rolls
                # back the user row so none is left without an invite behind it.
                raise HTTPException(status_code=400, detail="Invalid or expired invite link")
    except aiosqlite.IntegrityError as exc:
        msg = str(exc)
        if "email" in msg:
            errors["email"] = "An account with that email already exists"
        else:
            errors["username"] = "Username is already taken"
        return templates.TemplateResponse(
            request, "invite_accept.html",
            {"token": token, "errors": errors, "form": {"username": username, "email": email}},
            status_code=200,
        )

    return RedirectResponse(url=f"/login?username={username}", status_code=302)
