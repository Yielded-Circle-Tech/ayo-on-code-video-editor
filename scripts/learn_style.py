"""Study a creator's reference clip (for study only, its footage is never used).

Usage:
  python scripts/learn_style.py [clip]          study it, print what it can set, save 6 stills (max 8 with --n)
  python scripts/learn_style.py --apply '{"pauses": "tight", "captions": {"words_per_card": 2}}'
                                                save the changes the user picked
  python scripts/learn_style.py --force         study again even if this clip was learned
  python scripts/learn_style.py --card          (start.py) study a new clip in input/style before the
                                                settings questions. Its rhythm is kept unless skipped
  python scripts/learn_style.py --ask           (start.py) the same, for a later video: one question,
                                                keep or skip (choices.py reference "<reply>")

A reference sets only the rhythm: pace, pauses, speed, words per caption, caption size.
It never sets colours, footage, b-roll, titles, graphics, zooms, effects or box shapes.
Speed is only matched by comparing the clip's speaking rate to YOUR speaking rate. When your
video has not been heard yet, the speed is matched right after it is transcribed (match_pace).
Writes work/style/measure.json and work/style/proposal.json.
"""
import argparse
import json
import re

from common import (INPUT_STYLE, WORK, UserError, db_profile, entry, extract_wav, filter_path, find_clip, fmt_t, load_json,
                    load_style, model_status, need, probe, read_wav, rel, run, save_json, save_style, say, tool,
                    video_files)

SETS = "pace, pauses, speed, words per caption, caption size"
NOT_SETS = "colours, footage, b-roll, titles, graphics, zooms, effects, box shapes"
MAX_SPEED = 1.25

# What a reference clip may set: the rhythm only. The user approves it before anything is saved.
ALLOWED = {
    "speed": float, "pauses": ("relaxed", "balanced", "tight"),
    "captions.size": ("small", "medium", "large"), "captions.words_per_card": (1, 2, 3, 4, 5),
}
COLOUR_KEYS = {"captions.text_colour", "captions.highlight_colour", "captions.box_colour", "captions.outline_colour"}
STYLE_WORK = WORK / "style"
PROPOSAL = STYLE_WORK / "proposal.json"
FAILED = STYLE_WORK / "failed.json"


def fingerprint(p):
    s = p.stat()
    return {"file": p.name, "size": s.st_size, "mtime": int(s.st_mtime)}


def new_reference():
    """The newest clip in input/style if the user has not answered "keep or skip" for it yet."""
    clips = video_files(INPUT_STYLE)
    if not clips:
        return None
    fp = fingerprint(clips[0])
    style = load_style()
    if fp in (style.get("reference_checked"), style.get("learned_from")) or fp == load_json(FAILED):
        return None
    return clips[0]


def pending():
    """The study waiting for the user's keep or skip (for the newest clip in input/style), or None."""
    clips = video_files(INPUT_STYLE)
    p = load_json(PROPOSAL) or {}
    if not clips or p.get("fingerprint") != fingerprint(clips[0]) or p.get("answered"):
        return None
    return p


def scenes(clip, wd, log):
    meta = wd / "scenes.txt"
    if meta.exists():
        meta.unlink()
    run([tool("ffmpeg"), "-v", "error", "-y", "-i", str(clip), "-an",
         "-vf", f"scale=160:-2,select='gt(scene,0.12)',metadata=print:file={filter_path(meta)}", "-f", "null", "-"],
        log=log, what="Measuring the cuts")
    out, t = [], None
    for line in meta.read_text(encoding="utf-8", errors="ignore").splitlines() if meta.exists() else []:
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
        m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
        if m and t is not None:
            out.append((t, float(m.group(1))))
    return out


def rate_of(words):
    if len(words) < 10:
        return None
    span = words[-1]["end"] - words[0]["start"]
    return round(len(words) / span * 60) if span > 0 else None


def user_rate():
    """Speaking rate of the user's most recent transcribed clip (words per minute), if any."""
    best = None
    for f in WORK.glob("*/words.json"):
        if f.parent.name == "style" or f.parent.name.startswith("style-"):
            continue
        if best is None or f.stat().st_mtime > best.stat().st_mtime:
            best = f
    return rate_of((load_json(best) or {}).get("words", [])) if best else None


