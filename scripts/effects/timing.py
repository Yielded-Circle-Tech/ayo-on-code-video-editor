"""When each word is really said on the finished video, and whether that time can be trusted.

Two listens exist: the first transcription (mapped through the cuts and speed) and the one the captions
use, made on the final sound. Neither is reliably right in the middle of a phrase, so:
  1. a word right after a pause takes its start from the sound itself          -> "sound"
  2. otherwise, when the two listens agree within 0.2 s, the first one is used  -> "agree"
  3. otherwise the first one is shown, but it is never called sure             -> "unsure"
An effect starts LEAD seconds before its key word. Saved in work/<clip>/timing.json. Stdlib at import.
"""
import hashlib
import json
from pathlib import Path

from common import finished_levels, load_json, load_style, save_json

LEAD = 0.15         # an effect starts this long before its key word
AGREE = 0.2         # two listens this close are trusted
NEAR = 0.3          # how far a sound start may be from a listen and still be that word
QUIET = 12          # a pause: this many quiet 10 ms blocks before the sound
FILE = "timing.json"
SURE = ("sound", "agree")


def sound_starts(db, th, quiet=QUIET):
    """Seconds where sound starts after a real pause."""
    out, still = [], 0
    for i, v in enumerate(db):
        if v > th:
            if still >= quiet:
                out.append(round(i / 100, 2))
            still = 0
        else:
            still += 1
    return out


def key_times(words, captions, starts):
    """words: the first listen, in order. captions: {number: {"start", "heard"}}. starts: sound starts.
    Returns {number: {"t": seconds, "how": "sound" | "agree" | "unsure"}}."""
    both = []
    for w in words:
        c = captions.get(w["i"])
        heard = bool(c) and c.get("heard", True)
        both.append((w["start"], c["start"] if heard else None))
    owned = {}
    for o in starts:
        near = []
        for k, (first, second) in enumerate(both):
            gaps = [abs(t - o) for t in (first, second) if t is not None]
            if min(gaps) <= NEAR and (k == 0 or min(t for t in both[k - 1] if t is not None) < o - 0.1):
                near.append((sum(gaps) / len(gaps), k))
        if near:
            k = min(near)[1]
            if k not in owned or abs(o - both[k][0]) < abs(owned[k] - both[k][0]):
                owned[k] = o
    out = {}
    for k, w in enumerate(words):
        first, second = both[k]
        if k in owned:
            out[w["i"]] = {"t": owned[k], "how": "sound"}
        elif second is not None and abs(first - second) <= AGREE + 1e-9:
            out[w["i"]] = {"t": first, "how": "agree"}
        else:
            out[w["i"]] = {"t": first, "how": "unsure"}
    return out


def stamp(cuts):
    keep = [cuts.get("segments"), cuts.get("speed"), [[w["i"], w["text"], w["start"]] for w in cuts["words"]]]
    return hashlib.md5(json.dumps(keep).encode()).hexdigest()


def save(wd, cuts, times):
    save_json(Path(wd) / FILE, {"key": stamp(cuts), "words": {str(i): v for i, v in times.items()}})


def load(wd, cuts):
    """The saved times, or None when they were never measured for these cuts."""
    data = load_json(Path(wd) / FILE)
    if not data or data.get("key") != stamp(cuts):
        return None
    return {int(i): v for i, v in data["words"].items()}


def measure(clip, wd, cuts, style=None):
    """Make the final sound, listen to it once more and time every word. Takes about a minute."""
    import render                       # imported here: render.py uses this module too
    from common import has_filter
    style = style or load_style()
    log = Path(wd) / "logs" / "timing.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    fa, f16 = render.final_sound(clip, wd, cuts, style, has_filter("rubberband"), log)
    heard_by_captions, _, db = render.final_timing(wd, cuts, style, f16, log)
    captions = {w["i"]: {"start": w["start"], "heard": w.get("heard", True)} for w in heard_by_captions}
    times = key_times(cuts["words"], captions, sound_starts(db, finished_levels(cuts, db)["threshold"]))
    save(wd, cuts, times)
    for f in (fa, f16):
        Path(f).unlink(missing_ok=True)
    return times


def ensure(clip, wd, cuts):
    """The saved times for these cuts, measured now when there are none."""
    saved = load(wd, cuts)
    return saved if saved is not None else measure(clip, wd, cuts)
