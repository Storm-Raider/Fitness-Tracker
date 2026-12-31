"""The muscle palette avoids the reserved colours and reads on the white card."""

from app.utils.charts import MUSCLE_COLORS

INK, ORANGE, AMBER, CARD = "#141414", "#ff5a1f", "#8c5a00", "#ffffff"


def _lum(hex_: str) -> float:
    def ch(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(int(hex_[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_muscle_palette_is_distinct_and_avoids_reserved_roles():
    colours = [c.lower() for c in MUSCLE_COLORS.values()]
    assert len(MUSCLE_COLORS) == 8 and len(set(colours)) == 8
    assert not {ORANGE, AMBER, INK} & set(colours)


def test_muscle_marks_read_on_the_white_card():
    # dataviz contrast check: every mark >= 3:1 against #ffffff (the old
    # dark-surface palette had five muscles below 3:1 on white)
    for muscle, colour in MUSCLE_COLORS.items():
        assert _contrast(colour, CARD) >= 3.0, muscle


async def test_the_muscle_map_gets_the_same_colours(client, db):
    w = (await client.post("/workouts", json={})).json()["id"]
    html = (await client.get(f"/workouts/{w}", headers={"Accept": "text/html"})).text
    assert '"Chest": "' + MUSCLE_COLORS["Chest"] + '"' in html
    assert "'Chest':     '#4f9cf9'" not in html