def speed_for(ref_wpm, mine):
    if not ref_wpm or not mine:
        return None
    return round(round(min(max(ref_wpm / mine, 1.0), MAX_SPEED) / 0.05) * 0.05, 2)


def sheet(stills, log):
    """All the stills on one picture, so Claude reads them in one step."""
    out = STYLE_WORK / "reference-stills.jpg"
    cols = 4 if len(stills) > 6 else 3
    args = [tool("ffmpeg"), "-v", "error", "-y"]
    for f in stills:
        args += ["-i", str(f)]
    run(args + ["-filter_complex", f"concat=n={len(stills)}:v=1:a=0,scale=240:-2,tile={cols}x2:padding=4:color=white",
                "-frames:v", "1", "-q:v", "4", str(out)], log=log, what="Making the reference picture")
    return rel(out)


def study(clip, n=6, force=False):
    """Measure the clip and save stills. Reuses the last study of the same clip. Returns (measure, picture)."""
    fp = fingerprint(clip)
    wd = STYLE_WORK
    frames = wd / "frames"
    old = load_json(wd / "measure.json") or {}
    if old.get("fingerprint") == fp and (wd / "reference-stills.jpg").exists() and not force:
        old["your_words_per_minute"] = user_rate()
        old["suggested_speed"] = speed_for(old.get("words_per_minute"), old["your_words_per_minute"])
        return old, rel(wd / "reference-stills.jpg")

    need("numpy", "faster_whisper")
    import numpy as np
    from common import choose_model, load_model, transcribe_samples

    (wd / "logs").mkdir(parents=True, exist_ok=True)
    log = wd / "logs" / "learn_style.log"
    info = probe(clip)
    if info["duration"] > 240:
        raise UserError("The reference clip is over 4 minutes. Use a short clip (under 2 minutes is best).")

    # cut rate and possible zooms (measured only, never copied)
    sc = scenes(clip, wd, log)
    hard = [t for t, s in sc if s >= 0.3]
    soft = [t for t, s in sc if 0.12 <= s < 0.3]
    dur = max(info["duration"], 0.1)
    shots = [b - a for a, b in zip([0.0] + hard, hard + [dur])]

    # speaking rate, pauses, silence
    wpm = silence = None
    pauses, words, first_word = [], [], None
    if info["has_audio"]:
        samples, _ = read_wav(extract_wav(clip, wd / "audio16k.wav", log=log))
        db = db_profile(samples)
        floor = float(np.percentile(db, 10))
        th = min(max(floor + 14, -85.0), -40.0)
        name = "base" if model_status("base") else choose_model(load_style())
        words = transcribe_samples(load_model(name), samples, db, "Um, uh, so.", None, th, log)
        if words:
            first_word = words[0]["start"]
            wpm = rate_of(words)
            seg = db[int(words[0]["start"] * 100):int(words[-1]["end"] * 100)]
            silence = round(float((seg <= th).mean()), 2) if len(seg) else None
            pauses = [round(b["start"] - a["end"], 2) for a, b in zip(words, words[1:]) if b["start"] - a["end"] > 0.15]
        (wd / "audio16k.wav").unlink(missing_ok=True)

    mine = user_rate()
    pause_hint = None
    if len(words) >= 10:
        p90 = float(np.percentile(pauses, 90)) if pauses else 0.0
        pause_hint = "tight" if p90 < 0.3 else "balanced" if p90 < 0.55 else "relaxed"

    m = {
        "fingerprint": fp, "clip": clip.name, "duration": fmt_t(dur),
        "cuts": len(hard), "cuts_per_10s": round(len(hard) / dur * 10, 1),
        "average_shot_s": round(sum(shots) / len(shots), 1) if shots else None,
        "possible_zooms_or_punch_ins": len(soft),
        "words_per_minute": wpm, "your_words_per_minute": mine, "silence_ratio": silence,
        "pauses_over_0.15s": len(pauses), "suggested_speed": speed_for(wpm, mine), "suggested_pauses": pause_hint,
        "first_3s": {"cuts": len([t for t in hard if t < 3]), "first_word_at": first_word,
                     "words": " ".join(w["text"] for w in words if w["start"] < 3)[:80]},
    }
    save_json(wd / "measure.json", m)

    # stills for Claude to read words per caption and caption size (5 to 8)
    n = max(5, min(n, 8))
    times = [0.5, 1.5, 2.7] + [dur * f for f in (0.35, 0.55, 0.75, 0.9)][: n - 3]
    frames.mkdir(exist_ok=True)
    for f in frames.glob("*.jpg"):
        f.unlink()
    stills = []
    for t in sorted(set(round(min(t, dur - 0.1), 2) for t in times))[:n]:
        f = frames / f"t{t:06.2f}.jpg"
        run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
             "-vf", "scale=360:-2", "-q:v", "5", str(f)], log=log, what="Saving a still")
        stills.append(f)
    return m, sheet(stills, log)


