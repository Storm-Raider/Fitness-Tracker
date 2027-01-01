"""The routines every user sees, in the order the Routines page shows them.

Each exercise is (name in the library, sets, reps, rest in seconds). "30-45s" is a
timed hold. A routine is known by its name: renaming one replaces it at the next
start (app/db.py)."""

GROUPS = [
    {
        "name": "Full Body",
        "about": "Two days to alternate, 3 sessions a week. Good for beginners.",
        "routines": [
            {"name": "Full Body A", "exercises": [
                ("Back Squat", 3, "5-8", 150),
                ("Bench Press", 3, "5-8", 150),
                ("Seated Cable Row", 3, "8-10", 120),
                ("Leg Curl", 2, "10-12", 90),
                ("Lateral Raise", 2, "12-15", 60),
                ("Plank", 2, "30-45s", 60),
            ]},
            {"name": "Full Body B", "exercises": [
                ("Romanian Deadlift", 3, "6-8", 150),
                ("Overhead Press", 3, "5-8", 150),
                ("Lat Pulldown", 3, "8-10", 120),
                ("Leg Press", 3, "8-10", 120),
                ("Incline Dumbbell Press", 2, "8-10", 120),
                ("Cable Crunch", 2, "10-15", 60),
            ]},
        ],
    },
    {
        "name": "Push, Pull, Legs",
        "about": "3 sessions a week, or 6 if you run it twice. For lifters with some experience.",
        "routines": [
            {"name": "Push", "exercises": [
                ("Bench Press", 4, "6-8", 150),
                ("Overhead Press", 3, "6-8", 150),
                ("Incline Dumbbell Press", 3, "8-10", 120),
                ("Lateral Raise", 3, "12-15", 60),
                ("Tricep Pushdown", 3, "10-12", 60),
                ("Overhead Tricep Extension", 2, "12-15", 60),
            ]},
            {"name": "Pull", "exercises": [
                ("Pull-up", 4, "6-8", 150),
                ("Barbell Row", 3, "6-8", 150),
                ("Chest-Supported Row", 3, "8-10", 120),
                ("Face Pull", 3, "12-15", 60),
                ("Barbell Curl", 3, "8-10", 90),
                ("Hammer Curl", 2, "10-12", 60),
            ]},
            {"name": "Legs", "exercises": [
                ("Back Squat", 4, "5-8", 180),
                ("Romanian Deadlift", 3, "8-10", 150),
                ("Leg Press", 3, "10-12", 120),
                ("Leg Curl", 3, "10-12", 90),
                ("Calf Raise", 3, "10-15", 60),
                ("Cable Crunch", 3, "10-15", 60),
            ]},
        ],
    },
    {
        "name": "Upper and Lower",
        "about": "4 sessions a week. For lifters with some experience.",
        "routines": [
            {"name": "Upper A", "exercises": [
                ("Bench Press", 4, "5-8", 150),
                ("Barbell Row", 4, "6-8", 150),
                ("Overhead Press", 3, "8-10", 120),
                ("Lat Pulldown", 3, "8-10", 120),
                ("Face Pull", 2, "12-15", 60),
                ("Tricep Pushdown", 2, "10-12", 60),
            ]},
            {"name": "Lower A", "exercises": [
                ("Back Squat", 4, "5-8", 180),
                ("Romanian Deadlift", 3, "8-10", 150),
                ("Leg Curl", 3, "10-12", 90),
                ("Calf Raise", 3, "10-15", 60),
                ("Cable Crunch", 3, "10-15", 60),
            ]},
            {"name": "Upper B", "exercises": [
                ("Pull-up", 4, "6-8", 150),
                ("Incline Dumbbell Press", 4, "8-10", 120),
                ("Seated Cable Row", 3, "8-10", 120),
                ("Lateral Raise", 3, "12-15", 60),
                ("Incline Dumbbell Curl", 3, "10-12", 60),
                ("Overhead Tricep Extension", 3, "10-12", 60),
            ]},
            {"name": "Lower B", "exercises": [
                ("Deadlift", 3, "3-5", 180),
                ("Leg Press", 3, "8-10", 120),
                ("Bulgarian Split Squat", 3, "8-10", 120),
                ("Seated Leg Curl", 3, "10-12", 90),
                ("Seated Calf Raise", 3, "12-15", 60),
                ("Hanging Knee Raise", 3, "10-15", 60),
            ]},
        ],
    },
    {
        "name": "Strength",
        "about": "Two days to alternate, 3 sessions a week. For lifters who know the main lifts.",
        "routines": [
            {"name": "Strength A", "exercises": [
                ("Back Squat", 5, "3-5", 180),
                ("Bench Press", 5, "3-5", 180),
                ("Barbell Row", 4, "5-6", 150),
                ("Plank", 3, "30-45s", 60),
            ]},
            {"name": "Strength B", "exercises": [
                ("Deadlift", 3, "3-5", 180),
                ("Overhead Press", 5, "3-5", 180),
                ("Pull-up", 4, "5-6", 150),
                ("Cable Crunch", 3, "10-12", 60),
            ]},
        ],
    },
    {
        "name": "Dumbbells only",
        "about": "Two days to alternate, 3 sessions a week. Needs dumbbells and a bench.",
        "routines": [
            {"name": "Dumbbell A", "exercises": [
                ("Bulgarian Split Squat", 3, "8-10", 120),
                ("Dumbbell Bench Press", 3, "8-10", 120),
                ("Dumbbell Row", 3, "8-10", 120),
                ("Single-Leg Romanian Deadlift", 3, "8-10", 90),
                ("Lateral Raise", 2, "12-15", 60),
                ("Overhead Tricep Extension", 2, "10-12", 60),
            ]},
            {"name": "Dumbbell B", "exercises": [
                ("Reverse Lunge", 3, "8-10", 120),
                ("Seated Dumbbell Press", 3, "8-10", 120),
                ("Chest-Supported Row", 3, "8-10", 120),
                ("Dumbbell Hip Thrust", 3, "10-12", 90),
                ("Incline Dumbbell Press", 2, "8-10", 120),
                ("Hammer Curl", 2, "10-12", 60),
            ]},
        ],
    },
    {
        "name": "Single sessions",
        "about": "One-off sessions for any level. Home Bodyweight needs a pull-up bar.",
        "routines": [
            {"name": "Home Bodyweight", "exercises": [
                ("Push-up", 3, "8-15", 90),
                ("Chin-up", 3, "5-8", 120),
                ("Lunge", 3, "10-15", 90),
                ("Pike Push-up", 2, "6-10", 90),
                ("Glute Bridge", 3, "12-15", 60),
                ("Dead Bug", 2, "10-15", 60),
            ]},
            {"name": "Chest & Triceps", "exercises": [
                ("Bench Press", 4, "6-8", 150),
                ("Incline Dumbbell Press", 3, "8-10", 120),
                ("Cable Fly", 3, "12-15", 60),
                ("Skull Crusher", 3, "10-12", 60),
                ("Tricep Pushdown", 3, "12-15", 60),
            ]},
            {"name": "Back & Biceps", "exercises": [
                ("Pull-up", 4, "6-8", 150),
                ("Barbell Row", 3, "6-8", 150),
                ("Seated Cable Row", 3, "8-10", 120),
                ("Face Pull", 3, "12-15", 60),
                ("Barbell Curl", 3, "8-10", 90),
                ("Hammer Curl", 2, "10-12", 60),
            ]},
            {"name": "Shoulders & Arms", "exercises": [
                ("Seated Dumbbell Press", 3, "8-10", 120),
                ("Lateral Raise", 3, "12-15", 60),
                ("Rear Delt Fly", 3, "12-15", 60),
                ("Barbell Curl", 3, "8-10", 90),
                ("Skull Crusher", 3, "10-12", 60),
                ("Hammer Curl", 2, "10-12", 60),
                ("Tricep Pushdown", 2, "12-15", 60),
            ]},
            {"name": "Glutes & Legs", "exercises": [
                ("Hip Thrust", 4, "6-8", 150),
                ("Romanian Deadlift", 3, "8-10", 150),
                ("Bulgarian Split Squat", 3, "8-10", 120),
                ("Seated Leg Curl", 3, "10-12", 90),
                ("Abductor Machine", 3, "12-15", 60),
                ("Calf Raise", 3, "10-15", 60),
            ]},
            {"name": "Core", "exercises": [
                ("Cable Crunch", 3, "10-15", 60),
                ("Hanging Knee Raise", 3, "10-15", 60),
                ("Pallof Press", 3, "10-12", 60),
                ("Side Plank", 2, "30-45s", 60),
            ]},
        ],
    },
]

ROUTINES = [r for g in GROUPS for r in g["routines"]]
