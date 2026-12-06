"""The effects of one video: which, when, with what words. Saved in work/<clip>/effects.json.

Fixed rules, the same for every video:
  each effect 1.5 to 4 s, one at a time, at least 0.3 s apart
  words come from the approved transcript or from the user, never made up, never sample text
  emoji and symbols are taken out of effect text, and what was taken out is shown
  an effect without its text (or its picture) is skipped
  each effect has the sound the user chose from input/sounds, or No sound. Nothing is chosen for them
Times follow the words: when the cuts change, an effect moves with the word it starts on. Any
change after the user's ok needs a new ok (key() is part of the plan approval). Stdlib only.
"""
import hashlib
import json
import re
import shutil
import unicodedata
from pathlib import Path

import sounds
from common import FPS, UserError, fmt_t, load_json, norm, save_json
from effects import catalog, timing
from effects.timing import LEAD

MIN_S, MAX_S, GAP = 1.5, 4.0, 0.3
FEWEST, MOST = 3, 5          # how many moments "You choose" proposes
FILE = "effects.json"
RENDER_WARNING = ("Before the render: effects add about 10 to 20 minutes. Keep the laptop plugged in, "
                  "keep the lid open and do not let it sleep.")


# ---------------------------------------------------------------- the saved plan
def load(wd, cuts=None):
    """The saved choice, or None when nothing is chosen yet. A choice made for other words does not count."""
    data = load_json(Path(wd) / FILE)
    if not data or data.get("choice") not in ("none", "list"):
        return None
    if cuts is not None and data["choice"] == "list" and data.get("words_key") != words_key(wd):
        return None
    return data


def words_key(wd):
    return (load_json(Path(wd) / "approved.json") or {}).get("words_key")


def screenshot(wd):
    """The picture the user gave for broll-split, or None."""
    p = (load_json(Path(wd) / "screenshot.json") or {}).get("picture")
    return p if p and (Path(wd) / p).is_file() else None


def keep_picture(wd, path):
    """Copy the user's picture into the work folder. Returns its name there."""
    src = Path(path)
    if not src.is_file() or src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise UserError(f"I cannot use {src.name} as a picture. Give a PNG or JPG file that exists.")
    code = hashlib.md5(src.read_bytes()).hexdigest()[:8]
    name = f"pictures/{code}/picture{src.suffix.lower()}"
    dest = Path(wd) / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return name


def save_screenshot(wd, path):
    save_json(Path(wd) / "screenshot.json", {"picture": keep_picture(wd, path)})


def save(wd, choice, items=()):
    save_json(Path(wd) / FILE, {"choice": choice, "words_key": words_key(wd), "effects": list(items)})


def keep_sounds(old, new):
    """Picking again keeps the sound of a row that is still the same effect on the same word."""
    had = {(i["fx"], i["word"]): i for i in old if i.get("sound") is not None}
    for item in new:
        was = had.get((item["fx"], item["word"]))
        if was:
            item.update(sound=was["sound"], sound_md5=was.get("sound_md5"))
    return new


# ---------------------------------------------------------------- text
def clean_text(text):
    """(text without emoji and symbols, the characters that were removed). Letters with accents and
    marks, digits and normal punctuation stay."""
    out, gone = [], []
    for ch in text or "":
        cat, o = unicodedata.category(ch), ord(ch)
        if ch.isspace():
            out.append(" ")
        elif cat[0] == "S" or cat[0] == "C" or o in (0xFE0E, 0xFE0F, 0x20E3) or 0x1F3FB <= o <= 0x1F3FF:
            if cat[0] != "C" and o not in (0xFE0E, 0xFE0F, 0x20E3) and not 0x1F3FB <= o <= 0x1F3FF:
                gone.append(ch)
        else:
            out.append(ch)
    return " ".join("".join(out).split()), gone


def clean_parts(text, sep):
    parts, gone = [], []
    for part in str(text).split(sep):
        t, g = clean_text(part)
        gone += g
        if t:
            parts.append(t)
    return sep.join(parts), gone