def rhythm(m):
    """The changes a reference proposes (setting -> value), from what the script measured."""
    out = {}
    if m.get("suggested_pauses"):
        out["pauses"] = m["suggested_pauses"]
    if m.get("suggested_speed"):
        out["speed"] = m["suggested_speed"]
    return out


def report(m, picture):
    """What the study found and what a reference can and cannot set. Plain words, no copy claims."""
    wpm, mine = m.get("words_per_minute"), m.get("your_words_per_minute")
    say(f"Reference clip: {m['clip']} ({m['duration']}). For study only. Its footage is never used.",
        f"A reference sets the rhythm only: {SETS}.",
        f"It does not set: {NOT_SETS}.",
        f"Measured: {wpm or 'no clear'} words per minute"
        + (f" (you: {mine})" if mine else "") + f", {m['cuts_per_10s']} cuts per 10 s"
        + (f", silence {m['silence_ratio']}" if m.get("silence_ratio") is not None else "") + ".")
    if m.get("possible_zooms_or_punch_ins"):
        say(f"This reference seems to use {m['possible_zooms_or_punch_ins']} zooms or quick changes. "
            "Those are not set by a reference.")
    lines = []
    if m.get("suggested_pauses"):
        lines.append(f"- Pauses: {m['suggested_pauses']}")
    if m.get("suggested_speed"):
        lines.append(f"- Speed: {m['suggested_speed']} (its pace compared to yours)")
    elif wpm:
        lines.append(f"- Speed: matched to its pace right after I listen to your video (at most {MAX_SPEED})")
    say("I can match its rhythm:" if lines else "I could not hear enough speech to measure its rhythm.", *lines)
    say(f"Reference picture: {picture}",
        "(Read it before writing. Use only words per caption and caption size from it. If it shows no captions, "
        "say so and leave --seen out.)")


def save_proposal(m):
    save_json(PROPOSAL, {"fingerprint": m["fingerprint"], "clip": m["clip"], "rhythm": rhythm(m),
                         "words_per_minute": m.get("words_per_minute")})


SIZES = ("small", "medium", "large")


def parse_seen(text):
    """What Claude read in the stills: "2 words, large". Only words per caption and caption size."""
    seen = {}
    for part in [x.strip().lower() for x in re.split(r"[,;]+", text or "") if x.strip()]:
        m = re.fullmatch(r"([1-5])\s*(?:words?(?:\s+per\s+caption)?)?", part)
        if m:
            seen["captions.words_per_card"] = int(m.group(1))
            continue
        size = re.sub(r"\s*(?:captions?|text|size)\s*", "", part)
        if size in SIZES:
            seen["captions.size"] = size
            continue
        raise UserError(f"\"{part}\" cannot come from a reference. From the stills only words per caption (1 to 5) "
                        f"and caption size ({', '.join(SIZES)}) are used. Nothing was saved.")
    return seen


def put(style, key, value):
    node = style
    keys = key.split(".")
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    old = node.get(keys[-1])
    node[keys[-1]] = value
    return old


NAMES = {"speed": "speed", "pauses": "pauses", "captions.words_per_card": "words per caption", "captions.size": "caption size"}
CARD_ITEM = {"speed": 7, "pauses": 8, "captions.words_per_card": 9, "captions.size": 6}


