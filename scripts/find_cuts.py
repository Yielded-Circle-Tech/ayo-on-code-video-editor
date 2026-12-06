"""Plan the cuts from the sound itself (not from Whisper's word times).

Usage:
  python scripts/find_cuts.py [clip]                 make the plan, print 10 lines
  python scripts/find_cuts.py --remove R1,R2         approve retakes from the plan
  python scripts/find_cuts.py --keep-take R2         undo an approved retake
  python scripts/find_cuts.py --remove-words 0-8     cut words by their numbers (see --where)
  python scripts/find_cuts.py --fix "whats app=WhatsApp" [--save-fixes]   fix a spelling
  python scripts/find_cuts.py --word 17=WhatsApp      fix one word by its number
  python scripts/find_cuts.py --cut 0:12-0:13.5      cut a part (times of the finished video)
  python scripts/find_cuts.py --keep 0:20-0:21       put a part back (times of the finished video)
  python scripts/find_cuts.py --where 0:12           what is at that time of the finished video
  python scripts/find_cuts.py --verify               check approved retakes by listening again
  python scripts/find_cuts.py --reset                forget all edits for this clip

Writes work/<clip>/cuts.json (for render.py) and work/<clip>/plan.txt (the 10-line plan).
User decisions live in work/<clip>/edits.json.
"""
import argparse
import re
from collections import Counter
from pathlib import Path

import modes
from review import require_approved
from common import (CONFIG, FILLERS, add_to_words, UserError, db_profile, entry, extract_wav, find_clip, fmt_t, load_json,
                    high_profile, high_tail, load_style, load_words, need, norm, pause_rule, probe, read_wav, save_json, say, sound_levels,
                    work_dir)

STOP = {"a", "an", "the", "of", "to", "and", "in", "on", "is", "it", "i", "you", "so", "for", "at", "my", "we"}
NOISY_EDGE = 0.1    # in a noisy room, how far past its own sound a word may reach to its transcript time
RESTART = ["sorry", "let me start again", "let me try again", "start again", "i mean", "wait"]


# ---------------------------------------------------------------- time helpers
def parse_t(s):
    s = s.strip()
    if ":" in s:
        m, sec = s.rsplit(":", 1)
        return int(m) * 60 + float(sec)
    return float(s)


def parse_range(s):
    a, b = re.split(r"\s*(?:-|to)\s*", s.strip(), maxsplit=1)
    a, b = parse_t(a), parse_t(b)
    if b <= a:
        raise UserError(f"The time range {s} ends before it starts.")
    return a, b


class Timeline:
    """Maps raw clip time to finished video time and back."""

    def __init__(self, segments, speed):
        self.segs, self.speed = segments, speed
        self.starts, acc = [], 0.0
        for a, b in segments:
            self.starts.append(acc)
            acc += b - a
        self.total = acc / speed

    def out(self, t):
        for (a, b), s in zip(self.segs, self.starts):
            if t < a:
                return s / self.speed
            if t <= b:
                return (s + t - a) / self.speed
        return self.total

    def back(self, tf):
        tc = tf * self.speed
        for (a, b), s in zip(self.segs, self.starts):
            if tc <= s + (b - a):
                return a + max(0.0, tc - s)
        return self.segs[-1][1] if self.segs else 0.0

    def joins(self):
        return [s / self.speed for s in self.starts[1:]]


# ---------------------------------------------------------------- sound analysis
levels = sound_levels          # the same rule as the transcriber and the checks after a render


def runs(mask):
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            out.append([i, j])
            i = j
        else:
            i += 1
    return out


