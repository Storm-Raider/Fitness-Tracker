"""Deleting an account and everything stored for it."""
import logging

import aiosqlite

from app.db import write_tx
from app.routes import coach, oura as oura_routes, rest_alert
from app.utils import backup, oura_sync
from app.utils.training_profile import invalidate_profile

# Rows that belong to someone through a column not called user_id.
_OWNED_BY = {"invite_tokens": "created_by"}


async def _owner_columns(conn: aiosqlite.Connection) -> list[tuple[str, str]]:
    """Every (table, column) that says whose row it is, read from the live schema so a
    table added later is covered without anyone remembering this file."""
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
        tables = [r["name"] for r in await cur.fetchall()]
    owned = []
    for table in tables:
        async with conn.execute(f'PRAGMA table_info("{table}")') as cur:
            columns = {r["name"] for r in await cur.fetchall()}
        column = _OWNED_BY.get(table, "user_id")
        if column in columns:
            owned.append((table, column))
    return owned


async def delete_account(conn: aiosqlite.Connection, uid: int) -> None:
    """Remove the user and all their rows, for good. Exercises they added stay: the
    library is shared and doesn't record who added what."""
    # Oura first, while the token is still here to revoke. Oura being down must not
    # keep someone from deleting their account.
    try:
        await oura_sync.disconnect(conn, oura_routes.http_client(), uid, keep_data=False)
    except Exception:
        logging.warning("account: could not disconnect Oura for uid=%d", uid, exc_info=True)
    coach.forget_user(uid)
    rest_alert.forget_user(uid)

    owned = await _owner_columns(conn)
    async with write_tx(conn):
        # The tables point at each other; check the references once, at COMMIT.
        await conn.execute("PRAGMA defer_foreign_keys = ON")
        for table, column in owned:
            await conn.execute(f'DELETE FROM "{table}" WHERE "{column}" = ?', (uid,))
        await conn.execute("DELETE FROM users WHERE id = ?", (uid,))
    invalidate_profile(uid)


def backup_days() -> int:
    """About how long a deleted account can live on in the backups (one is made a day)."""
    cfg = backup.settings(backup.db_path())
    return max(cfg["keep"], cfg["mirror_keep"] if cfg["mirror_dir"] else 0)