def keep(style, prop, seen, answered=()):
    """The user kept the reference rhythm. Their own answers on the card win. Returns the change lines."""
    changes = dict(prop.get("rhythm") or {}, **(seen or {}))
    lines = []
    for key, value in changes.items():
        if CARD_ITEM[key] in answered:
            continue
        old = put(style, key, value)
        if old != value:
            lines.append(f"{NAMES[key]} {old} -> {value}")
    match = "speed" not in changes and 7 not in answered and prop.get("words_per_minute")
    style["reference"] = "use"
    style["learned_from"] = style["reference_checked"] = prop["fingerprint"]
    save_json(PROPOSAL, dict(prop, answered="use", seen=seen, match_pace=bool(match)))
    return lines, bool(match)


def skip(style, prop):
    style["reference"] = "skip"
    style["reference_checked"] = prop["fingerprint"]
    save_json(PROPOSAL, dict(prop, answered="skip"))


def match_pace(words):
    """After transcription: if the user kept a reference whose speed waits for their own pace, set it now."""
    p = load_json(PROPOSAL) or {}
    style = load_style()
    if not p.get("match_pace") or style.get("learned_from") != p.get("fingerprint"):
        return
    mine = rate_of(words)
    speed = speed_for(p.get("words_per_minute"), mine)
    save_json(PROPOSAL, dict(p, match_pace=False))
    if not speed:
        say("Note: I could not measure your pace, so the speed stays as it is.")
        return
    old = style["speed"]
    style["speed"] = speed
    save_style(style)
    pace = f"(it: {p['words_per_minute']} words per minute, you: {mine})"
    if old == speed:
        say(f"Speed stays {speed}: your pace already matches your reference clip {pace}.")
    else:
        say(f"Speed {speed} (was {old}) to match your reference clip's pace {pace}. To change it, say: speed {old}")


def apply(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise UserError(f"The style settings are not valid JSON ({e.msg}).")
    flat = {}
    for k, v in data.items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                flat[f"{k}.{k2}"] = v2
        else:
            flat[k] = v
    style = load_style()
    for k, v in flat.items():
        if k in COLOUR_KEYS:
            raise UserError("Caption colours are always your own choice. They are never copied from a reference "
                            "clip. Change them on the settings card instead. Nothing was saved.")
        rule = ALLOWED.get(k)
        if rule is None:
            raise UserError(f"\"{k}\" is not set by a reference clip. A reference sets the rhythm only: {SETS}. "
                            "Nothing was saved.")
        if rule is float:
            v = float(v)
            if not 0.5 <= v <= 2.0:
                raise UserError("Speed must be between 0.5 and 2.0.")
        elif v not in rule:
            raise UserError(f"{k} must be one of: {', '.join(map(str, rule))}.")
        flat[k] = v
    changed = []
    for k, v in flat.items():
        old = put(style, k, v)
        if old != v:
            changed.append(f"{NAMES[k]} {old} -> {v}")
    m = load_json(STYLE_WORK / "measure.json") or {}
    style["learned_from"] = style["reference_checked"] = m.get("fingerprint")
    style["reference"] = "use"
    save_style(style)
    say("Saved the rhythm you picked from your reference clip: " + ("; ".join(changed) or "no changes") + ".",
        "It is used for every video until you add a new reference clip.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--apply")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--card", action="store_true", help="before the settings card (start.py)")
    ap.add_argument("--ask", action="store_true", help="a later video: ask keep or skip (start.py)")
    ap.add_argument("--n", type=int, default=6)
    a = ap.parse_args()
    if a.apply:
        apply(a.apply)
        return 0
    if a.card or a.ask:
        clip = new_reference()
        if not clip:
            return 0
        try:
            m, paths = study(clip, a.n)
        except UserError:
            save_json(FAILED, fingerprint(clip))      # not asked again for this clip
            raise
        save_proposal(m)
        report(m, paths)
        if a.ask:
            say("", "Keep these? Reply keep or skip: choices.py reference \"<the reply>\" --seen \"...\"")
        else:
            say("", "These are kept unless you say \"skip reference\".")
        return 0

    clip = find_clip(a.clip, folder=INPUT_STYLE, what="reference clip")
    if load_style().get("learned_from") == fingerprint(clip) and not a.force:
        say(f"Already learned from {clip.name}. Using the saved rhythm.")
        return 0
    m, paths = study(clip, a.n, force=a.force)
    report(m, paths)
    say("", "This is only a proposal. Nothing is saved until the user picks (then run --apply).")
    return 0


if __name__ == "__main__":
    entry(main)
