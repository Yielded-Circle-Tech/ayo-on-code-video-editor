"""B-ROLL (new): the user's own recorded clips, full screen over the speaker, in "Clean edit + effects".

Usage (the clip is the one start.py is working on):
  python scripts/broll.py                       show the b-roll part of the plan (and what to ask)
  python scripts/broll.py none                  no b-roll in this video
  python scripts/broll.py you                   Claude suggests where clips go, by meaning
  python scripts/broll.py mine                  the user names each clip and its place
  python scripts/broll.py place word|time       how clips are placed in this video
  python scripts/broll.py sound mute|keep       the clips' own sound in this video
  python scripts/broll.py pick "W;CLIP;SECONDS;why" ...   "You choose": check and save the whole list
  python scripts/broll.py add CLIP (--say "words" [--nth 2] | --word N | --at 0:12) [--seconds 3]
  python scripts/broll.py remove 1,3

The clips live in input/broll (never committed, never zipped). Claude never opens them: it reads
their file names, their lengths and one stills sheet made here. Every answer is for this video
only, is saved in work/<clip>/broll.json and is part of the plan's ok, with a still of each moment.

Fixed rules: a clip plays from its own start, full screen, 1 to 8 s, trimmed to fit (its own
length, the end of the video, 0.3 s before an effect). One thing at a time: never during an
effect or another clip. The speaker's voice always keeps running. A clip's sound is muted unless
the user says keep: then it sits UNDER_VOICE dB under the voice. Captions are drawn on top.
Times follow the cuts and the speed: a clip on a word moves with the word, a clip at a time is kept
as a time in the raw clip. Stdlib only, except numpy to mix a kept sound.
"""
import argparse
import hashlib
import json
import re
import wave
from pathlib import Path

import modes
import sounds
from common import (FPS, H, INPUT, ROOT, VIDEO_EXT, W, UserError, entry, find_clip, fmt_t, load_json, load_style, norm, probe,
                    rel, run, save_json, say, tool, work_dir)
from effects import plan as effects_plan, timing
from find_cuts import Timeline, parse_t

FILE = "broll.json"
WHERE = "input/broll"
MIN_S, MAX_S, DEFAULT_S = 1.0, 8.0, 3.0
GAP = effects_plan.GAP                 # seconds kept free between a clip and an effect or another clip
UNDER_VOICE = 18                       # dB: a kept clip sound (its average) under the speaking voice
PEAK_DB = -12.0                        # a kept clip sound never peaks above this
SILENT_VOICE_DB = -30.0                # its average when there is no voice to compare with
RATE = sounds.RATE
SHEET_MAX = 12                         # clips on the stills sheet
RENDER_NOTE = ("B-roll adds a little to the render: each clip is read once in the last pass (measured on a "
               "small made-up clip: about 2 to 3 seconds; 4K phone clips take longer, not measured yet).")
ONE_WINDOW = ["One AskUserQuestion window, texts exactly as written (label | description).",
              "The part after -> is never shown."]


# ---------------------------------------------------------------- the user's clips
def folder():
    d = INPUT / "broll"
    d.mkdir(parents=True, exist_ok=True)
    return d


def files():
    return sorted((p for p in folder().iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT),
                  key=lambda p: p.name.casefold())


def find(text):
    """The clip with this number in the list, or exactly this name. Never a near match."""
    text, have = str(text).strip(), files()
    if text.isdigit() and 1 <= int(text) <= len(have):
        return have[int(text) - 1]
    for p in have:
        if p.name.casefold() == text.casefold():
            return p
    raise UserError(f"There is no clip \"{text}\" in {WHERE}. "
                    + ("Clips there: " + ", ".join(f"{n}. {p.name}" for n, p in enumerate(have, 1)) + "."
                       if have else "That folder has no clips yet."))


