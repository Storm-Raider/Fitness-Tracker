import asyncio
import os

# Set auth env vars before importing app modules that read them at import time.
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "admin-password-for-tests")
os.environ.setdefault("APP_SECRET", "a" * 32)
os.environ.setdefault("SESSION_DAYS", "30")

import bcrypt
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from itsdangerous import URLSafeTimedSerializer

from app.main import app
from app.db import open_db, set_db, clear_db
from app.routes import coach
from app.utils import coach_budget
from app.routes.auth import COOKIE_NAME, _SALT
from app.routes.workouts import set_http_client

TEST_USERNAME = "testuser"
TEST_PASSWORD = "test-password"


def _hash_test(password: str) -> str:
    # rounds=4 is the bcrypt minimum — fast for tests
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()


import secrets as _secrets

def _test_session_token(user_id: int = 1, sid: str | None = None) -> str:
    secret = os.environ["APP_SECRET"]
    return URLSafeTimedSerializer(secret, salt=_SALT).dumps(
        {"user_id": user_id, "sid": sid or "test-sid"}
    )


async def _seed_session(conn, user_id: int, sid: str = "test-sid") -> None:
    """Insert a server-side session row so the auth middleware accepts the cookie."""
    await conn.execute(
        "INSERT OR REPLACE INTO sessions(id, user_id, expires_at) "
        "VALUES (?, ?, datetime('now','localtime','+30 days'))",
        (sid, user_id),
    )
    await conn.commit()


_TEMPLATE_DB: str | None = None


def _template_db() -> str:
    """A database open_db initialised once per test run (schema, migrations and the
    903-exercise seed). Each test copies it instead of seeding its own: seeding cost
    ~0.14 s a test here and several times that on the Pi, whose deploy runs this suite."""
    global _TEMPLATE_DB
    if _TEMPLATE_DB is None:
        import asyncio
        import atexit
        import shutil
        import tempfile
        import threading
        tmp = tempfile.mkdtemp(prefix="zenkai-test-db-")
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, "template.db")

        async def build():
            conn = await open_db(path)
            await conn.close()          # closing the last connection checkpoints the WAL
        # Its own thread and loop: a pytest-asyncio loop may already be running here.
        t = threading.Thread(target=lambda: asyncio.run(build()))
        t.start(); t.join()
        if not os.path.exists(path):
            raise RuntimeError("could not build the template test database")
        _TEMPLATE_DB = path
    return _TEMPLATE_DB


@pytest_asyncio.fixture
async def db_conn():
    coach_budget.reset()      # loop-bound asyncio state and the in-memory daily counter
    conn = await open_db(":memory:", copy_from=_template_db())
    set_db(conn)
    yield conn
    await conn.close()
    clear_db()
    coach_budget.reset()
    # A job the test left waiting keeps the lock on this test's event loop, and every
    # later plan test then fails (seen on a busy machine).
    coach._GEN_LOCK = asyncio.Lock()


@pytest_asyncio.fixture
async def db(db_conn):
    """Alias so tests can request 'db' instead of 'db_conn'."""
    yield db_conn


@pytest_asyncio.fixture(autouse=True)
async def seed_test_user(db_conn):
    """Insert the primary test user (id=1) into every test's in-memory DB."""
    hashed = _hash_test(TEST_PASSWORD)
    await db_conn.execute(
        "INSERT INTO users(id, username, password_hash, is_admin) VALUES (1, ?, ?, 0)",
        (TEST_USERNAME, hashed),
    )
    await db_conn.commit()


@pytest_asyncio.fixture
async def coach_agreed(db_conn, seed_test_user):
    """User 1 agreed that plans send training to Google (tests/test_coach_consent.py)."""
    await db_conn.execute(
        "INSERT INTO user_settings(user_id, coach_plan_ack_at) VALUES (1, '2026-01-01 00:00:00')")


@pytest_asyncio.fixture
async def client(db_conn, seed_test_user):
    await _seed_session(db_conn, user_id=1, sid="test-sid-1")
    set_http_client(None)
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        cookies={COOKIE_NAME: _test_session_token(user_id=1, sid="test-sid-1")},
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def anon_client(db_conn, seed_test_user):
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def admin_user(db_conn, seed_test_user):
    """Insert an admin user (id=3) for admin-only endpoint tests."""
    hashed = _hash_test("admin-password")
    await db_conn.execute(
        "INSERT INTO users(id, username, password_hash, is_admin) VALUES (3, 'adminuser', ?, 1)",
        (hashed,),
    )
    await db_conn.commit()
    return {"id": 3, "username": "adminuser"}


@pytest_asyncio.fixture
async def admin_client(db_conn, admin_user):
    await _seed_session(db_conn, user_id=3, sid="test-sid-3")
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        cookies={COOKIE_NAME: _test_session_token(user_id=3, sid="test-sid-3")},
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def user_b(db_conn, seed_test_user):
    """Insert a second user (id=2) for isolation tests."""
    hashed = _hash_test("password-b")
    await db_conn.execute(
        "INSERT INTO users(id, username, password_hash, is_admin) VALUES (2, 'userb', ?, 0)",
        (hashed,),
    )
    await db_conn.commit()
    return {"id": 2, "username": "userb"}


@pytest_asyncio.fixture
async def user_b_client(db_conn, user_b):
    await _seed_session(db_conn, user_id=2, sid="test-sid-2")
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        cookies={COOKIE_NAME: _test_session_token(user_id=2, sid="test-sid-2")},
    ) as ac:
        yield ac
