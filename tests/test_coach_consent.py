"""Nothing goes to Google to write a plan until the athlete agrees, and they can take it back."""
import pytest

from app.routes import coach
from app.utils import gemini

HTML = {"Accept": "text/html"}
PLAN = {"goal": "general", "days_per_week": 2}


@pytest.fixture(autouse=True)
def _no_real_calls(monkeypatch):
    async def fail(*a, **kw):
        raise gemini.GeminiError("not in tests")
    monkeypatch.setattr(gemini, "generate_json", fail)
    yield
    coach.forget_user(1)


async def test_no_plan_request_without_permission(client):
    r = await client.post("/coach/generate", json=PLAN)
    assert r.status_code == 403
    assert "permission" in r.json()["detail"]
    assert coach.active_job_id(1) is None
    assert "_maySendTraining = false" in (await client.get("/plan", headers=HTML)).text


async def test_agreeing_to_the_chat_is_not_agreeing_to_plans(client):
    await client.post("/coach/chat/ack")
    assert (await client.post("/coach/generate", json=PLAN)).status_code == 403


async def test_permission_allows_plans_until_withdrawn(client, db_conn):
    await client.post("/coach/chat/ack")
    assert (await client.post("/coach/consent")).status_code == 204
    assert "_maySendTraining = true" in (await client.get("/plan", headers=HTML)).text
    assert "Withdraw permission" in (await client.get("/settings", headers=HTML)).text
    assert (await client.post("/coach/generate", json=PLAN)).status_code == 202

    assert (await client.delete("/coach/consent")).status_code == 204
    coach.forget_user(1)
    assert (await client.post("/coach/generate", json=PLAN)).status_code == 403
    async with db_conn.execute("SELECT coach_chat_ack_at FROM user_settings WHERE user_id = 1") as cur:
        assert (await cur.fetchone())["coach_chat_ack_at"] is None
    assert "Withdraw permission" not in (await client.get("/settings", headers=HTML)).text