def fingerprint(path):
    """Size, and the first and last MB: enough to see a changed file without reading a whole video."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.md5(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(1 << 20))
        if size > 2 << 20:
            f.seek(-(1 << 20), 2)
            h.update(f.read())
    return h.hexdigest()


def info(path):
    """Length, sound, shape and HDR of a clip (ffprobe, kept per fingerprint)."""
    p = Path(path)
    key = (str(p), fingerprint(p))
    if key not in _INFO:
        d = probe(p)
        shape = "portrait" if d["height"] > d["width"] else "landscape" if d["width"] > d["height"] else "square"
        _INFO[key] = {"seconds": round(d["duration"], 2), "has_audio": d["has_audio"], "shape": shape, "hdr": d["hdr"]}
    return _INFO[key]


_INFO = {}


def listing():
    have = files()
    L = [f"B-roll folder: {folder()}"]
    if not have:
        return L + ["No clips there yet."]
    for n, p in enumerate(have, 1):
        i = info(p)
        L.append(f"{n}. {p.name}, {i['seconds']:.1f} s, {i['shape']}, "
                 + ("has sound" if i["has_audio"] else "no sound"))
    return L


def steps():
    return ["To add b-roll clips:",
            f"1. Record short clips on your phone (shop, product, hands at work). Your own clips only.",
            f"2. Put the files in the {WHERE} folder of this editor. Give them names that say what they show,",
            "   like packing-orders.mov. Claude goes by these names and a sheet of stills, never the videos."]


# ---------------------------------------------------------------- the saved answers
def words_key(wd):
    return (load_json(Path(wd) / "approved.json") or {}).get("words_key")


def raw_clip(wd):
    """The video being edited (the one start.py remembers, when it has this work folder)."""
    from common import WORK
    cur = Path((load_json(WORK / "current.json") or {}).get("clip") or "")
    return cur if cur.name and cur.is_file() and work_dir(cur) == Path(wd) else None


def load(wd, cuts=None):
    """The answers for this video, or None when b-roll was not answered for these words and this file."""
    data = load_json(Path(wd) / FILE)
    if not data or data.get("choice") not in ("none", "you", "mine"):
        return None
    if data.get("words_key") != words_key(wd):
        return None
    clip = raw_clip(wd)
    if clip is not None and data.get("clip") != modes.fingerprint(clip):
        return None
    return data


def save(wd, **change):
    """Save answers. Anything new starts from nothing for other words or another file."""
    data = load(wd) or {"items": []}
    data.update(change)
    data["words_key"] = words_key(wd)
    clip = raw_clip(wd)
    data["clip"] = modes.fingerprint(clip) if clip else None
    save_json(Path(wd) / FILE, data)
    return data


# ---------------------------------------------------------------- times
def word_times(cuts):
    """The words with their measured start, when there is one (effects/timing.py)."""
    measured = cuts.get("timing") or {}
    return [dict(w, start=measured[w["i"]]["t"], how=measured[w["i"]]["how"]) if w["i"] in measured
            else dict(w, how="not measured") for w in cuts["words"]]


def to_final(cuts, raw):
    """A raw clip time on the finished video, or None when that moment was cut."""
    segs = cuts["segments"]
    if not any(a - 1e-6 <= raw <= b + 1e-6 for a, b in segs):
        return None
    return Timeline(segs, float(cuts["speed"])).out(raw)


def to_raw(cuts, t):
    return round(Timeline(cuts["segments"], float(cuts["speed"])).back(t), 3)


def resolve(data, cuts, fx_rows=()):
    """(clips in time order with their real times, notes about skipped or trimmed ones)."""
    rows, notes = [], []
    if not data or data.get("choice") not in ("you", "mine"):
        return rows, notes
    total = cuts["final_duration"]
    words = word_times(cuts)
    by_i = {w["i"]: w for w in words}
    placed = []
    for n, item in enumerate(data.get("items", [])):
        path = folder() / item["file"]
        if "word" in item:
            w = by_i.get(item["word"])
            if not w:
                notes.append(f"Skipped {item['file']}: the word it starts on was cut.")
                continue
            start, on, how = w["start"], w["text"].strip(" .,;:!?\"'"), w["how"]
        else:
            start = to_final(cuts, item["raw"])
            if start is None:
                notes.append(f"Skipped {item['file']}: the moment it was placed on was cut.")
                continue
            on, how = fmt_t(start), "time"
        placed.append((effects_plan.frame(max(0.0, start)), n, item, path, on, how))
    busy = sorted((r["start"], r["end"]) for r in fx_rows)
    for start, n, item, path, on, how in sorted(placed, key=lambda p: p[:2]):
        if not path.is_file():
            notes.append(f"Skipped {item['file']}: it is not in {WHERE} any more.")
            continue
        if fingerprint(path) != item.get("md5"):
            notes.append(f"Skipped {item['file']}: the file changed since it was placed.")
            continue
        length = item.get("length") or info(path)["seconds"]
        end = min(start + item["seconds"], start + length, total)
        why_trim = []
        if end < start + item["seconds"] - 1e-6:
            why_trim.append("the clip is shorter" if start + length < min(start + item["seconds"], total) else
                            "the video ends")
        if any(s - GAP < start + 1e-6 and start < e + GAP - 1e-6 for s, e in busy):
            notes.append(f"Skipped {item['file']} at {fmt_t(start)}: an effect shows then. One thing at a time.")
            continue
        if rows and start < rows[-1]["end"] + GAP - 1e-6:
            notes.append(f"Skipped {item['file']} at {fmt_t(start)}: it overlaps {rows[-1]['file']}. "
                         "One clip at a time.")
            continue
        nxt = min((s for s, _ in busy if s > start), default=None)
        if nxt is not None and end > nxt - GAP:
            end = nxt - GAP
            why_trim.append("an effect comes next")
        end = effects_plan.frame(end)
        if end - start < MIN_S - 1e-6:
            notes.append(f"Skipped {item['file']} at {fmt_t(start)}: less than {MIN_S:g} s of room there.")
            continue
        said = [w["text"] for w in words if w["start"] < end and w["end"] > start]
        rows.append({"item": n, "file": item["file"], "path": path, "md5": item.get("md5"),
                     "start": round(start, 4), "end": round(end, 4), "seconds": round(end - start, 3),
                     "asked": item["seconds"], "trimmed": bool(why_trim), "trim_why": ", ".join(why_trim),
                     "on": on, "how": how, "said": " ".join(said[:8]), "why": item.get("why", ""),
                     "has_audio": info(path)["has_audio"], "hdr": info(path)["hdr"]})
    return rows, notes


def fx_rows_of(wd, cuts):
    return effects_plan.rows_of(wd, cuts) if modes.saved(wd) == "effects" else []


def rows_of(wd, cuts):
    """(the clips as they would be rendered now, notes)."""
    return resolve(load(wd, cuts), effects_plan.timed(wd, cuts), fx_rows_of(wd, cuts))


# ---------------------------------------------------------------- the ok
def problems(wd, cuts):
    """What still stops the ok, in plain words. Empty when b-roll is ready to approve."""
    data = load(wd, cuts)
    if data is None:
        return ["B-roll is not answered for this video. Ask the [B-roll] window: You choose, I choose or No b-roll."]
    if data["choice"] == "none":
        return []
    out = []
    if data.get("how") not in ("word", "time"):
        out.append("How clips are placed (with a word or at a time) is not answered for this video.")
    if data.get("audio") not in ("mute", "keep"):
        out.append("The clips' sound (Mute or Keep, lowered) is not answered for this video.")
    for item in data.get("items", []):
        p = folder() / item["file"]
        if not p.is_file():
            out.append(f"The clip {item['file']} is not in {WHERE} any more.")
        elif fingerprint(p) != item.get("md5"):
            out.append(f"The clip {item['file']} changed since it was placed.")
    if not out:
        rows, _ = rows_of(wd, cuts)
        if not rows:
            out.append("No clip is placed. Place one, or choose No b-roll.")
        elif data.get("stills_key") != key(wd, cuts):
            out.append("The stills of each b-roll moment were not shown for this plan. Run broll.py and show them.")
    return out


def require(wd, cuts):
    bad = problems(wd, cuts)
    if bad:
        raise UserError(" ".join(bad) + " No other clip is used in its place.")


def key(wd, cuts):
    """What the user approves: the choice, how, sound, and every clip with its file and times."""
    data = load(wd, cuts)
    if data is None:
        return None
    rows, _ = rows_of(wd, cuts)
    seen = [[r["file"], r["md5"], r["start"], r["end"]] for r in rows]
    return hashlib.md5(json.dumps([data["choice"], data.get("how"), data.get("audio"), seen]).encode()).hexdigest()


def waiting(wd, cuts):
    """True while the b-roll window still needs an answer (shown before the sounds and the ok)."""
    data = load(wd, cuts)
    return data is None or (data["choice"] != "none" and bool(problems(wd, cuts)))


# ---------------------------------------------------------------- pictures
def _frame_png(path, t, out, w, h, log):
    run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{max(0.0, t):.2f}", "-i", str(path), "-frames:v", "1",
         "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1", str(out)],
        log=log, what="Taking a still from a b-roll clip")


def make_sheet(wd):
    """One picture: a row of three stills for each clip, numbered like the list. Returns its path."""
    wd = Path(wd)
    tmp = wd / "broll_sheet"
    tmp.mkdir(parents=True, exist_ok=True)
    for old in tmp.glob("*"):
        old.unlink()
    log = wd / "logs" / "broll.log"
    rows = []
    for n, p in enumerate(files()[:SHEET_MAX], 1):
        length = info(p)["seconds"]
        parts = []
        for k, f in enumerate((0.15, 0.5, 0.85)):
            out = tmp / f"{n}-{k}.png"
            run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{length * f:.2f}", "-i", str(p), "-frames:v", "1",
                 "-vf", "scale=240:180:force_original_aspect_ratio=decrease,pad=240:180:(ow-iw)/2:(oh-ih)/2:black"
                 + (f",drawtext=fontfile=assets/fonts/Poppins-Bold.ttf:text='{n}':x=8:y=4:fontsize=40:"
                    "fontcolor=white:borderw=3:bordercolor=black" if k == 0 else ""), str(out)],
                log=log, what="Making the b-roll stills sheet")
            parts.append(out)
        rows.append(parts)
    sheet = wd / "broll-clips.jpg"
    ins = [x for r in rows for p in r for x in ("-i", rel(p))]
    stack = ";".join(f"[{3 * i}][{3 * i + 1}][{3 * i + 2}]hstack=3[r{i}]" for i in range(len(rows)))
    stack += ";" + "".join(f"[r{i}]" for i in range(len(rows))) + (f"vstack={len(rows)}" if len(rows) > 1 else "copy")
    run([tool("ffmpeg"), "-v", "error", "-y", *ins, "-filter_complex", stack, "-frames:v", "1", "-q:v", "4", str(sheet)],
        log=log, what="Making the b-roll stills sheet")
    return sheet


def make_stills(wd, cuts, rows):
    """One picture: each b-roll moment as the viewer will see it, with the caption said then, numbered
    like the rows. Returns its path."""
    import preview_captions
    from render import show_text
    wd = Path(wd)
    style = load_style()
    log = wd / "logs" / "broll.log"
    per = int(style["captions"]["words_per_card"])
    parts = []
    for n, r in enumerate(rows, 1):
        base = wd / f"broll-moment-{n}.png"
        _frame_png(r["path"], r["seconds"] / 2, base, W, H, log)
        out = wd / f"broll-moment-{n}.jpg"
        words = [w["text"] for w in cuts["words"] if r["start"] <= w["start"] < r["end"] and show_text(w["text"], False)]
        if style["captions"]["mode"] != "off" and words:
            preview_captions.still(base, wd, style, None, words[:per], out, label=str(n))
        else:
            run([tool("ffmpeg"), "-v", "error", "-y", "-i", rel(base), "-vf", "scale=540:-2", str(out)], log=log,
                what="Making a b-roll still")
        parts.append(out)
    pic = wd / "broll-moments.jpg"
    ins = [x for p in parts for x in ("-i", rel(p))]
    scale = "".join(f"[{i}]scale=240:-2[s{i}];" for i in range(len(parts)))
    stack = scale + "".join(f"[s{i}]" for i in range(len(parts))) + (f"hstack={len(parts)}" if len(parts) > 1 else "copy")
    run([tool("ffmpeg"), "-v", "error", "-y", *ins, "-filter_complex", stack, "-frames:v", "1", "-q:v", "4", str(pic)],
        log=log, what="Making the b-roll stills")
    return pic


# ---------------------------------------------------------------- what is shown and asked
def window_choice():
    if not files():
        return ["", *steps(), "", *ONE_WINDOW, "",
                f"[B-roll] Add your own clips? There are none in {WHERE} yet.",
                "  I added clips | Show the clip list again -> broll.py",
                "  No b-roll | No clips in this video -> broll.py none"]
    return ["", *listing(), "", *ONE_WINDOW, "",
            "[B-roll] Add your own clips to this video, full screen over you?",
            "  You choose | The editor suggests where each clip fits -> broll.py you",
            "  I choose | You name each clip and where it goes -> broll.py mine",
            "  No b-roll | No clips in this video -> broll.py none"]


def window_answers(data):
    todo = [k for k in ("how", "audio") if data.get(k) is None]
    L = ["", f"One AskUserQuestion window with {len(todo)} question{'s' if len(todo) > 1 else ''}, texts exactly "
         "as written (label | description).", "The part after -> is never shown."]
    if "how" in todo:
        L += ["[Placement] How do you want to place the clips in this video?",
              "  With a word | A clip starts when you say a word -> broll.py place word",
              "  At a time | A clip starts at a time you pick -> broll.py place time"]
    if "audio" in todo:
        L += ["[Clip sound] The clips' own sound in this video? Your voice always keeps playing.",
              "  Mute | No sound from the clips -> broll.py sound mute",
              "  Keep, lowered | The clips' sound, quietly under your voice -> broll.py sound keep"]
    return L + ["Then ONE call with both answers, joined with &&."]


def brief(wd, cuts):
    """"You choose": what Claude reads to place clips by meaning."""
    timed = effects_plan.timed(wd, cuts)
    words = word_times(timed)
    L = ["", *listing(), f"Stills sheet (read it): {rel(make_sheet(wd))}",
         "  (one row per clip, numbered like the list; three moments of each)", "",
         "First read all the words. Work out, from these words only: the main message, the likely audience, the "
         "structure and the call to action. Never invent facts about the clips: go by their names and the sheet.",
         "Place a clip only where it shows what is being said, so the viewer understands better. No filler. Each "
         "clip at most once unless the user asks. Never on the hook's first words or over the call to action.",
         f"A clip lasts {MIN_S:g} to {MAX_S:g} s and is trimmed to fit. Never during an effect or another clip.",
         "Words (number:word, ~ = unsure time, pick another):"]
    for s in effects_plan.sentences(words):
        L.append(f"[{fmt_t(s[0]['start'])}] " + " ".join(
            f"{w['i']}:{w['text']}" + ("~" if w["how"] not in timing.SURE + ("not measured",) else "") for w in s))
    L += ["", "Then ONE call with the whole list, each as word number;clip number;seconds;one short plain reason:",
          "  broll.py pick \"12;2;3;shows the shop the speaker talks about\" \"40;1;2.5;...\""]
    return L


def table(rows):
    L = ["| Row | Time | Clip | On | Your words | Why |", "|---|---|---|---|---|---|"]
    for n, r in enumerate(rows, 1):
        cut = f" (trimmed: {r['trim_why']})" if r["trimmed"] else ""
        L.append(f"| {n} | {fmt_t(r['start'])} to {fmt_t(r['end'])}{cut} | {r['file']} | "
                 f"{'word ' if r['how'] != 'time' else ''}\"{r['on']}\" | {r['said']} | {r['why'] or '-'} |")
    return L


def section(wd, cuts):
    """The b-roll part of the cut plan, and the window or next step it still needs."""
    data = load(wd, cuts)
    if data is None:
        return ["", "B-roll: not chosen yet."] + window_choice()
    if data["choice"] == "none":
        return ["", "B-roll: none."]
    L = ["", f"B-roll ({'you choose' if data['choice'] == 'you' else 'I choose'}): "
         + {"word": "placed with a word", "time": "placed at a time"}.get(data.get("how"), "placement not answered")
         + ", sound " + {"mute": "muted", "keep": "kept, lowered under your voice"}.get(data.get("audio"), "not answered")
         + ". Full screen. Captions stay on top. Never during an effect."]
    if data.get("how") is None or data.get("audio") is None:
        return L + window_answers(data)
    rows, notes = rows_of(wd, cuts)
    if not rows:
        if data["choice"] == "you":
            return L + notes + brief(wd, cuts)
        return L + notes + ["", *listing(), f"Stills sheet (read it): {rel(make_sheet(wd))}",
                            "Show the list and the sheet. The user names each clip and where it goes (under Other). "
                            "ONE call, joined with &&: " + add_hint(data)]
    L += table(rows) + notes
    bad = [p for p in problems(wd, cuts) if "stills" not in p]
    if bad:
        return L + ["Problem: " + p for p in bad]
    now = key(wd, cuts)
    if data.get("stills_key") != now or not (ROOT / str(data.get("stills") or "-")).is_file():
        data = save(wd, stills_key=now, stills=rel(make_stills(wd, cuts, rows)))
    return L + [f"Picture (read it, show it): {data['stills']}",
                "  (each b-roll moment, numbered like the rows, with the caption said then)",
                "Show the table and the picture. Changes: broll.py add, remove, place or sound. Each change shows "
                "the plan again.", RENDER_NOTE]


def add_hint(data):
    if data.get("how") == "time":
        return "broll.py add CLIP --at 0:12 --seconds 3 (CLIP: its number or file name)"
    return ("broll.py add CLIP --say \"the words said\" --seconds 3 (the user's own words from the transcript; "
            "--nth 2 when they are said more than once)")


# ---------------------------------------------------------------- changes
def checked_save(wd, cuts, items, new=None):
    """Save the list. A new clip that would be skipped is refused, nothing saved."""
    data = dict(load(wd, cuts) or {}, items=items)
    rows, notes = resolve(data, effects_plan.timed(wd, cuts), fx_rows_of(wd, cuts))
    if new is not None and new not in [r["item"] for r in rows]:
        raise UserError(" ".join(notes) + " Nothing was changed.")
    save(wd, items=items)


def make_item(cuts, path, how, word=None, raw=None, seconds=None, why=""):
    seconds = DEFAULT_S if seconds is None else float(seconds)
    if not MIN_S <= seconds <= MAX_S:
        raise UserError(f"A clip shows for {MIN_S:g} to {MAX_S:g} seconds (got {seconds:g}). Nothing was changed.")
    item = {"file": path.name, "md5": fingerprint(path), "seconds": round(seconds, 2), "length": info(path)["seconds"],
            "why": why}
    if how == "word":
        item["word"] = word
    else:
        item["raw"] = raw
    return item


def find_words(cuts, text, nth=None):
    """The number of the first word of these words, said in this order. Never a near match."""
    want = [norm(x) for x in text.split() if norm(x)]
    words = cuts["words"]
    if not want:
        raise UserError("Say which words, like --say \"my shop\".")
    hits = [k for k in range(len(words) - len(want) + 1)
            if [norm(w["text"]) for w in words[k:k + len(want)]] == want]
    if not hits:
        raise UserError(f"\"{text}\" is not in the words of this video. Use the words as they were said. "
                        "Nothing was changed.")
    if len(hits) > 1 and nth is None:
        raise UserError(f"\"{text}\" is said more than once: at " + ", ".join(fmt_t(words[k]["start"]) for k in hits)
                        + ". Add --nth 2 for the second, and so on. Nothing was changed.")
    k = (nth or 1) - 1
    if not 0 <= k < len(hits):
        raise UserError(f"\"{text}\" is said {len(hits)} times. Nothing was changed.")
    return words[hits[k]]["i"]


def add(wd, cuts, a, data):
    path = find(a.value)
    how = data["how"]
    if how == "word":
        if a.say:
            word = find_words(cuts, a.say, a.nth)
        elif a.word is not None:
            if a.word not in {w["i"] for w in cuts["words"]}:
                raise UserError(f"There is no word number {a.word}. Nothing was changed.")
            word = a.word
        elif a.at:
            word = effects_plan.anchor(cuts, parse_t(a.at))[0]
        else:
            raise UserError("Say where it goes: --say \"the words\" (or --at 0:12). Nothing was changed.")
        item = make_item(cuts, path, how, word=word, seconds=a.seconds)
    else:
        if not a.at:
            raise UserError("Say when it starts, with a time from the video: --at 0:12. Nothing was changed.")
        t = parse_t(a.at)
        if not 0 <= t < cuts["final_duration"]:
            raise UserError(f"That time is outside the video. It ends at {fmt_t(cuts['final_duration'])}.")
        item = make_item(cuts, path, how, raw=to_raw(cuts, t), seconds=a.seconds)
    items = data.get("items", []) + [item]
    checked_save(wd, cuts, items, len(items) - 1)


def pick(wd, cuts, specs, data):
    """"You choose": the whole list at once, each "word;clip;seconds;why". Every pick checked first."""
    items, used = [], {}
    by_i = {w["i"]: w for w in word_times(effects_plan.timed(wd, cuts))}
    for spec in specs:
        parts = [x.strip() for x in str(spec).split(";")]
        if len(parts) != 4 or not parts[0].isdigit() or not parts[3]:
            raise UserError(f"Write each pick as word number;clip number;seconds;reason (got: {spec}). "
                            "Nothing was saved.")
        word = int(parts[0])
        if word not in by_i:
            raise UserError(f"There is no word number {word}. Nothing was saved.")
        path = find(parts[1])
        used[path.name] = used.get(path.name, 0) + 1
        if used[path.name] > 1:
            raise UserError(f"{path.name} is picked twice. Each clip once, unless the user asks. Nothing was saved.")
        raw = to_raw(cuts, by_i[word]["start"])
        items.append(make_item(cuts, path, data["how"], word=word, raw=raw,
                               seconds=float(parts[2]) if parts[2] else None, why=parts[3]))
    rows, notes = resolve(dict(data, items=items), effects_plan.timed(wd, cuts), fx_rows_of(wd, cuts))
    if len(rows) < len(items):
        raise UserError(" ".join(notes) + " Nothing was saved. Pick again without those.")
    save(wd, items=items)


def convert(wd, cuts, data, how):
    """Change how clips are placed, keeping each one at the same moment."""
    timed = effects_plan.timed(wd, cuts)
    rows = {r["item"]: r for r in resolve(data, timed, fx_rows_of(wd, cuts))[0]}
    out = []
    for n, item in enumerate(data.get("items", [])):
        item = dict(item)
        r = rows.get(n)
        if how == "time" and "word" in item and r:
            item.pop("word")
            item["raw"] = to_raw(cuts, r["start"])
        elif how == "word" and "raw" in item and r:
            item.pop("raw")
            item["word"] = effects_plan.anchor(cuts, r["start"])[0]
        out.append(item)
    return out


# ---------------------------------------------------------------- the render
def inputs(rows):
    """FFmpeg inputs for the clips: each read only as long as it shows. Never its sound."""
    return [x for r in rows for x in ("-t", f"{r['end'] - r['start'] + 0.5:.3f}", "-i", str(r["path"]))]


def graph(src, rows, first, w, h, ass_rel, can_tonemap=False):
    """The last picture pass: the clips full screen over src at their times, then the captions on top,
    so a clip never hides them. first: the input number of the first clip."""
    g, cur = [], src
    for k, r in enumerate(rows):
        steps = [f"fps={FPS}", f"trim=duration={r['end'] - r['start']:.4f}", "setpts=PTS-STARTPTS"]
        if r.get("hdr") and can_tonemap:
            steps += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                      "tonemap=tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv"]
        steps += [f"scale={w}:{h}:force_original_aspect_ratio=increase", f"crop={w}:{h}", "setsar=1",
                  "format=yuv420p", f"setpts=PTS+{r['start']:.4f}/TB"]
        g.append(f"[{first + k}:v]" + ",".join(steps) + f"[b{k}]")
        g.append(f"{cur}[b{k}]overlay=0:0:eof_action=pass:enable='between(t,{r['start']:.4f},"
                 f"{r['end'] - 0.5 / FPS:.4f})'[o{k}]")
        cur = f"[o{k}]"
    last = ([f"subtitles=filename={ass_rel}:fontsdir=assets/fonts"] if ass_rel else []) + ["format=yuv420p"]
    g.append(cur + ",".join(last) + "[v]")
    return ";\n".join(g)


def mix(voice_path, rows, wd, audio):
    """(the sound for the video, what was done for each clip). Mute: the voice file itself, untouched.
    Keep: a new file of the same length, the voice plus each clip's sound UNDER_VOICE dB under it."""
    report = [{"file": r["file"], "start": r["start"], "used": False,
               "note": "muted" if audio != "keep" else ""} for r in rows]
    if audio != "keep" or not any(r["has_audio"] for r in rows):
        for done, r in zip(report, rows):
            if audio == "keep":
                done["note"] = "the clip has no sound"
        return Path(voice_path), report
    import numpy as np
    voice = sounds.decode(voice_path)
    spoken = sounds.voice_db(voice)
    out = voice.copy()
    for r, done in zip(rows, report):
        if not r["has_audio"]:
            done["note"] = "the clip has no sound"
            continue
        n = int(round((r["end"] - r["start"]) * RATE))
        part = sounds.decode(r["path"], r["end"] - r["start"] + 0.1)[:n].copy()
        a = int(round(r["start"] * RATE))
        part = part[:max(0, len(out) - a)]
        power = float((part ** 2).mean()) if len(part) else 0.0
        if power < 1e-9:
            done["note"] = "the clip is silent there"
            continue
        level = 10 * np.log10(power)
        target = SILENT_VOICE_DB if spoken is None else spoken - UNDER_VOICE
        gain = min(10 ** ((target - level) / 20), 10 ** (PEAK_DB / 20) / float(np.abs(part).max()))
        added = part * gain
        sounds._fade(added, 0.05, 0.25)
        here = out[a:a + len(added)]
        fits = sounds._hold_down(here, added)
        out[a:a + len(added)] = here + added * fits[:, None]
        done.update(used=True, note=f"kept, about {UNDER_VOICE} dB under your voice")
    target = Path(wd) / "broll_audio.wav"
    with wave.open(str(target), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(np.round(out * 32768), -32768, 32767).astype("<i2").tobytes())
    return target, report