def check_options(name, opts):
    """(clean options, removed characters). Raises when the effect cannot be used with these."""
    rule = catalog.EFFECTS[name]
    allowed = set(rule["text"]) | set(rule["extra"])
    unknown = sorted(set(opts) - allowed)
    if unknown:
        raise UserError(f"{name} has no setting called {', '.join(unknown)}. It takes: "
                        f"{', '.join(sorted(allowed)) or 'no text'}.")
    out, gone = {}, []
    for key, value in opts.items():
        bars = []
        for piece in str(value).split("|"):
            t, g = clean_parts(piece, "::")
            gone += g
            if t:
                bars.append(t)
        if bars:
            out[key] = "|".join(bars)
    missing = [k for k in rule["text"] if k not in out]
    if missing:
        raise UserError(f"{name} was skipped: it has no text for {', '.join(missing)}. I never use sample text.")
    for key, value in out.items():
        if key not in catalog.SLOTS.get(name, {}):
            continue
        most, letters, _ = catalog.SLOTS[name][key]
        rows = [r.split("::")[0] for r in value.split("|")]
        if len(rows) > most:
            raise UserError(f"{name} takes at most {most} {'line' if most == 1 else 'lines or items'} "
                            f"in {key} (separate them with |).")
        long = [r for r in rows if len(r) > letters]
        if long:
            raise UserError(f"\"{long[0]}\" is too long for {name}. Use at most {letters} letters there.")
    return out, gone


def make_item(name, word, offset, seconds=None, opts=None, picture=None):
    """One effect, checked, ready to save. Returns (item, removed characters)."""
    rule = catalog.EFFECTS[name]
    if rule["blocked"]:
        raise UserError(f"{name} is not available: {rule['blocked']}.")
    opts, gone = check_options(name, opts or {})
    if rule["picture"] == "needed" and not picture:
        raise UserError(f"{name} needs your own screenshot. Give me the picture first, or choose another effect.")
    seconds = rule["seconds"] if seconds is None else float(seconds)
    if not MIN_S <= seconds <= MAX_S:
        raise UserError(f"An effect lasts {MIN_S} to {MAX_S:g} seconds (got {seconds:g}).")
    return {"fx": name, "word": word, "offset": round(offset, 3), "seconds": round(seconds, 2), "opts": opts,
            "picture": picture, "removed": "".join(dict.fromkeys(gone))}, gone


def anchor(cuts, t):
    """(word number, offset) for a time in the finished video: the effect goes on the word said then."""
    words = cuts["words"]
    if not words:
        raise UserError("There are no words in the cut video to place an effect on.")
    if not 0 <= t < cuts["final_duration"]:
        raise UserError(f"That time is outside the video. It ends at {fmt_t(cuts['final_duration'])}.")
    at = [w for w in words if w["start"] <= t + 0.05]
    w = at[-1] if at else words[0]
    return w["i"], -LEAD


# ---------------------------------------------------------------- times
def frame(t):
    return round(t * FPS) / FPS


def timed(wd, cuts):
    """The cut plan with the measured word times added (see effects/timing.py), when there are any."""
    return dict(cuts, timing=timing.load(wd, cuts) or {})


def ticks_for(items, words, start, end):
    """The moment each checklist item is said, inside the effect. None when one is not found."""
    ticks, after = [], start - 0.2
    for item in items:
        first = norm(item.split()[0])
        hit = next((w for w in words if after <= w["start"] < end and norm(w["text"]) == first), None)
        if not hit:
            return None
        ticks.append(round(max(frame(hit["start"]), start + 0.1), 3))
        after = hit["start"] + 0.01
    return ticks


