"""Which kind of edit each video gets. Asked at the start of each video, saved in work/<clip>/mode.json.

The saved answer belongs to one file: the same video keeps it (fix rounds too), and a new or
replaced file is asked again. A video already transcribed before modes existed is a clean edit.
Stdlib only. start.py asks and saves.
"""
import importlib.util
from pathlib import Path

from common import load_json, save_json, work_dir

# name: (the number the user may type, button label, one line under it)
MODES = {"clean": ("1", "Clean edit", "Cuts and captions"),
         "effects": ("2", "Clean edit + effects", "Cuts, captions and effects you approve")}

ONLY_TWO = "Only these two are ready for now: Clean edit, or Clean edit + effects."


def effects_ready():
    """The two extra packages setup installs for effects."""
    return all(importlib.util.find_spec(m) is not None for m in ("cv2", "PIL"))


def fingerprint(clip):
    s = Path(clip).stat()
    return {"file": Path(clip).name, "size": s.st_size, "mtime": int(s.st_mtime)}


def saved(wd):
    """The mode saved for this work folder. "clean" when none was ever saved (the gates use this)."""
    mode = (load_json(Path(wd) / "mode.json") or {}).get("mode")
    return mode if mode in MODES else "clean"


def of(clip):
    """The mode of this video, or None when the user has to be asked."""
    wd = work_dir(clip)
    data = load_json(wd / "mode.json")
    if data:
        return data["mode"] if data.get("clip") == fingerprint(clip) and data.get("mode") in MODES else None
    return "clean" if (wd / "words.json").exists() else None


def parse(text):
    t = (text or "").strip().lower()
    for name, (number, label, _) in MODES.items():
        if t in (name, number, label.lower()):
            return name
    return None


def save(clip, mode):
    save_json(work_dir(clip) / "mode.json", {"mode": mode, "clip": fingerprint(clip)})


def window_text():
    """The question as one clickable window, for Claude."""
    L = ["One AskUserQuestion window, texts exactly as written (label | description).",
         "The part after -> is never shown.", "",
         "[Edit] What kind of edit do you want?"]
    L += [f"  {label} | {desc} -> {number}" for number, label, desc in MODES.values()]
    L.append(f"Anything typed under Other: say \"{ONLY_TWO}\" and ask again.")
    return "\n".join(L)