# ---------------------------------------------------------------- command line
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", nargs="?", default="show",
                    choices=["show", "none", "you", "mine", "place", "sound", "pick", "add", "remove"])
    ap.add_argument("values", nargs="*")
    ap.add_argument("--clip")
    ap.add_argument("--say")
    ap.add_argument("--nth", type=int)
    ap.add_argument("--word", type=int)
    ap.add_argument("--at")
    ap.add_argument("--seconds", type=float)
    a = ap.parse_args()
    a.value = a.values[0] if a.values else None

    from review import require_approved
    clip = find_clip(a.clip)
    wd = work_dir(clip)
    if modes.of(clip) != "effects":
        raise UserError("This video is a clean edit, so it has no b-roll. B-roll is part of "
                        "\"Clean edit + effects\": start.py --mode 2")
    require_approved(wd, clip)
    cuts = load_json(wd / "cuts.json")
    if not cuts:
        raise UserError("There is no cut plan yet. Run find_cuts.py first.")
    data = load(wd, cuts)
    if a.action in ("place", "sound", "pick", "add", "remove") and (data is None or data["choice"] == "none"):
        raise UserError("Ask the [B-roll] window first (You choose or I choose). Nothing was changed.")
    if a.action in ("place", "sound", "add", "remove") and not a.value:
        raise UserError(f"{a.action} needs a value, for example: broll.py "
                        + {"place": "place word", "sound": "sound mute", "add": "add 2 --say \"my shop\"",
                           "remove": "remove 1"}[a.action])
    if a.action == "none":
        save(wd, choice="none", items=[], how=None, audio=None)
    elif a.action in ("you", "mine"):
        keep = data if data and data["choice"] != "none" else {}
        save(wd, choice=a.action, items=keep.get("items", []) if a.action == keep.get("choice") else [],
             how=keep.get("how"), audio=keep.get("audio"))
    elif a.action == "place":
        how = a.value.strip().lower()
        if how not in ("word", "time"):
            raise UserError("Say: place word, or place time.")
        save(wd, how=how, items=convert(wd, cuts, data, how) if data.get("how") not in (None, how) else data["items"])
    elif a.action == "sound":
        audio = {"mute": "mute", "keep": "keep", "keep, lowered": "keep"}.get(" ".join(a.values).strip().lower())
        if not audio:
            raise UserError("Say: sound mute, or sound keep.")
        save(wd, audio=audio)
    elif a.action in ("pick", "add"):
        if data.get("how") is None or data.get("audio") is None:
            raise UserError("Ask the placement and clip sound window first. Nothing was changed.")
        if a.action == "pick":
            if not a.values:
                raise UserError("pick needs at least one pick, like \"12;2;3;shows the shop\".")
            timing.ensure(clip, wd, cuts)
            pick(wd, cuts, a.values, data)
        else:
            if data["how"] == "word":
                timing.ensure(clip, wd, cuts)
            add(wd, cuts, a, data)
    elif a.action == "remove":
        rows, _ = rows_of(wd, cuts)
        picks = [x.strip() for x in str(a.value).split(",") if x.strip()]
        if not picks or not all(x.isdigit() and 1 <= int(x) <= len(rows) for x in picks):
            raise UserError(f"Give the numbers to remove, 1 to {len(rows)}.")
        drop = {rows[int(x) - 1]["item"] for x in picks}
        save(wd, items=[item for n, item in enumerate(data["items"]) if n not in drop])

    say("The user cannot see this output: type the b-roll part into your reply before you ask anything.")
    say(*section(wd, cuts))
    say("", next_line(wd, cuts))
    return 0


def next_line(wd, cuts):
    if waiting(wd, cuts):
        return "Next: show the above, then ask its window (or what it says). A closed window is not an answer."
    return ("Next: run choose_effects.py to show the whole plan (effects, b-roll, sounds), then ask its questions "
            "and \"Use this plan?\".")


if __name__ == "__main__":
    entry(main)