def resolve(data, cuts):
    """(effects in time order with their real times, notes about skipped ones)."""
    rows, notes = [], []
    if not data or data.get("choice") != "list":
        return rows, notes
    measured, total = cuts.get("timing") or {}, cuts["final_duration"]
    words = [dict(w, start=measured[w["i"]]["t"], end=max(w["end"], measured[w["i"]]["t"] + 0.05))
             if w["i"] in measured else w for w in cuts["words"]]
    by_i = {w["i"]: w for w in words}
    placed = []
    for n, item in enumerate(data["effects"]):
        w = by_i.get(item["word"])
        if not w:
            notes.append(f"Skipped {item['fx']}: the words it starts on were cut.")
            continue
        start = max(0.0, w["start"] + item["offset"])
        end = min(start + item["seconds"], total)
        if end - start < MIN_S:
            start = max(0.0, end - MIN_S)
        placed.append((frame(start), frame(start) + frame(end - start), n, item))      # the length is kept
    for start, end, n, item in sorted(placed, key=lambda r: r[:3]):
        if end - start < MIN_S - 1e-6:
            notes.append(f"Skipped {item['fx']} at {fmt_t(start)}: the video is too short there.")
            continue
        if rows and start < rows[-1]["end"] + GAP - 1e-6:
            notes.append(f"Skipped {item['fx']} at {fmt_t(start)}: it overlaps {rows[-1]['fx']}. "
                         "One effect at a time.")
            continue
        said = [x["text"] for x in words if x["start"] < end and x["end"] > start]
        w = by_i[item["word"]]
        row = {"fx": item["fx"], "start": round(start, 4), "end": round(end, 4), "opts": dict(item["opts"]),
               "picture": item.get("picture"), "said": " ".join(said[:7]), "removed": item.get("removed", ""),
               "item": n, "key": w["i"], "word": w["text"], "why": item.get("why", ""), "heard": " ".join(said),
               "planned": round(max(0.0, w["start"] - LEAD), 3),
               "how": measured[w["i"]]["how"] if w["i"] in measured else "not measured",
               "sound": item.get("sound"), "sound_md5": item.get("sound_md5"),
               "suggested": item.get("suggested"), "suggested_md5": item.get("suggested_md5")}
        if item["fx"] == "todo":
            ticks = ticks_for(row["opts"]["text"].split("|"), words, start, end)
            if ticks:
                row["opts"]["ticks"] = "|".join(f"{t:g}" for t in ticks)
        rows.append(row)
    return rows, notes


def rows_of(wd, cuts):
    """The effects as they would be rendered now."""
    return resolve(load(wd, cuts), timed(wd, cuts))[0]


def key(wd, cuts):
    """What the user approves: every effect, its words, times, picture and sound. None: nothing chosen."""
    data = load(wd, cuts)
    if data is None:
        return None
    rows, _ = resolve(data, timed(wd, cuts))
    from effects import brand
    seen = [["brand colour", brand.answer(wd)]] if brand.uses(rows) else []
    for r in rows:
        pic = Path(wd) / r["picture"] if r["picture"] else None
        seen.append([r["fx"], r["start"], r["end"], r["opts"],
                     hashlib.md5(pic.read_bytes()).hexdigest() if pic and pic.is_file() else r["picture"],
                     r["sound"], r["sound_md5"], sounds.describe(r)])
    return hashlib.md5(json.dumps([data["choice"], seen], sort_keys=True).encode()).hexdigest()


def lines(data, cuts):
    """The effects part of the plan, for the user."""
    if data is None:
        return ["Effects: not chosen yet."]
    if data["choice"] == "none":
        return ["Effects: none."]
    rows, notes = resolve(data, cuts)
    L = [f"Effects: {len(rows)}" + ("" if rows else " (the video will have none)")]
    for n, r in enumerate(rows, 1):
        text = ", ".join(f"{k}: {v}" for k, v in r["opts"].items() if k != "ticks")
        sure = "sure" if r["how"] in timing.SURE else r["how"] if r["how"] == "not measured" else "unsure"
        L.append(f"  {n}. {fmt_t(r['start'])} to {fmt_t(r['end'])} {r['fx']}, key word \"{r['word']}\" "
                 f"(timing {sure}), on \"{r['said']}\""
                 + (f". Shows {text}" if text else "") + (". Shows your screenshot" if r["picture"] else "")
                 + (f". Removed from the text: {r['removed']}" if r["removed"] else "")
                 + f", sound: {sounds.describe(r)}")
    return L + notes


