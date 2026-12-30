"""What kind of movement an exercise is, read from its name and primary muscles.

"Legs" covers a squat, a leg curl and a calf raise, so muscle alone is too coarse to
suggest a replacement when a machine is taken. The part before the colon is the family:
a leg extension ("quads:extension") is best replaced by another one, and failing that by
a squat ("quads:squat") rather than a leg curl."""
import re

# Per muscle: (words in the name, movement). The first match wins, so the more
# specific words come first ("Leg Press Calf Raise" is a calf raise).
_RULES = {
    "Chest": [
        (r"fly|pec deck|crossover|squeeze", "chest:fly"),
        (r"press|push[- ]?up|\bdips?\b", "chest:press"),
    ],
    "Back": [
        (r"straight[- ]arm|pullover", "back:pullover"),
        (r"pull[- ]?down|pull[- ]?up|chin[- ]?up|\bchin\b", "back:pulldown"),
        (r"shrug", "traps:shrug"),
        (r"\brows?\b", "back:row"),
        (r"deadlift|good morning|rack pull|extension", "hips:hinge"),
    ],
    "Legs": [
        (r"calf|calves", "calves:raise"),
        (r"abduct|fire hydrant", "outer thigh:raise"),
        (r"adduct|copenhagen", "inner thigh:squeeze"),
        (r"leg curl|hamstring curl|nordic|glute[- ]ham", "hips:curl"),
        (r"deadlift|good morning|pull[- ]through|swing|rack pull", "hips:hinge"),
        (r"hip thrust|glute bridge|frog pump|kickback|donkey kick", "hips:thrust"),
        (r"leg extension|sissy|wall sit", "quads:extension"),
        (r"lunge|split squat|step[- ]?up|pistol|single[- ]leg", "quads:lunge"),
        (r"squat|leg press|thruster|sled push", "quads:squat"),
    ],
    "Shoulders": [
        (r"rear delt|reverse fly|face pull|pull[- ]apart|\brear\b", "shoulders:rear"),
        (r"lateral raise|side raise|upright row", "shoulders:side"),
        (r"front raise", "shoulders:front"),
        (r"shrug", "traps:shrug"),
        (r"press|pike|handstand", "shoulders:press"),
    ],
    "Biceps": [
        (r"hammer|reverse|zottman", "biceps:hammer"),
        (r"curl", "biceps:curl"),
    ],
    "Triceps": [
        (r"push[- ]?down|kickback|extension|skull|lying triceps", "triceps:extension"),
        (r"press|\bdips?\b|push[- ]?up", "triceps:press"),
    ],
    "Forearms": [
        (r"wrist|curl", "forearms:wrist"),
        (r"carry|walk|hold|grip|pinch", "forearms:grip"),
    ],
    "Abs": [
        (r"twist|woodchop|side bend|oblique|side plank", "abs:side"),
        (r"plank|hold|dead bug|roll[- ]?out|wheel|pallof|l-sit", "abs:brace"),
        (r"leg raise|knee raise|flutter|toes|reverse crunch|v-up|dragon|leg pull", "abs:raise"),
        (r"crunch|sit[- ]?up", "abs:crunch"),
    ],
}
_RULES = {m: [(re.compile(rx, re.I), kind) for rx, kind in rules] for m, rules in _RULES.items()}

# Never offered in place of a strength exercise.
_NOT_A_SUBSTITUTE = {"Mobility", "Cardio", "Olympic"}


def movement(name: str, primary_muscles) -> str | None:
    """'family:movement', or None when the name doesn't say."""
    for muscle, rules in _RULES.items():
        if muscle in primary_muscles:
            for rx, kind in rules:
                if rx.search(name):
                    return kind
    return None


def is_substitute(category: str | None) -> bool:
    return category not in _NOT_A_SUBSTITUTE
