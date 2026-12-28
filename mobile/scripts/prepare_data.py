#!/usr/bin/env python3
"""Copy what the app shares with the server into public/: the exercise library, the
built-in routines, the photos, the font and the icons. app/ stays the one place they
are edited; public/ is generated and not committed."""
import importlib.util
import json
import shutil
from pathlib import Path

MOBILE = Path(__file__).resolve().parent.parent
APP = MOBILE.parent / "app"
OUT = MOBILE / "public"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, APP / "data" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def split(text) -> list[str]:
    if isinstance(text, list):
        return text
    return [m.strip() for m in (text or "").split(",") if m.strip()]


def main() -> None:
    curated = {e["name"]: e for e in load("exercises").EXERCISES}
    library = json.loads((APP / "data" / "exercise_db.json").read_text())["exercises"]
    exercises = []
    for ex in library:
        base = curated.get(ex["name"], {}) if ex["source"] == "curated" else ex
        exercises.append({
            "name": ex["name"],
            "category": base["category"],
            "equipment": base["equipment"],
            "muscles": split(base.get("muscle_primary")),
            "also": split(base.get("muscle_secondary")),
            "cue": base.get("cue", ""),
            "timed": base.get("log_type") == "time",
            "common": ex["tier"] == 1,
            "level": ex.get("level") or "",
            "steps": ex.get("instructions") or [],
            "photos": [p.removeprefix("/static/") for p in ex.get("images") or []],
        })
    names = {e["name"] for e in exercises}
    missing = set(curated) - names
    if missing:
        raise SystemExit(f"curated exercises missing from exercise_db.json: {sorted(missing)}")
    routines = [{"name": r["name"], "exercises": [n for n in r["exercises"] if n in names]}
                for r in load("routines").ROUTINES]

    OUT.mkdir(exist_ok=True)
    (OUT / "library.json").write_text(
        json.dumps({"exercises": exercises, "routines": routines}, ensure_ascii=False, separators=(",", ":")))
    shutil.copytree(APP / "static" / "exercises", OUT / "exercises", dirs_exist_ok=True)
    shutil.copytree(APP / "static" / "fonts", OUT / "fonts", dirs_exist_ok=True)
    shutil.copy(APP / "static" / "favicon-32.png", OUT / "favicon-32.png")
    print(f"library.json: {len(exercises)} exercises, {len(routines)} routines")


if __name__ == "__main__":
    main()