# ---------------------------------------------------------------- fixed rules (the fallback)
CTA = {"comment", "follow", "message", "dm", "link", "save", "share", "order", "call", "whatsapp", "subscribe"}
STRONG = {"free", "stop", "never", "secret", "mistake", "money", "sales", "price", "profit", "customers", "new",
          "today", "now", "cheap", "fast", "easy"}
TURN = {"but", "so", "now", "stop", "here's", "listen", "because"}
POINT = {"this", "here", "look", "see", "screen", "show"}
# talk that fills a sentence: a part starting like this is not an item of a list
CHATTER = {"so", "right", "okay", "ok", "well", "yes", "yeah", "no", "now", "but", "like", "alright", "because",
           "if", "then", "also", "i", "i'm", "you", "we", "it", "it's", "that", "that's", "this", "there"}


def plain(word):
    return word.strip(" .,;:!?\"'()-")


def sentences(words):
    out, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        nxt = words[k + 1] if k + 1 < len(words) else None
        if nxt is None or re.search(r"[.?!]$", w["text"]) or nxt["start"] - w["end"] > 0.6:
            out.append(cur)
            cur = []
    return out


def headline(sentence):
    """A whole sentence on two short lines, in the speaker's own words. A sentence that does not fit gets
    no headline: cutting its end would lose the point."""
    _, letters = catalog.LIMITS["headline-box"]
    texts = [t for t in (clean_text(plain(w["text"]))[0] for w in sentence) if t]
    if len(texts) < 3:
        return None, None
    cut = min(range(1, len(texts)), key=lambda k: max(len(" ".join(texts[:k])), len(" ".join(texts[k:]))))
    a, b = " ".join(texts[:cut]), " ".join(texts[cut:])
    if max(len(a), len(b)) > letters:
        return None, None
    return list(sentence), f"{a}|{b}"


def checklist(words):
    """A spoken list of 3 or 4 short items inside 4 seconds: "price, trust and order"."""
    most, letters = catalog.LIMITS["todo"]
    for sent in sentences(words):
        if sent[-1]["text"].endswith("?"):           # a question is not a list
            continue
        chunks, cur = [], []
        for w in sent:
            if norm(w["text"]) == "and" and chunks:      # "price, trust and orders": "and" ends an item
                if cur:
                    chunks.append(cur)
                    cur = []
                continue
            cur.append(w)
            if re.search(r"[,;.?!]$", w["text"]):
                chunks.append(cur)
                cur = []
        if cur:
            chunks.append(cur)
        for k in range(len(chunks)):
            run = []
            for chunk in chunks[k:k + most]:
                if len(chunk) > 4 or norm(chunk[0]["text"]) in CHATTER:
                    break
                run.append(chunk)
            while len(run) >= 3 and run[-1][-1]["end"] - run[0][0]["start"] > MAX_S - 0.4:
                run.pop()
            if len(run) >= 3:
                texts = [clean_text(" ".join(plain(w["text"]) for w in c if norm(w["text"]) != "and"))[0]
                         for c in run]
                if all(t and len(t) <= letters for t in texts):
                    return run, "|".join(texts)
    return None, None


def call_to_action(sents):
    """The last "Comment ...", "Follow ..." or "Please share ...": the word opens its sentence (first
    three words) and does not start "share with ..."."""
    for sent in reversed(sents):
        for k, w in enumerate(sent[:3]):
            after = norm(sent[k + 1]["text"]) if k + 1 < len(sent) else ""
            before = {norm(x["text"]) for x in sent[:k]}
            if norm(w["text"]) in CTA and after != "with" and not before & {"i", "we", "they", "the", "a"}:
                return w
    return None


