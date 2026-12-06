"""Transcribe a clip (English, a time for every word) into work/<clip>/words.json.

Usage: python scripts/transcribe.py [clip] [--model base|small]

Prints a 3 to 5 line summary and writes work/<clip>/transcribe.json (small).
The full transcript (words.json, transcript.txt) is for scripts and for the user,
not for Claude to read.
"""
import argparse
import re
import sys
import time

from review import write_words_file
from common import (FILLERS, rel, UserError, audio_key, model_choice, clip_warnings, db_profile, entry,
                    extract_wav, find_clip, fmt_t, load_json, load_model, load_style, load_words, need,
                    norm, peak_ram_mb, probe, ram_gb, read_wav, save_json, say, sound_levels, whisper_hint, work_dir)

VERSION = 2          # 2: only voiced sound is sent, and likely invented words are left out (listed)
LIGHTER = ("tiny", "base")


def room_level(db):
    """Under this is the room, not speech (the same rule as the cut plan)."""
    return sound_levels(db)["threshold"]


# Everyday words are never worth a spelling question.
COMMON = set("""a about after again all also am an and any are as at back be because been before being but by
can come could day did do does done don't down each even every few first for from get gets give go going good
got had has have he her here him his how i i'm i've if in into is it it's its just know last let like look made
make many me more most much my need new next no not now number of off on once one only or other others our out
over people really right said same say says see she should so some something start still such take tell than
that that's the their them then there these they thing things think this those time to today too try two up us
use very want was way we well were what when where which while who why will with work would yeah yes you your
you're three four five""".split())
PRIORITY = {"your name list": 0, "number": 1, "name?": 2, "unsure": 3}


def names_to_check(words, cfg, limit=12):
    """Likely names, brands and numbers first, then unsure words. Common words are skipped. Max 12."""
    known = {norm(n) for name in cfg["names"] for n in name.split()}
    out, seen = [], set()
    for i, w in enumerate(words):
        t = w["text"].strip(".,?!\"'")
        k = norm(t)
        if not k or k in seen or k in FILLERS:
            continue
        why = None
        if k in known:
            why = "your name list"
        elif re.search(r"\d", t):
            why = "number"
        elif k in COMMON or len(k) < 3:
            continue
        elif t[:1].isupper() and i and not re.search(r"[.?!]$", words[i - 1]["text"]) and words[i]["start"] - words[i - 1]["end"] < 0.5:
            why = "name?"
        elif w["p"] < 0.5:
            why = "unsure"
        if why:
            seen.add(k)
            out.append({"i": i, "word": t, "at": fmt_t(w["start"]), "why": why, "p": w["p"]})
    out.sort(key=lambda x: (PRIORITY[x["why"]], x["p"]))
    for x in out:
        x.pop("p")
    return out if limit is None else out[:limit]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--model")
    ap.add_argument("--again", action="store_true", help="listen again even if a saved transcript exists")
    a = ap.parse_args()
    need("numpy", "faster_whisper")

    clip = find_clip(a.clip)
    wd = work_dir(clip)
    log = wd / "logs" / "transcribe.log"
    info = probe(clip)
    if not info["has_audio"]:
        raise UserError(f"{clip.name} has no sound, so there is nothing to transcribe.")
    wav = extract_wav(clip, wd / "audio16k.wav", log=log)
    samples, _ = read_wav(wav)
    db = db_profile(samples)
    style = load_style()
    cfg = load_words()
    ram_total, ram_free = ram_gb()           # saved in transcribe.json, to explain the model choice later
    model_name, mem_note = (a.model, None) if a.model else model_choice(style)
    prompt, hot = whisper_hint(cfg)
    # The saved transcript is keyed on the sound and the word hints, not the model, so a fix round
    # never transcribes again just because free memory changed the automatic model choice.
    key = audio_key(samples, prompt, hot, VERSION)

    cached = load_json(wd / "words.json")
    t0 = time.time()
    # Switching accuracy to "better" must not leave a lighter-model transcript stuck in the cache.
    upgrade = bool(cached) and style.get("accuracy") == "better" and cached.get("model") in LIGHTER
    if cached and cached.get("key") == key and not (a.model or a.again or upgrade):
        words = cached["words"]
        model_name = cached.get("model", model_name)
        mem_note = None
        reused = True
    else:
        model = load_model(model_name)
        heard = transcribe_samples_safe(model, samples, db, prompt, hot, room_level(db), log)
        words = [w for w in heard if not w.get("ghost")]
        ignored = [{k: w[k] for k in ("text", "start", "end", "p")} for w in heard if w.get("ghost")]
        for i, w in enumerate(words):
            w["i"] = i
        save_json(wd / "words.json", {"key": key, "model": model_name, "clip": clip.name,
                                      "duration": round(info["duration"], 3), "words": words, "ignored": ignored})
        reused = False

    # readable transcript for the user (Claude does not read this)
    lines, cur, start = [], [], None
    for w in words:
        start = w["start"] if start is None else start
        cur.append(w["text"])
        if re.search(r"[.?!]$", w["text"]):
            lines.append(f"{fmt_t(start)}  {' '.join(cur)}")
            cur, start = [], None
    if cur:
        lines.append(f"{fmt_t(start)}  {' '.join(cur)}")
    (wd / "transcript.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    check = names_to_check(words, cfg)
    marked = {c["i"] for c in names_to_check(words, cfg, limit=None)}
    path, fresh = write_words_file(clip, load_json(wd / "words.json"), marked)
    summary = {
        "clip": clip.name, "duration": fmt_t(info["duration"]), "words": len(words), "model": model_name,
        "reused_saved_transcript": reused, "seconds": round(time.time() - t0, 1),
        "peak_ram_mb": round(peak_ram_mb()), "ram_gb": round(ram_total, 1), "ram_free_gb": round(ram_free, 1),
        "check": check, "words_file": rel(path), "marked": len(marked),
        "warnings": clip_warnings(info) + ([mem_note] if mem_note else []),
    }
    save_json(wd / "transcribe.json", summary)
    say(f"Transcribed {clip.name}: {len(words)} words, {summary['duration']} long ({model_name} model"
        + (", saved copy reused" if reused else f", {summary['seconds']} s") + ").",
        f"Words to check: {rel(path)} ({len(marked)} marked [?]"
        + (", your earlier edits kept" if not fresh else "") + ").")
    for wmsg in summary["warnings"]:
        say("Note: " + wmsg)
    import learn_style
    learn_style.match_pace(words)       # a kept reference clip: its pace, compared to the user's own
    say("")
    from review import cmd_unsure
    cmd_unsure(clip, wd)


def transcribe_samples_safe(model, samples, db, prompt, hot, below, log):
    from common import transcribe_samples
    try:
        return transcribe_samples(model, samples, db, prompt, hot, below, log, keep_ghosts=True)
    except (MemoryError, RuntimeError) as e:
        if not isinstance(e, MemoryError) and not re.search(r"(?i)memory|alloc", str(e)):
            raise
        # never switch to the lighter model on our own: the user decides
        raise UserError("The computer ran out of memory while listening to the video. Close other apps "
                        "(like Chrome) and try again. Or say \"accuracy fast\" to use the lighter speech "
                        "model (less exact).")


if __name__ == "__main__":
    entry(main)
