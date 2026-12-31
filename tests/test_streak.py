from app.utils.streak import max_streak


def test_max_streak_empty():
    assert max_streak([]) == 0


def test_max_streak_single():
    assert max_streak(["2026-01-01"]) == 1


def test_max_streak_all_consecutive():
    assert max_streak(["2020-06-01", "2020-06-02", "2020-06-03"]) == 3


def test_max_streak_gap_resets():
    assert max_streak(["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-10"]) == 3