def find_speech(db, lv, words, protect, hi=None):
    """Speech intervals (seconds) from the loudness profile, plus what was dropped as noise.
    hi: the loudness of the high sounds alone (common.high_profile). A word's soft start or fading end
    is followed in either, so a soft "s" or "f" under a fan's rumble is kept whole."""
    th, loud = lv["threshold"], lv["loud"]
    hi_tail = lv.get("tail_high") if hi is not None else None
    # sound: over the threshold in all sounds, or clearly over the room in the high sounds (the "s" after
    # the silent "k" of "thanks", under a fan). Only loud sound counts as a word on its own (step 4).
    r = runs((db > th) | (hi > hi_tail + 6) if hi_tail is not None else db > th)
    peak = lambda a, b: float(db[a:b].max())
    # 1. tiny low flicks (gate flutter) are not sound
    r = [x for x in r if not (x[1] - x[0] <= 3 and peak(*x) < th + 20)]
    # 2. join fragments of one sound (a gate chops quiet words into pieces)
    merged = []
    for x in r:
        if merged and x[0] - merged[-1][1] <= 5:
            merged[-1][1] = x[1]
        else:
            merged.append(list(x))
    # 3. follow each sound down to just over the room (a word's soft start and fading end), up to 0.4 s,
    # in all sounds or in the high sounds alone, over dips of up to 20 ms (a fading "s" flickers).
    # In a noisy room a word's soft edge cannot be told from the noise in all sounds (a fan rises and
    # falls), so there it is followed in the high sounds only, where the fan is quiet.
    tail = th if (lv.get("noisy") and hi_tail is not None) else lv.get("tail", th)
    n = len(db)
    sound = lambda i: 0 <= i < n and (db[i] > tail or (hi_tail is not None and hi[i] > hi_tail))
    for x in merged:
        for _ in range(40):
            if x[0] > 0 and any(sound(x[0] - 1 - d) for d in range(3)):
                x[0] -= 1
            if x[1] < n and any(sound(x[1] + d) for d in range(3)):
                x[1] += 1
    grown = []
    for x in merged:                        # pieces that grew into each other are one sound (never drop one)
        if grown and x[0] <= grown[-1][1]:
            grown[-1][1] = max(grown[-1][1], x[1])
        else:
            grown.append(x)
    merged = grown
    isl =[{"a": a / 100, "b": b / 100, "loud": peak(a, b) >= loud, "peak": peak(a, b)} for a, b in merged]

    def overlaps_word(x, min_len=0.0, only=None):
        for w in words:
            if only and norm(w["text"]) not in only:
                continue
            if w["end"] > x["a"] and w["start"] < x["b"] and (w["end"] - w["start"]) >= min_len:
                return True
        return False

    words = [w for w in words if w.get("text")]
    # A word's transcript time can run far into the pause after it (or start early). A faint sound there
    # (a breath) belongs to that word only when the word has no clear sound of its own.
    voiced = lambda w: any(y["loud"] and y["a"] < w["end"] and w["start"] < y["b"] for y in isl)
    soft_words = [w for w in words if not voiced(w)]
    keep, dropped = [], []
    for k, x in enumerate(isl):
        near_loud = any(y["loud"] and (y["a"] - x["b"] <= 0.15 and x["a"] - y["b"] <= 0.15)
                        for y in isl[max(0, k - 3): k + 4] if y is not x)
        length = x["b"] - x["a"]
        if x["loud"]:
            if length <= 0.04 and not near_loud and not overlaps_word(x):
                dropped.append({"at": x["a"], "len": round(length, 3), "kind": "click"})
                continue
            keep.append(x)
        elif near_loud or any(w["end"] > x["a"] and w["start"] < x["b"] for w in soft_words):
            keep.append(x)                          # a soft word is never dropped as noise
        else:
            dropped.append({"at": x["a"], "len": round(length, 3), "kind": "faint sound or breath"})
    speech = [[x["a"], x["b"]] for x in keep]
    # a word quieter than the threshold has no sound of its own here: keep it from its transcript time.
    # (A word with sound is kept by its sound, followed down to the room in all or in the high sounds:
    # its transcript time can run far into a pause.)
    quiet = [w for w in words if not any(a < w["end"] and w["start"] < b for a, b in speech)]
    more = [[max(0.0, w["start"] - 0.04), w["end"] + 0.04] for w in quiet]
    if lv["noisy"]:
        # Under noise a word's quiet start or end can be lost in the noise: it reaches out to its transcript
        # time, but never more than NOISY_EDGE past its own sound (the transcript time can run into a pause).
        for w in words:
            own = [(a, b) for a, b in speech if a < w["end"] and w["start"] < b]
            if own:
                a, b = min(x[0] for x in own), max(x[1] for x in own)
                more += [[max(0.0, w["start"] - 0.04, a - NOISY_EDGE), a], [b, min(w["end"] + 0.04, b + NOISY_EDGE)]]
    speech += [x for x in more if x[1] > x[0]]
    return sorted(speech), dropped, quiet


def unheard_speech(speech, words, min_len=0.4):
    """Stretches of clear sound where Whisper heard no words at all (a warm-up, a cough, a word it missed).
    They are only flagged: the user decides. Words deleted in the review still count as heard."""
    stretches = []
    for a, b in speech:
        if stretches and a - stretches[-1][1] < 0.3:
            stretches[-1][1] = b
        else:
            stretches.append([a, b])
    out = []
    heard = [w for w in words if w.get("text")]
    first = min((w["start"] for w in heard), default=0.0)
    last = max((w["end"] for w in heard), default=0.0)
    # every sound before the first word (or after the last) is one flagged stretch, however short:
    # Whisper can invent words in near silence, so the start and end are always worth a look
    lead = [x for x in stretches if x[1] < first - 0.1]
    tail = [x for x in stretches if x[0] > last + 0.4]
    if lead:
        out.append({"start": round(lead[0][0], 3), "end": round(lead[-1][1], 3), "where": "before your first word"})
    for a, b in stretches:
        if [a, b] in lead or [a, b] in tail or b - a < min_len:
            continue
        if any(w["end"] > a - 0.3 and w["start"] < b + 0.3 for w in words):
            continue
        out.append({"start": round(a, 3), "end": round(b, 3)})
    if tail:
        out.append({"start": round(tail[0][0], 3), "end": round(tail[-1][1], 3), "where": "after your last word"})
    return out


def gap_near(speech, t, window=0.45, min_gap=0.04):
    """Middle of the silent gap nearest to time t (None if there is no gap close by)."""
    best = None
    for (a0, b0), (a1, b1) in zip(speech, speech[1:]):
        if a1 - b0 < min_gap:
            continue
        mid = (b0 + a1) / 2
        d = 0 if b0 <= t <= a1 else min(abs(t - b0), abs(t - a1))
        if d <= window and (best is None or d < best[0]):
            best = (d, mid)
    if best is None and speech:
        if t <= speech[0][0] + window:
            return max(0.0, speech[0][0] - 0.02)
        if t >= speech[-1][1] - window:
            return speech[-1][1] + 0.02
    return best[1] if best else None


def subtract(speech, ranges):
    out = []
    for a, b in speech:
        parts = [[a, b]]
        for ra, rb in ranges:
            nxt = []
            for pa, pb in parts:
                if rb <= pa or ra >= pb:
                    nxt.append([pa, pb])
                else:
                    if ra > pa:
                        nxt.append([pa, ra])
                    if rb < pb:
                        nxt.append([rb, pb])
            parts = nxt
        out += [p for p in parts if p[1] - p[0] > 0.02]
    return out