def candidates(cuts, picture=None):
    """Every moment the fixed rules find: (rank, start, effect, word, seconds, text), best first."""
    words = cuts["words"]
    if not words:
        return []
    sents = sentences(words)
    found = []

    def add(rank, name, w, seconds, text=None):
        found.append((rank, w["start"], name, w, seconds, text))

    for sent in sents:                             # a headline: the hook comes first
        take, text = headline(sent)
        if take:
            add(0 if sent in sents[:2] else 7, "headline-box", take[0],
                min(MAX_S, max(2.0, take[-1]["end"] - take[0]["start"] + 0.5)), text)
    run, text = checklist(words)
    if run:
        add(1, "todo", run[0][0], min(MAX_S, max(2.0, run[-1][-1]["end"] - run[0][0]["start"] + 0.8)), text)
    if picture:                                    # the user gave a screenshot, so it comes early
        for sent in sents[1:] or sents:
            add(0.5 if any(norm(w["text"]) in POINT for w in sent) else 0.6, "broll-split", sent[0], 3.5)
    cta = call_to_action(sents)
    if cta:
        add(3, "spotlight", cta, 2.5)
    for w in words:
        if len(plain(w["text"])) <= catalog.LIMITS["backdrop-word"][1] and (
                re.search(r"\d", w["text"]) or norm(w["text"]) in STRONG
                or (len(plain(w["text"])) > 2 and plain(w["text"]).isupper())):
            text = clean_text(plain(w["text"]))[0].upper()
            if text:
                add(4, "backdrop-word", w, 2.0, text)
    for sent in sents[1:]:
        if norm(sent[0]["text"]) in TURN:
            add(5, "lean-in", sent[0], 1.6)
    for sent in sents[1:]:                         # last resort: a zoom on a later sentence
        add(6, "lean-in", sent[0], 1.6)
    return sorted(found, key=lambda f: (f[0], f[1]))


def free(start, seconds, total, taken):
    """Is there room for an effect here, well apart from the others?"""
    end = min(start + seconds, total)
    start = max(0.0, min(start, end - MIN_S))
    return not any(start < e + GAP + 0.5 and end > s - GAP - 0.5 for s, e in taken)


def propose(cuts, picture=None):
    """3 to 5 moments from the shortlist, found in the approved words by fixed rules. Returns items."""
    found = [f for f in candidates(cuts, picture) if f[0] != 7]
    total = cuts["final_duration"]
    chosen, used = [], {}
    # one of each kind first, then a second backdrop word or zoom, only to reach the fewest
    for second_round in (False, True):
        for rank, start, name, w, seconds, text in found:
            enough = FEWEST if (second_round or rank == 6) else MOST
            if len(chosen) >= enough or used.get(name, 0) >= (2 if second_round else 1):
                continue
            if second_round and name not in ("backdrop-word", "lean-in"):
                continue
            if not free(start, seconds, total, [(a, b) for a, b, _ in chosen]):
                continue
            try:
                item, _ = make_item(name, w["i"], -LEAD, round(seconds, 2), {"text": text} if text else {},
                                    picture if name == "broll-split" else None)
            except UserError:
                continue
            chosen.append((start, min(start + seconds, total), item))
            used[name] = used.get(name, 0) + 1
    return [item for _, _, item in sorted(chosen, key=lambda c: c[0])]


def suggest(cuts, name, taken, picture=None, at=None):
    """For an effect the user named: (word number, offset, seconds or None, text or None). With a time,
    only the words there give the text. Without one, the rules pick a free moment. None: nothing found."""
    found = [f for f in candidates(cuts, picture) if f[2] == name]
    if at is not None:
        word, offset = anchor(cuts, at)
        near = next((f for f in found if abs(f[1] - at) <= 1.0), None)
        return word, offset, None, near[5] if near else None
    for _, start, _, w, seconds, text in found:
        if free(start, seconds, cuts["final_duration"], taken):
            return w["i"], -LEAD, round(seconds, 2), text
    return None
