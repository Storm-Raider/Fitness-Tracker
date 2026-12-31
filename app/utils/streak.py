from datetime import date, timedelta


def max_streak(workout_dates: list[str]) -> int:
    """Return the longest consecutive-day run across all history. No today-guard."""
    if not workout_dates:
        return 0
    unique = sorted({d for d in workout_dates})
    current_run = 1
    best_run = 1
    for i in range(1, len(unique)):
        if date.fromisoformat(unique[i]) - date.fromisoformat(unique[i - 1]) == timedelta(days=1):
            current_run += 1
            best_run = max(best_run, current_run)
        else:
            current_run = 1
    return best_run