def cut_margins(db, lv, grid):
    """How much silence sits between each cut and the nearest speech, on the kept side and on the
    removed side (milliseconds). Speech means clearly audible sound (the "loud" level), so microphone
    gate flutter does not count. A cut is "close" when either side has less than 40 ms."""
    loud, th = lv["loud"], lv["threshold"]
    n = len(db)
    speechy = db > loud
    for a, b in runs(db > th):            # tiny low blips are trimmed by find_speech, so they do not count
        if b - a <= 3 and db[a:b].max() < th + 20:
            speechy[a:b] = False
    out = []
    edges = [(b, "end") for a, b in grid[:-1]] + [(a, "start") for a, b in grid[1:]]
    for t, side in sorted(edges):
        k = int(round(t * 100))
        step_in, step_out = (-1, 1) if side == "end" else (1, -1)

        def dist(step):
            for d in range(0, 60):
                i = k + step * d + (0 if step > 0 else -1)
                if 0 <= i < n and speechy[i]:
                    return d * 10
            return 600
        kept, cut = dist(step_in), dist(step_out)
        out.append({"at": round(t, 3), "side": side, "kept_ms": kept, "removed_ms": cut, "close": min(kept, cut) < 40})
    return out


# ---------------------------------------------------------------- words
def apply_fixes(words, fixes, per_word):
    """Corrected caption text. Multi-word fixes ("whats app = WhatsApp") replace a run of words."""
    out = [dict(w, text=w["text"]) for w in words]
    keys = sorted(fixes.items(), key=lambda kv: -len(kv[0].split()))
    i = 0
    while i < len(out):
        done = False
        for wrong, right in keys:
            parts = [norm(p) for p in wrong.split()]
            n = len(parts)
            if [norm(w["text"]) for w in out[i:i + n]] == parts:
                tail = re.search(r"[.,?!]+$", out[i + n - 1]["text"])
                out[i]["text"] = right + (tail.group(0) if tail else "")
                for w in out[i + 1:i + n]:
                    w["text"] = ""
                i += n
                done = True
                break
        if not done:
            i += 1
    for k, v in per_word.items():
        k = int(k)
        if 0 <= k < len(out):
            out[k]["text"] = v
    return out


def retake_candidates(words, protect):
    """Repeated phrases, repeated words and restart words. The first take is the suggested removal.
    "likely" means the first take is broken off (no full stop, or "..."); a full sentence that is
    repeated with a new ending is often said on purpose ("We deliver on Monday. We deliver on Friday.")."""
    keys = [norm(w["text"]) for w in words]
    cands, used = [], set()
    i = 0
    while i < len(words):
        # the same word again and again ("yeah, yeah, yeah"): keep the last one
        j = i
        while j + 1 < len(words) and keys[j + 1] == keys[i] and keys[i]:
            j += 1
        if j - i >= 1 and keys[i] not in STOP:
            cands.append({"from_i": i, "to_i": j - 1, "why": "repeated word"})
            used.update(range(i, j))
            i = j + 1
            continue
        found = None
        for n in range(6, 1, -1):
            if i + n > len(words):
                continue
            ph = keys[i:i + n]
            if not all(ph) or len(set(ph)) == 1:
                continue
            if n == 2 and any(p in STOP or len(p) < 3 for p in ph):
                continue
            if n > 2 and not any(len(p) >= 4 and p not in STOP for p in ph):
                continue
            for j in range(i + n, min(len(words) - n + 1, i + n + 7)):
                if keys[j:j + n] == ph:
                    found = (i, j - 1, n)
                    break
            if found:
                break
        if found and not used & set(range(found[0], found[1] + 1)):
            a, b, n = found
            cands.append({"from_i": a, "to_i": b, "why": "repeated"})
            used.update(range(a, b + 1))
            i = b + 1
            continue
        i += 1
    # a broken-off start: one unfinished word, then the sentence starts again ("sh- shoes", "th the")
    from transcribe import COMMON
    for k in range(len(words) - 1):
        t, nxt = words[k]["text"].strip(" .,?!\"'"), keys[k + 1]
        cut_off = t.endswith(("-", "\u2013", "\u2014")) and len(t) > 1
        stub = bool(keys[k]) and nxt.startswith(keys[k]) and nxt != keys[k] and len(keys[k]) <= 4 \
            and keys[k] not in STOP and keys[k] not in COMMON
        if k not in used and (cut_off or stub):
            cands.append({"from_i": k, "to_i": k, "why": "broken-off start"})
            used.add(k)
    text = " ".join(keys)
    for phrase in RESTART:
        for m in re.finditer(r"(?<!\S)" + re.escape(phrase) + r"(?!\S)", text):
            k = text[:m.start()].count(" ") if m.start() else 0
            if k not in used and k > 0:
                start = max(0, k - 6)
                for s in range(k - 1, start - 1, -1):          # back to the start of the broken sentence
                    if re.search(r"[.?!]$", words[s]["text"]):
                        start = s + 1
                        break
                cands.append({"from_i": start, "to_i": k + len(phrase.split()) - 1, "why": f"restart (\"{phrase}\")"})
                used.update(range(start, k + 1))
    cands.sort(key=lambda c: c["from_i"])
    for n, c in enumerate(cands, 1):
        c["id"] = f"R{n}"
        a, b = c["from_i"], c["to_i"]
        c["start"], c["end"] = words[a]["start"], words[b]["end"]
        c["text"] = " ".join(w["text"] for w in words[a:b + 1])[:90]
        c["then"] = " ".join(w["text"] for w in words[b + 1:b + 7])
        broken = all(not re.search(r"[.?!]$", w["text"]) or w["text"].endswith("...") for w in words[a:b + 1])
        c["likely"] = c["why"] != "repeated" or broken
        if not c["likely"]:
            c["note"] = "maybe on purpose"
        touch = {norm(w["text"]) for w in words[max(0, a - 1):b + 2]} & set(protect)
        if touch:
            c["note"] = "touches a protected word, probably not a retake"
            c["likely"] = False
    return cands


