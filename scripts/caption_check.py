"""Each video: the saved caption position and look, on a still from that video, and the saved speed,
in one window: keep or change each. The answers are saved in work/<clip>/captions_ok.json for exactly
these settings and are part of the plan's ok, so a later change to the captions or the speed needs new
answers and a new ok.

find_cuts.py prints the window with the cut plan. review.py captions keep and review.py speed
keep|<speed> record the answers.
"""
import hashlib
import json
import time
from pathlib import Path

from common import clip_name, load_json, load_style, rel, save_json, work_dir

FILE = "captions_ok.json"
SHOWN = ("mode", "position", "size", "words_per_card", "text_colour", "highlight_colour", "uppercase", "font")
SPEEDS = ((1.0, "Natural 1.0", "Your own pace"), (1.1, "Snappy 1.1", "A little faster"),
          (1.2, "Fast 1.2", "Faster still"))


def key(style=None):
    cap = (style or load_style())["captions"]
    return hashlib.md5(json.dumps({k: cap.get(k) for k in SHOWN}, sort_keys=True).encode()).hexdigest()


def _data(wd):
    return load_json(Path(wd) / FILE) or {}


def open_items(wd):
    """What this video still needs an answer for: "captions", "speed" (the saved settings, as they are now)."""
    data, style = _data(wd), load_style()
    out = [] if data.get("key") == key(style) else ["captions"]
    return out + ([] if data.get("speed") == float(style["speed"]) else ["speed"])


def answered(wd):
    """A key of the captions and speed the user said keep to for this video, while they are still the
    saved ones. None while either is not answered."""
    if open_items(wd):
        return None
    style = load_style()
    return hashlib.md5(f"{key(style)} {float(style['speed'])}".encode()).hexdigest()


def _save(wd, **change):
    data = _data(wd)
    data.update(change, at=time.strftime("%Y-%m-%d %H:%M"))
    save_json(Path(wd) / FILE, data)


def keep(wd):
    _save(wd, key=key())


def keep_speed(wd):
    _save(wd, speed=float(load_style()["speed"]))


def speed_name(speed):
    return next((name.lower() for v, name, _ in SPEEDS if v == speed), str(speed))


def describe(style):
    cap = style["captions"]
    if cap["mode"] == "off":
        return "Captions are off"
    hi = cap.get("highlight_colour")
    return (f"Your captions: {cap['position']}, {cap['size']}, {cap['words_per_card']} words at a time, "
            f"{'box' if cap['mode'] == 'box' else 'outline'}, text {cap['text_colour']}"
            + (f", spoken word {hi}" if hi else "") + ("" if not cap.get("uppercase") else ", capitals"))


def picture(clip):
    """The still with the saved settings, made from this video. Returns the small copy for the chat."""
    import preview_captions
    preview_captions.make(clip, final=True, open_it=False)
    return work_dir(clip) / f"{clip_name(clip)}-captions-final-chat.jpg"


def lines(clip):
    """The window, for Claude: the questions still open for this video. Empty when both are answered."""
    wd = work_dir(clip)
    todo = open_items(wd)
    if not todo:
        return []
    style = load_style()
    L = [""]
    if "captions" in todo and style["captions"]["mode"] != "off":
        L.append(f"Picture (read it, show it): {rel(picture(clip))}")
    L += [f"One AskUserQuestion window with {len(todo)} question{'s' if len(todo) > 1 else ''}, texts exactly as "
          "written (label | description).", "The part after -> is never shown."]
    if "captions" in todo:
        L += [f"[Captions] {describe(style)} for this video. Keep them or change them?",
              "  Keep | Use them for this video -> review.py captions keep",
              "  Change | Change position, size or look -> ask the matching settings questions, then choices.py "
              "set, then this question again"]
    if "speed" in todo:
        speed = float(style["speed"])
        L += [f"[Speed] This video plays at {speed_name(speed)}. Keep it or change it? (Other: type a speed "
              "like 1.15)",
              f"  Keep {speed_name(speed)} | The speed you saved -> review.py speed keep"]
        L += [f"  {name} | {what} -> review.py speed {v}" for v, name, what in SPEEDS if v != speed]
        L.append("  (Other, a typed number -> review.py speed <number>)")
    return L
