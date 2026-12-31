import pytest


@pytest.mark.asyncio
async def test_dashboard_renders(client):
    resp = await client.get("/", headers={"Accept": "text/html"})
    assert resp.status_code == 200
    assert "Zenkai" in resp.text


@pytest.mark.asyncio
async def test_dashboard_json_response(client):
    resp = await client.get("/")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_dashboard_blocks_present(client):
    """Home (2026-10-31 redesign): the strength story, Today with one way in,
    This week, and the way to the rest in Analytics."""
    resp = await client.get("/", headers={"Accept": "text/html"})
    assert resp.status_code == 200
    assert 'id="story-title"' in resp.text
    assert ">Today" in resp.text and "This week" in resp.text
    assert 'href="/analytics"' in resp.text
    # Removed in the #26 declutter and again in the redesign — must NOT come back.
    assert "Total workouts" not in resp.text
    assert "All-time volume" not in resp.text


@pytest.mark.asyncio
async def test_weekly_goal_can_be_changed_and_removed_from_home(client):
    async def home():
        return (await client.get("/", headers={"Accept": "text/html"})).text

    page = await home()
    assert "Set a weekly goal" in page and 'onclick="removeGoal()"' not in page
    await client.post("/settings/goal", json={"sessions": 5})
    page = await home()
    assert "Change weekly goal" in page and 'max="14" value="5"' in page and 'onclick="removeGoal()"' in page
    await client.delete("/settings/goal")
    assert "Set a weekly goal" in await home()
