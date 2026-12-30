"""Rest alerts: a notification when a rest ends while the phone is locked.

iOS pauses the page's countdown when the screen locks, so the server keeps time
too: the page (static/rest_alert.js) says when a rest starts, changes or is
skipped, and withdraws the alert when it is on screen to beep itself.

Waiting alerts live in memory only. A restart in the middle of a rest loses that
one alert; the next set starts a new one.
"""
import asyncio
import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.routes.auth import get_current_user
from app.utils import webpush

log = logging.getLogger(__name__)
router = APIRouter()

MAX_PER_USER = 10        # devices with an alert waiting at the same time
TTL = 60                 # a "rest over" that couldn't be delivered for a minute is stale

_client: httpx.AsyncClient | None = None
_waiting: dict[tuple[int, str], asyncio.Task] = {}   # (uid, endpoint) -> the alert
_last_seq: dict[tuple[int, str], int] = {}           # newest request seen from that device
_gone: set[str] = set()                              # endpoints the push service gave up on


def set_http_client(client: httpx.AsyncClient | None) -> None:
    global _client
    _client = client


def cancel_all() -> None:
    for task in _waiting.values():
        task.cancel()
    _waiting.clear()
    _last_seq.clear()
    _gone.clear()


def forget_user(uid: int) -> None:
    """Drop the user's waiting alerts (their account is being deleted)."""
    for who in [w for w in _waiting if w[0] == uid]:
        _cancel(who)
    for who in [w for w in _last_seq if w[0] == uid]:
        del _last_seq[who]


class Device(BaseModel):
    endpoint: str = Field(max_length=1000)
    # Counts up on the device, so requests that arrive out of order don't undo a newer one.
    seq: int = Field(ge=0)

    @field_validator("endpoint")
    @classmethod
    def _known_service(cls, v: str) -> str:
        if not webpush.allowed_endpoint(v):
            raise ValueError("not a known push service")
        return v


class Alert(Device):
    p256dh: str = Field(max_length=100)
    auth: str = Field(max_length=40)
    key: str = Field(max_length=100)       # the server key the device subscribed with
    seconds: float = Field(ge=0, le=900)
    title: str = Field(min_length=1, max_length=60)
    body: str = Field(default="", max_length=200)
    path: str = Field(default="/", max_length=200, pattern=r"^/([A-Za-z0-9_-][A-Za-z0-9/_-]*)?$")


def _is_stale(who: tuple[int, str], seq: int) -> bool:
    if seq <= _last_seq.get(who, -1):
        return True
    _last_seq.pop(who, None)       # re-insert at the end: the oldest is dropped first
    _last_seq[who] = seq
    while len(_last_seq) > 500:
        del _last_seq[next(iter(_last_seq))]
    return False


def _cancel(who: tuple[int, str]) -> None:
    task = _waiting.pop(who, None)
    if task:
        task.cancel()


async def _deliver(who: tuple[int, str], alert: Alert) -> None:
    await asyncio.sleep(alert.seconds)
    # From here on it is being sent; a cancel arriving now must not cut it off halfway.
    if _waiting.get(who) is asyncio.current_task():
        del _waiting[who]
    if _client is None:
        return
    try:
        status = await webpush.send(
            _client, alert.endpoint, alert.p256dh, alert.auth,
            {"title": alert.title, "body": alert.body, "path": alert.path}, ttl=TTL)
    except Exception as exc:       # no internet, or a push service having a bad day
        log.warning("rest alert not sent: %s", type(exc).__name__)
        return
    if status in (404, 410):
        if len(_gone) > 500:
            _gone.clear()
        _gone.add(alert.endpoint)
    elif status >= 300:
        log.warning("rest alert refused by the push service: %s", status)


@router.get("/api/rest-alert/key")
async def rest_alert_key(_user=Depends(get_current_user)):
    return {"key": webpush.public_key()}


@router.post("/api/rest-alert", status_code=202)
async def set_rest_alert(alert: Alert, user=Depends(get_current_user)):
    """Alert this device in `seconds`, replacing the one it had waiting."""
    # 410: this subscription can't work any more, the page drops it.
    if alert.key.rstrip("=") != webpush.public_key() or alert.endpoint in _gone:
        raise HTTPException(status_code=410, detail="Turn rest alerts on again")
    try:
        webpush.encrypt(b"", alert.p256dh, alert.auth)
    except ValueError:
        raise HTTPException(status_code=422, detail="Bad subscription keys")
    who = (user["id"], alert.endpoint)
    if _is_stale(who, alert.seq):
        return {"status": "superseded"}
    _cancel(who)
    mine = [w for w in _waiting if w[0] == user["id"]]
    if len(mine) >= MAX_PER_USER:
        _cancel(mine[0])
    _waiting[who] = asyncio.create_task(_deliver(who, alert))
    return {"status": "waiting"}


@router.post("/api/rest-alert/cancel", status_code=204)
async def cancel_rest_alert(device: Device, user=Depends(get_current_user)):
    who = (user["id"], device.endpoint)
    if not _is_stale(who, device.seq):
        _cancel(who)
