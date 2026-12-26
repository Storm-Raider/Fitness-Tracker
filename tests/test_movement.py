"""Movement kinds behind the "Machine taken?" list in a session."""
import pytest

from app.utils.movement import is_substitute, movement


@pytest.mark.parametrize("name, muscles, kind", [
    ("Leg Press Calf Raise", {"Legs"}, "calves:raise"),
    ("Leg Press", {"Legs"}, "quads:squat"),
    ("Seated Leg Curl", {"Legs"}, "hips:curl"),
    ("Barbell Curl", {"Biceps"}, "biceps:curl"),
    ("Straight-Arm Pulldown", {"Back"}, "back:pullover"),
    ("Chin-up", {"Back", "Biceps"}, "back:pulldown"),
    ("Dip", {"Chest", "Triceps"}, "chest:press"),
    ("Upright Row", {"Shoulders"}, "shoulders:side"),
    ("Reverse Crunch", {"Abs"}, "abs:raise"),
    ("Side Plank", {"Abs"}, "abs:side"),
    ("My Own Thing", {"Legs"}, None),
    ("Leg Press", set(), None),
])
def test_movement(name, muscles, kind):
    assert movement(name, muscles) == kind


def test_stretches_cardio_and_olympic_lifts_are_not_substitutes():
    assert not any(map(is_substitute, ("Mobility", "Cardio", "Olympic")))
    assert is_substitute("Push") and is_substitute(None)


async def test_the_session_list_carries_what_a_swap_needs(client):
    items = {e["name"]: e for e in (await client.get("/api/exercises")).json()["exercises"]}
    assert items["Leg Extension"]["movement"] == "quads:extension"
    assert items["Leg Extension"]["equipment"] == "Machine" and items["Leg Extension"]["is_substitute"]
    # A family per common strength exercise, or the list falls back to "same muscle".
    unknown = [n for n, e in items.items() if e["tier"] == 1 and e["is_substitute"] and not e["movement"]]
    assert set(unknown) <= {"Box Jump", "Burpee", "Medicine Ball Slam", "Mountain Climber", "Turkish Get-up"}, unknown