def deleted_with_sound(words, speech, edits):
    """Words the user deleted in the words review that still have sound. Deleting hides the caption
    only, so each run of them is asked: cut the sound too, or keep it. (D1, D2, ...)"""
    out, k = [], 0
    while k < len(words):
        if not words[k].get("hidden") or norm(words[k]["text"]) in FILLERS:
            k += 1
            continue
        j = k
        while j + 1 < len(words) and words[j + 1].get("hidden"):
            j += 1
        a, b = words[k]["start"], words[j]["end"]
        if any(s0 < b and a < s1 for s0, s1 in speech):
            out.append({"from_i": k, "to_i": j, "start": round(a, 3), "end": round(b, 3),
                        "text": " ".join(w["text"] for w in words[k:j + 1])[:90]})
        k = j + 1
    for n, d in enumerate(out, 1):
        d["id"] = f"D{n}"
        span = (d["from_i"], d["to_i"])
        if any((r["from_i"], r["to_i"]) == span for r in edits.get("remove", [])):
            d["answer"] = "cut"
        elif span in [tuple(x) for x in edits.get("kept_deleted", [])]:
            d["answer"] = "keep"
    return out


# ---------------------------------------------------------------- main planning
def plan(clip, style, edits):
    wd = work_dir(clip)
    log = wd / "logs" / "find_cuts.log"
    info = probe(clip)
    wav = extract_wav(clip, wd / "audio16k.wav", log=log)
    samples, _ = read_wav(wav)
    db = db_profile(samples)
    # Hard gate: nothing is cut before the user approved the words (review.py approve).
    words = require_approved(wd, clip)["words"]
    cfg = load_words()
    protect = sorted(set(cfg["protect"]))
    speed = float(style["speed"])
    limit, gap = pause_rule(style)
    lv = levels(db)
    hi = high_profile(samples)
    lv["tail_high"] = high_tail(hi)
    duration = len(samples) / 16000

    speech, dropped, too_quiet = find_speech(db, lv, words, protect, hi)
    speech_before_cuts = [list(s) for s in speech]
    said = [w for w in words if w.get("text") and not w.get("hidden")]
    first_word, last_word = (said[0], said[-1]) if said else (None, None)
    if not speech:
        raise UserError("I could not hear any speech in this clip. Check that the microphone was on.")
    removed = []
    unheard = unheard_speech(speech, words)
    cut_u, kept_u = edits.get("cut_unheard", []), edits.get("kept_unheard", [])
    same = lambda u, ranges: any(abs(u["start"] - a) < 0.3 and abs(u["end"] - b) < 0.3 for a, b in ranges)
    for u in unheard:
        if same(u, cut_u):
            removed.append({"start": max(0.0, u["start"] - 0.02), "end": u["end"] + 0.02,
                            "why": "speech with no words heard (you asked to cut it)", "text": ""})
            u["cut"] = True
        elif same(u, kept_u):
            u["kept"] = True
    for n, u in enumerate(unheard, 1):
        u["id"] = f"U{n}"

    # fillers
    filler_cut, filler_kept = [], []
    for w in words:
        if norm(w["text"]) not in FILLERS:
            continue
        if style["fillers"] != "cut" or any(abs(w["start"] - t) <= 0.6 for t in edits.get("keep_fillers", [])):
            filler_kept.append(fmt_t(w["start"]))
            continue
        hit = [s for s in speech if s[1] > w["start"] - 0.1 and s[0] < w["end"] + 0.1]
        others = [o for o in words if o is not w and norm(o["text"]) not in FILLERS and
                  any(s[0] <= (o["start"] + o["end"]) / 2 <= s[1] for s in hit)]
        if hit and not others:
            a, b = min(s[0] for s in hit), max(s[1] for s in hit)
            removed.append({"start": a - 0.01, "end": b + 0.01, "why": "filler", "text": w["text"]})
            filler_cut.append(fmt_t(w["start"]))
        else:
            filler_kept.append(fmt_t(w["start"]))

    # approved retakes and fix-round cuts
    problems = []
    for r in edits.get("remove", []):
        a_i, b_i = r["from_i"], r["to_i"]
        starts_on_protected = norm(words[a_i]["text"]) in protect
        protected_follows = b_i + 1 < len(words) and norm(words[b_i + 1]["text"]) in protect
        if starts_on_protected or protected_follows:
            problems.append(f"{r.get('id', 'retake')} touches a protected word, so it was kept.")
            continue
        # Aim between the kept word and the removed one (Whisper's own times can be 0.5 s off).
        # A removal from the first word starts at the start of the clip; one to the last word runs to the end.
        if a_i == 0:
            s0 = 0.0
        else:
            t0 = (words[a_i - 1]["end"] + words[a_i]["start"]) / 2
            s0 = gap_near(speech, t0, max(0.45, (words[a_i]["start"] - words[a_i - 1]["end"]) / 2 + 0.2))
        if b_i == len(words) - 1:
            s1 = duration
        else:
            t1 = (words[b_i]["end"] + words[b_i + 1]["start"]) / 2
            s1 = gap_near(speech, t1, max(0.45, (words[b_i + 1]["start"] - words[b_i]["end"]) / 2 + 0.2))
        if s0 is None or s1 is None or s1 <= s0:
            problems.append(f"{r.get('id', 'retake')} has no clean gap to cut at, so it was kept.")
            continue
        removed.append({"start": s0, "end": s1, "why": r.get("why", "retake"),
                        "text": " ".join(w["text"] for w in words[a_i:b_i + 1])[:90]})
    for a, b in edits.get("cut", []):
        s0, s1 = gap_near(speech, a, 0.3) or a, gap_near(speech, b, 0.3) or b
        removed.append({"start": min(s0, a), "end": max(s1, b), "why": "you asked to cut it", "text": ""})
    speech = subtract(speech, [(r["start"], r["end"]) for r in removed])
    for a, b in edits.get("keep", []):
        speech.append([a, b])
    speech.sort()
    joined = []
    for s in speech:
        if joined and s[0] <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], s[1])
        else:
            joined.append(list(s))
    speech = joined
    if not speech:
        raise UserError("After the cuts there is nothing left. Undo some cuts and try again.")

    # never cut between a protected word and the word before it
    zones = []
    for k, w in enumerate(words):
        if k and norm(w["text"]) in protect:
            zones.append((words[k - 1]["start"], w["end"] + 0.3, w["text"]))
    in_zone = lambda a, b: next((z[2] for z in zones if z[0] <= a and b <= z[1]), None)

    # pauses: shorten, never remove completely
    lim_src, gap_src = limit * speed, gap * speed
    after, before = max(gap_src * 0.55, 0.045), max(gap_src * 0.45, 0.035)
    segs, shortened, kept_protected = [], 0, []
    removed_ranges = [(r["start"], r["end"]) for r in removed]
    # At most about 100 ms before the first sound that is kept. Never later: a soft first word starts there.
    lead = min(float(style["start_pad"]), 0.10)
    cur = [max(0.0, speech[0][0] - lead * speed), speech[0][1]]
    for (a0, b0), (a1, b1) in zip(speech, speech[1:]):
        g = a1 - b0
        crosses_removal = any(b0 - 0.05 <= ra and rb <= a1 + 0.05 for ra, rb in removed_ranges)
        if not crosses_removal and (g <= lim_src or in_zone(b0, a1)):
            if g > lim_src:
                kept_protected.append({"at": round(b0, 3), "len": round(g, 2), "word": in_zone(b0, a1)})
            cur[1] = b1
            continue
        if not crosses_removal:
            shortened += 1
        cur[1] = b0 + min(after, g / 2)
        segs.append(cur)
        cur = [a1 - min(before, g / 2), b1]
    cur[1] = min(duration, cur[1] + style["end_pad"] * speed)
    segs.append(cur)

    # frame grid (30 fps), merged
    import math
    grid = []
    for a, b in segs:
        a = math.floor(a * 30) / 30
        if not grid and speech[0][0] - a > 0.10 * speed + 1e-6:      # keep the lead-in at about 100 ms
            a += 1 / 30
        b = min(math.ceil(b * 30) / 30, math.floor(duration * 30) / 30)
        if b - a < 2 / 30:
            continue
        if grid and a <= grid[-1][1]:
            grid[-1][1] = max(grid[-1][1], b)
        else:
            grid.append([round(a, 4), round(b, 4)])
    tl = Timeline(grid, speed)

    # caption text: corrected words that survive the cut, in finished time
    # Only the user's own fixes: the approved words, plus fixes they gave in a fix round.
    fixes = {k.lower(): v for k, v in edits.get("fixes", {}).items()}
    fixed = apply_fixes(words, fixes, edits.get("words", {}))
    final_words = []
    for w in fixed:
        mid = (w["start"] + w["end"]) / 2
        if not w["text"] or w.get("hidden") or norm(w["text"]) in FILLERS:
            continue
        # Whisper's times can be 0.3 to 0.5 s early, so a word is only dropped when it sits in a
        # removal the user approved (or a filler). Its caption time comes later from the final audio.
        if any(ra <= mid <= rb for ra, rb in removed_ranges):
            continue
        if mid < grid[0][0] - 0.6 or mid > grid[-1][1] + 0.6:
            continue
        final_words.append({"i": w["i"], "text": w["text"], "start": round(tl.out(w["start"]), 3),
                            "end": round(tl.out(w["end"]), 3)})

    cands = [c for c in retake_candidates(words, protect)
             if not any(r["from_i"] <= c["to_i"] and c["from_i"] <= r["to_i"] for r in edits.get("remove", []))]
    kept_takes = [tuple(x) for x in edits.get("kept_takes", [])]
    for c in cands:
        if (c["from_i"], c["to_i"]) in kept_takes:
            c["answer"] = "keep"
    deleted = deleted_with_sound(words, speech_before_cuts, edits)
    open_ = ([c["id"] for c in cands if not c.get("answer")]
             + [u["id"] for u in unheard if not (u.get("cut") or u.get("kept"))]
             + [d["id"] for d in deleted if not d.get("answer")])
    found = Counter(norm(w["text"]) for w in words if norm(w["text"]) in protect)

    cuts = {
        "clip": clip.name, "speed": speed, "pause_limit": limit, "pause_gap": gap, **lv,
        "raw_duration": round(duration, 3), "final_duration": round(tl.total, 3),
        "segments": grid, "joins": [round(j, 3) for j in tl.joins()],
        "removed": [dict(r, start=round(r["start"], 3), end=round(r["end"], 3)) for r in removed],
        "approved": edits.get("remove", []),
        "pauses_shortened": shortened, "pauses_kept_protected": len(kept_protected), "pauses_kept_at": kept_protected,
        "fillers_cut": filler_cut, "fillers_kept": filler_kept,
        "dropped_noise": [dict(d, at=fmt_t(d["at"])) for d in dropped],
        "candidates": cands, "protected_found": dict(found), "problems": problems, "unheard": unheard,
        "deleted": deleted, "open": open_,
        "too_quiet": [{"i": w["i"], "text": w["text"], "at": round(w["start"], 3),
                       "where": "first" if w is first_word else "last" if w is last_word else ""} for w in too_quiet],
        "cut_margins": cut_margins(db, lv, grid),
        "words": final_words, "hdr": info["hdr"], "source_fps": info["fps"], "vfr": info["vfr"],
    }
    save_json(wd / "cuts.json", cuts)
    lines = plan_lines(cuts, style)
    (wd / "plan.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cuts, lines, tl


def plan_lines(c, style):
    cap = style["captions"]
    L = [f"Length: {fmt_t(c['raw_duration'])} -> about {fmt_t(c['final_duration'])}"
         + (f" (speed {c['speed']}x)" if c["speed"] != 1 else ""),
         *ends_lines(c, style),
         f"Pauses: {c['pauses_shortened']} longer than {c['pause_limit']} s shortened to {c['pause_gap']} s."]
    for p in c.get("pauses_kept_at", []):
        L.append(f"Pause kept whole: {fmt_t(p['at'])} in your clip, {p['len']} s, because the protected word "
                 f"\"{p['word']}\" follows (it is never cut away from the word before it).")
    if c["fillers_cut"] or c["fillers_kept"]:
        L.append(f"Fillers (um, uh): {len(c['fillers_cut'])} cut, {len(c['fillers_kept'])} kept.")
    for r in c["removed"]:
        if r["why"] not in ("filler",) and not r["why"].startswith("speech with no words"):
            L.append(f"Cut: {fmt_t(r['start'])} {r['why']}" + (f": \"{r['text'][:50]}\"" if r["text"] else ""))
    for u in c.get("unheard", []):
        where = f"{fmt_t(u['start'])} to {fmt_t(u['end'])} in your clip" + (f" ({u['where']})" if u.get("where") else "")
        if u.get("cut"):
            L.append(f"FLAG {u['id']} CUT (you asked): {where}, speech with no words heard.")
        elif u.get("kept"):
            L.append(f"FLAG {u['id']} KEPT (you said keep): {where}, speech with no words heard.")
        else:
            L.append(f"FLAG {u['id']} QUESTION: {where}, speech with no words heard. Cut it or keep it?")
    if c["candidates"]:
        likely = sum(1 for k in c["candidates"] if k.get("likely"))
        L.append(f"Possible retakes: {len(c['candidates'])} ({likely} likely). Each is asked: cut it or keep it.")
        for k in c["candidates"]:
            note = f" [{k['note']}]" if k.get("note") else ""
            said = "kept (you said keep)" if k.get("answer") else "waiting for your answer"
            L.append(f"  {k['id']} {fmt_t(k['start'])} {k['why']}: \"{k['text']}\" then \"{k['then']}\"{note}: {said}")
    for d in c.get("deleted", []):
        said = {"cut": "sound cut (you said so)", "keep": "sound kept, caption hidden (you said so)"}.get(
            d.get("answer"), "waiting for your answer")
        L.append(f"Deleted in the words review, sound still there: {d['id']} {fmt_t(d['start'])} \"{d['text']}\": {said}")
    if c["protected_found"]:
        L.append("Protected words kept: " + ", ".join(f"{k} x{v}" for k, v in c["protected_found"].items()))
    if c["dropped_noise"]:
        L.append(f"Dropped as noise: {len(c['dropped_noise'])} (listed in the notes to check by ear)")
    close = [m for m in c.get("cut_margins", []) if m["close"]]
    if close:
        L.append(f"Close cuts to check by ear: {len(close)} (" + ", ".join(fmt_t(m["at"]) for m in close) + ")")
    for q in c.get("too_quiet", []):
        place = {"first": "Your first word", "last": "Your last word"}.get(q["where"], "The word")
        L.append(f"Check by ear: {place} \"{q['text']}\" at {fmt_t(q['at'])} in your clip is very quiet. I kept it "
                 "from its transcript time. Please listen to it.")
    if c["noisy"]:
        L.append("Background is noisy, so some pauses may stay in.")
    for p in c["problems"]:
        L.append("Note: " + p)
    L.append(f"Captions: {cap['mode']}, {cap['position']}, {cap['size']}, {cap['words_per_card']} words.")
    if c.get("open"):
        L.append("Waiting for your answers: " + ", ".join(c["open"]) + ". No ok before every one is answered.")
    return L


def question_lines(c):
    """One question per open decision, with its own words in it, for the question windows. The words
    are in the question itself: what is written in the chat around a window may not be shown."""
    qs = []
    for k in c.get("candidates", []):
        if k["id"] in c.get("open", []):
            note = f" ({k['note']})" if k.get("note") else ""
            qs.append((f"[{k['id']}] At {fmt_t(k['start'])} in your clip, {k['why']}: \"{k['text']}\", then "
                       f"\"{k['then']}\"{note}. Cut the first one?",
                       f"Cut it | Take it out of the video -> --remove {k['id']}",
                       f"Keep it | Leave it in -> --keep-take {k['id']}"))
    for u in c.get("unheard", []):
        if u["id"] in c.get("open", []):
            where = f" ({u['where']})" if u.get("where") else ""
            qs.append((f"[{u['id']}] {fmt_t(u['start'])} to {fmt_t(u['end'])} in your clip{where}: sound, but no words "
                       "were heard. Cut it?",
                       f"Cut it | Take this sound out -> --remove-unheard {u['id']}",
                       f"Keep it | Leave it in -> --keep-unheard {u['id']}"))
    for d in c.get("deleted", []):
        if d["id"] in c.get("open", []):
            qs.append((f"[{d['id']}] At {fmt_t(d['start'])} in your clip you deleted \"{d['text']}\" from the words. "
                       "Its sound is still in the video. Cut the sound too?",
                       f"Cut sound | Take the sound out too -> --cut-deleted {d['id']}",
                       f"Keep sound | Only the caption is gone -> --keep-deleted {d['id']}"))
    if not qs:
        return []
    L = ["", f"Questions: {len(qs)}. AskUserQuestion, up to 4 questions per window, every question below, texts "
         "exactly as written (label | description; the part after -> is never shown). Then ONE call with every "
         "answer: find_cuts.py followed by the parts after ->, joined (several ids in one flag: R1,R2)."]
    for q, *options in qs:
        L += [q, *[f"  {o}" for o in options]]
    return L


def ends_lines(c, style):
    """Where the finished video starts and ends, in words, so nobody has to look it up."""
    w = [x["text"] for x in c.get("words", [])]
    if not w:
        return [f"Starts on the first word. Ends {style['end_pad']} s after the last word."]
    head, tail = " ".join(w[:7]), " ".join(w[-7:])
    return [f"Starts on: \"{head}{'...' if len(w) > 7 else ''}\"",
            f"Ends on: \"{'...' if len(w) > 7 else ''}{tail}\" (then {style['end_pad']} s)"]


# ---------------------------------------------------------------- verify (listen again)
def verify(clip, cuts):
    need("numpy", "faster_whisper")
    import numpy as np
    from common import choose_model, load_model, transcribe_samples, whisper_hint
    wd = work_dir(clip)
    samples, sr = read_wav(extract_wav(clip, wd / "audio16k.wav"))
    words = require_approved(wd, clip)["words"]
    protect = set(load_words()["protect"])
    todo = [r for r in cuts["removed"] if r["why"] != "filler"]
    if not todo:
        say("Nothing to check: no retakes are approved.")
        return
    model = load_model(choose_model(load_style()))
    prompt, hot = whisper_hint(load_words())
    fade = int(0.008 * sr)
    out = []
    for r in todo:
        a, b = max(0.0, r["start"] - 3.5), min(len(samples) / sr, r["end"] + 3.5)
        left = samples[int(a * sr):int(r["start"] * sr)].astype(np.float32)
        right = samples[int(r["end"] * sr):int(b * sr)].astype(np.float32)
        if len(left) > fade and len(right) > fade:
            left[-fade:] *= np.linspace(1, 0, fade)
            right[:fade] *= np.linspace(0, 1, fade)
        piece = np.concatenate([left, right]).astype(np.int16)
        got = transcribe_samples(model, piece, db_profile(piece), prompt, hot, cuts["threshold"])
        # only words well inside the window: a word cut by the window edge is not heard either
        inner = lambda w: (a == 0 or w["start"] >= a + 0.6) and (b >= len(samples) / sr or w["end"] <= b - 0.6)
        expect = [w for w in words if inner(w) and not (r["start"] <= (w["start"] + w["end"]) / 2 <= r["end"])]
        gone = [w for w in words if r["start"] <= (w["start"] + w["end"]) / 2 <= r["end"]]
        have = Counter(norm(w["text"]) for w in got)
        need_c = Counter(norm(w["text"]) for w in expect if norm(w["text"]) not in FILLERS)
        lost = [k for k, n in need_c.items() if have[k] < n and k not in protect]
        out.append({"start": fmt_t(r["start"]), "removed": " ".join(w["text"] for w in gone)[:80],
                    "also_lost": lost, "ok": not lost})
    save_json(wd / "verify.json", out)
    for v in out:
        say(f"{v['start']} removes \"{v['removed'][:60]}\": " +
            ("ok, nothing else lost." if v["ok"] else f"CHECK, may also lose: {', '.join(v['also_lost'])}"))


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--remove", help="approve retakes, for example R1,R2")
    ap.add_argument("--keep-take", help="the user said keep: possible retakes, for example R1,R2 (also undoes a cut)")
    ap.add_argument("--cut-deleted", help="cut the sound of words the user deleted, for example D1")
    ap.add_argument("--keep-deleted", help="keep the sound of words the user deleted, for example D1")
    ap.add_argument("--remove-words", action="append", default=[], help="cut words by number, for example 0-8")
    ap.add_argument("--remove-unheard", help="cut flagged speech with no words heard, for example U1 (the user decided)")
    ap.add_argument("--keep-unheard", help="undo, for example U1")
    ap.add_argument("--keep-filler", action="append", default=[], help="keep one filler, time in YOUR CLIP, e.g. 1:34.3")
    ap.add_argument("--fix", action="append", default=[], help="wrong=right")
    ap.add_argument("--save-fixes", action="store_true", help="also save the fixes to config/words.txt")
    ap.add_argument("--word", action="append", default=[], help="number=text")
    ap.add_argument("--cut", action="append", default=[], help="finished-video time range to cut")
    ap.add_argument("--keep", action="append", default=[], help="finished-video time range to put back")
    ap.add_argument("--where")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    need("numpy")

    clip = find_clip(a.clip)
    wd = work_dir(clip)
    require_approved(wd, clip)
    style = load_style()
    edits = {} if a.reset else (load_json(wd / "edits.json", {}) or {})
    old = load_json(wd / "cuts.json")
    old_tl = Timeline(old["segments"], old["speed"]) if old else None

    if a.where:
        if not old_tl:
            raise UserError("There is no cut plan yet.")
        t = old_tl.back(parse_t(a.where))
        words = require_approved(wd, clip)["words"]
        near = [w for w in words if abs(w["start"] - t) < 2.5]
        say(f"{a.where} in the video is {fmt_t(t)} in your clip: " +
            " ".join(f"[{w['i']}]{w['text']}" for w in near[:12]))
        return

    if a.remove:
        cands = {c["id"]: c for c in (old or {}).get("candidates", [])}
        for rid in [x.strip().upper() for x in a.remove.split(",") if x.strip()]:
            if rid not in cands:
                raise UserError(f"{rid} is not in the current plan. The plan lists: {', '.join(cands) or 'none'}.")
            c = cands[rid]
            edits.setdefault("remove", []).append({"id": rid, "from_i": c["from_i"], "to_i": c["to_i"],
                                                   "why": "retake" if c["why"] == "repeated" else c["why"]})
            edits["kept_takes"] = [x for x in edits.get("kept_takes", []) if tuple(x) != (c["from_i"], c["to_i"])]
    for flag, answer in ((a.cut_deleted, "cut"), (a.keep_deleted, "keep")):
        known = {d["id"]: d for d in (old or {}).get("deleted", [])}
        for did in [x.strip().upper() for x in (flag or "").split(",") if x.strip()]:
            if did not in known:
                raise UserError(f"{did} is not in the current plan. The plan lists: {', '.join(known) or 'none'}.")
            span = [known[did]["from_i"], known[did]["to_i"]]
            edits["remove"] = [r for r in edits.get("remove", []) if [r["from_i"], r["to_i"]] != span]
            edits["kept_deleted"] = [x for x in edits.get("kept_deleted", []) if x != span]
            if answer == "cut":
                edits.setdefault("remove", []).append({"id": did, "from_i": span[0], "to_i": span[1],
                                                       "why": "words you deleted"})
            else:
                edits.setdefault("kept_deleted", []).append(span)
    nwords = len((load_json(wd / "approved.json") or {}).get("words", []))
    for rng in a.remove_words:
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", rng)
        if not m:
            raise UserError(f"Write word numbers like 0-8 (got: {rng}).")
        x, y = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 0 <= x <= y < nwords:
            raise UserError(f"Word numbers go from 0 to {nwords - 1}. Check {rng} with --where.")
        edits.setdefault("remove", []).append({"id": f"W{x}-{y}", "from_i": x, "to_i": y, "why": "mistake"})
    for t in a.keep_filler:
        edits.setdefault("keep_fillers", []).append(round(parse_t(t), 3))
    if a.remove_unheard or a.keep_unheard:
        flagged = {u["id"]: u for u in (old or {}).get("unheard", [])}
        for uid in [x.strip().upper() for x in (a.remove_unheard or "").split(",") if x.strip()]:
            if uid not in flagged:
                raise UserError(f"{uid} is not in the current plan. The plan lists: {', '.join(flagged) or 'none'}.")
            edits.setdefault("cut_unheard", []).append([flagged[uid]["start"], flagged[uid]["end"]])
            edits["kept_unheard"] = [r for r in edits.get("kept_unheard", [])
                                     if not (abs(r[0] - flagged[uid]["start"]) < 0.3 and abs(r[1] - flagged[uid]["end"]) < 0.3)]
        for uid in [x.strip().upper() for x in (a.keep_unheard or "").split(",") if x.strip()]:
            if uid not in flagged:
                raise UserError(f"{uid} is not in the current plan. The plan lists: {', '.join(flagged) or 'none'}.")
            u = flagged[uid]
            edits["cut_unheard"] = [r for r in edits.get("cut_unheard", [])
                                    if not (abs(r[0] - u["start"]) < 0.3 and abs(r[1] - u["end"]) < 0.3)]
            edits.setdefault("kept_unheard", []).append([u["start"], u["end"]])
    if a.keep_take:
        ids = {x.strip().upper() for x in a.keep_take.split(",") if x.strip()}
        cands = {c["id"]: c for c in (old or {}).get("candidates", [])}
        cands.update({r["id"]: r for r in edits.get("remove", []) if r.get("id")})
        unknown = sorted(ids - set(cands))
        if unknown:
            raise UserError(f"{', '.join(unknown)} is not in the current plan. The plan lists: {', '.join(cands) or 'none'}.")
        edits["remove"] = [r for r in edits.get("remove", []) if r.get("id") not in ids]
        for rid in ids:
            span = [cands[rid]["from_i"], cands[rid]["to_i"]]
            if span not in edits.setdefault("kept_takes", []):
                edits["kept_takes"].append(span)
    for f in a.fix:
        if "=" not in f:
            raise UserError(f"Write a fix like this: wrong=right (got: {f}).")
        wrong, right = [x.strip() for x in f.split("=", 1)]
        edits.setdefault("fixes", {})[wrong.lower()] = right
        if a.save_fixes:
            save_fix(wrong, right)
    for wv in a.word:
        k, v = wv.split("=", 1)
        edits.setdefault("words", {})[str(int(k))] = v.strip()
    for r in a.cut + a.keep:
        if not old_tl:
            raise UserError("There is no cut plan yet, so times cannot be matched.")
    for r in a.cut:
        x, y = parse_range(r)
        edits.setdefault("cut", []).append([round(old_tl.back(x), 3), round(old_tl.back(y), 3)])
    for r in a.keep:
        x, y = parse_range(r)
        ra, rb = old_tl.back(x), old_tl.back(y)
        if rb - ra < 0.05:      # the range was cut out entirely: put back what was removed there
            near = [rr for rr in old["removed"] if rr["start"] - 0.3 <= ra <= rr["end"] + 0.3]
            if near:
                ra, rb = near[0]["start"], near[0]["end"]
        edits.setdefault("keep", []).append([round(ra, 3), round(rb, 3)])
    save_json(wd / "edits.json", edits)

    cuts, lines, _ = plan(clip, style, edits)
    if a.verify:
        verify(clip, cuts)
        return
    say("The user cannot see this output: type the plan into your reply before you ask anything.", "")
    import caption_check
    for line in lines + question_lines(cuts) + caption_check.lines(clip):
        say(line)
    if modes.of(clip) == "effects":
        import choose_effects                 # imported here: it uses this file's time reader
        for line in choose_effects.section(wd, cuts):
            say(line)
    if a.remove or a.remove_words:       # a retake or words were cut just now: listen again, same call
        say("")
        verify(clip, cuts)


def save_fix(wrong, right):
    """The user asked to keep this spelling for every video: add it to config/words.txt [fix]."""
    add_to_words("fix", [f"{wrong} = {right}"])


if __name__ == "__main__":
    entry(main)
