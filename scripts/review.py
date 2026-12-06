"""The user's review of the words, before anything is cut. Nothing is changed without the user.

Usage:
  python scripts/review.py [clip] status              where this clip is in the review
  python scripts/review.py [clip] unsure              the full transcript for the chat, [?] words numbered
  python scripts/review.py [clip] apply "7 Zuri, 9 ok; 0:21 whats app=WhatsApp; kola=Kola"
                                                       everything the user sent, in one go: numbered answers to
                                                       that list (ok = the word is right) and wrong=right fixes
                                                       (a time first means "on that line"). All or nothing.
                                                       Then it shows every change. (pick and fix still work.)
  python scripts/review.py [clip] open [--word]       open the full words file in the default text app
                                                       (--word: in Microsoft Word, if it is installed)
  python scripts/review.py [clip] restore 2            put a left-out word back (the list is under the transcript)
  python scripts/review.py [clip] changes              the user said "done": show every change (saves nothing)
  python scripts/review.py [clip] approve              the user said ok to the changes: record the approval
  python scripts/review.py [clip] captions keep        the user keeps the saved captions for this video
  python scripts/review.py [clip] speed keep|1.1       the user keeps the saved speed, or picks one, for this video
  python scripts/review.py [clip] plan-ok              the user said ok to the cut plan

The words file is output/<clip>-words.txt (made by transcribe.py). Only fixes the user typed
(in the file or in chat) and spellings from config/words.txt are ever applied.
Approval is saved in work/<clip>/approved.json; find_cuts.py and render.py refuse to run without it.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import modes
import sounds
from common import (FILLERS, OUTPUT, ROOT, UserError, entry, find_clip, fmt_t, load_json, load_style, load_words, norm,
                    open_for_user, rel, save_json, say, clip_name, work_dir)
from effects import plan as effects_plan, timing as effects_timing

UNSURE = "[?]"
HEADER = """# Your words for {clip}. Please check them before anything is cut.
# - Fix any wrong word or name right here, save this file, then go back to the chat.
# - Using Word? Keep it as plain text when you save.
# - Words marked [?] were hard to hear. If the word is right, just leave it (or delete the [?]).
# - Keep the [0:12] times at the start of the lines. They help you find your place.
# - Do not delete words to cut them from the video. Say that in the chat after this step.
# - Spellings from your word list (config/words.txt) are already applied: {applied}
# id: {key}
"""


def words_path(clip):
    return OUTPUT / f"{clip_name(clip)}-words.txt"


def fixes_from_list(words, fixes):
    """Apply config/words.txt [fix] entries (multi-word aware). Returns (texts, [(index, from, to)])."""
    texts = [w["text"] for w in words]
    applied = []
    keys = sorted(fixes.items(), key=lambda kv: -len(kv[0].split()))
    i = 0
    while i < len(texts):
        hit = False
        for wrong, right in keys:
            parts = [norm(p) for p in wrong.split()]
            n = len(parts)
            if [norm(t) for t in texts[i:i + n]] == parts:
                tail = re.search(r"[.,?!]+$", texts[i + n - 1])
                old = " ".join(texts[i:i + n])
                texts[i] = right + (tail.group(0) if tail else "")
                for k in range(i + 1, i + n):
                    texts[k] = ""
                applied.append((i, old, texts[i]))
                i += n
                hit = True
                break
        if not hit:
            i += 1
    return texts, applied


def read_words_text(path):
    """The words file as text. Word may save it with a byte order mark, as Unicode or as old Windows text."""
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def write_words_text(path, text):
    path.write_text(text, encoding="utf-8-sig")      # the mark tells Word and Notepad it is UTF-8


def write_words_file(clip, wj, unsure_idx):
    """Write output/<clip>-words.txt for the user. Keeps the user's edits if the transcript is the same."""
    path = words_path(clip)
    if path.exists() and f"# id: {wj['key']}" in read_words_text(path):
        return path, False
    words = wj["words"]
    texts, applied = fixes_from_list(words, load_words()["fix"])
    lines, cur, start = [], [], None
    for i, (w, t) in enumerate(zip(words, texts)):
        if not t:
            continue
        start = w["start"] if start is None else start
        cur.append(t + (UNSURE if i in unsure_idx else ""))
        if re.search(r"[.?!]$", t) or len(cur) >= 16:
            lines.append(f"[{fmt_t(start)[:-2]}] " + " ".join(cur))
            cur, start = [], None
    if cur:
        lines.append(f"[{fmt_t(start)[:-2]}] " + " ".join(cur))
    note = ", ".join(f"{a} -> {b}" for _, a, b in applied[:6]) or "none"
    OUTPUT.mkdir(exist_ok=True)
    write_words_text(path, HEADER.format(clip=Path(clip).name, applied=note, key=wj["key"]) + "\n"
                     + "\n".join(lines) + "\n")
    return path, True


def read_tokens(path):
    tokens = []
    for line in read_words_text(path).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        s = re.sub(r"^\[\d+:\d+(?:\.\d+)?\]\s*", "", s)
        s = s.replace(UNSURE, "").replace("[ ?]", "")
        tokens += s.split()
    return tokens


def build_approved(words, tokens, list_fixes):
    """Align the user's text to the transcript. Returns (new word list with times, changes)."""
    orig = [w["text"] for w in words]
    sm = difflib.SequenceMatcher(None, [norm(t) for t in orig], [norm(t) for t in tokens], autojunk=False)
    out, changes = [], []
    from_list = {(norm(a), norm(b)) for _, a, b in list_fixes}

    def source(a, b):
        return "your word list" if (norm(a), norm(b)) in from_list else "you"

    for op, a0, b0, c0, d0 in sm.get_opcodes():
        if op == "equal":
            last_changed = -2
            for k in range(b0 - a0):
                w, t = words[a0 + k], tokens[c0 + k]
                out.append(dict(w, text=t))
                if t != w["text"]:
                    if last_changed == k - 1 and changes:       # neighbouring words: one change, "short video" -> "Short Video"
                        c = changes[-1]
                        c["from"], c["to"] = c["from"] + " " + w["text"], c["to"] + " " + t
                        c["source"] = source(c["from"], c["to"])
                    else:
                        changes.append({"at": w["start"], "from": w["text"], "to": t, "source": source(w["text"], t)})
                    last_changed = k
        elif op == "replace":
            span = words[a0:b0]
            t0, t1 = span[0]["start"], span[-1]["end"]
            n = d0 - c0
            old, new = " ".join(w["text"] for w in span), " ".join(tokens[c0:d0])
            if n == b0 - a0:
                for k in range(n):
                    out.append(dict(span[k], text=tokens[c0 + k]))
            else:
                for k in range(n):
                    out.append({"text": tokens[c0 + k], "start": round(t0 + (t1 - t0) * k / n, 3),
                                "end": round(t0 + (t1 - t0) * (k + 1) / n, 3), "p": 1.0})
            changes.append({"at": t0, "from": old, "to": new, "source": source(old, new)})
        elif op == "delete":
            for w in words[a0:b0]:
                out.append(dict(w, hidden=True))
            changes.append({"at": words[a0]["start"], "from": " ".join(w["text"] for w in words[a0:b0]), "to": "",
                            "source": "you", "note": "hidden from captions only"})
        elif op == "insert":
            lo = words[a0 - 1]["end"] if a0 else words[0]["start"]
            hi = words[a0]["start"] if a0 < len(words) else lo + 0.3 * (d0 - c0)
            hi = max(hi, lo + 0.05)
            n = d0 - c0
            for k in range(n):
                out.append({"text": tokens[c0 + k], "start": round(lo + (hi - lo) * k / n, 3),
                            "end": round(lo + (hi - lo) * (k + 1) / n, 3), "p": 1.0, "added": True})
            changes.append({"at": lo, "from": "", "to": " ".join(tokens[c0:d0]), "source": "you"})
    for i, w in enumerate(out):
        w["i"] = i
    return out, changes


def cuts_key(cuts):
    keep = {k: cuts.get(k) for k in ("segments", "removed", "speed", "words")}
    return hashlib.md5(json.dumps(keep, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- gates used by find_cuts.py and render.py
def require_approved(wd, clip):
    ap = load_json(wd / "approved.json")
    wj = load_json(wd / "words.json")
    if not ap or not wj or ap.get("words_key") != wj.get("key"):
        raise UserError(f"Your words are not approved yet. Check {rel(words_path(clip))}, fix anything wrong, "
                        "and type done. Nothing is cut before that.")
    return ap


def plan_stamp(wd, cuts):
    """What an ok covers: the cuts, the kind of edit and, with effects, every effect, its words and times."""
    import caption_check
    mode = modes.saved(wd)
    import broll                                  # B-ROLL (new): imported here, it uses find_cuts
    return {"cuts_key": cuts_key(cuts), "mode": mode, "captions": caption_check.answered(wd),
            "effects_key": effects_plan.key(wd, cuts) if mode == "effects" else None,
            "broll_key": broll.key(wd, cuts) if mode == "effects" else None}


def plan_current(wd, cuts, ok):
    """True when the user's ok still covers exactly what would be rendered."""
    if not cuts or not ok:
        return False
    now = plan_stamp(wd, cuts)
    if now["mode"] == "effects" and (now["effects_key"] is None or now["broll_key"] is None):
        return False                                # B-ROLL (new): b-roll is answered for every Mode 2 video
    if now["captions"] is None:                     # the captions or speed were not confirmed for this video
        return False
    if float(cuts.get("speed", 1.0)) != float(load_style()["speed"]):     # the speed changed since the plan
        return False
    return all(ok.get(k, "clean" if k == "mode" else None) == v for k, v in now.items())


def require_plan_ok(wd):
    ok, cuts = load_json(wd / "plan_ok.json"), load_json(wd / "cuts.json")
    if not cuts:
        raise UserError("There is no cut plan yet.")
    if modes.saved(wd) == "effects":
        rows = effects_plan.rows_of(wd, cuts)
        if sounds.problems(rows):                   # name the file, before the general message
            sounds.require(rows)
        import broll                                # B-ROLL (new): a missing or changed clip is named
        files = [p for p in broll.problems(wd, cuts) if p.startswith("The clip ")]
        if files:
            raise UserError(" ".join(files) + " Put the file back, or change the b-roll, then ok the plan again.")
    if not plan_current(wd, cuts, ok):
        raise UserError("The cut plan has not been approved (or it changed: cuts, effects, their words or times). "
                        "Show the plan and wait for an ok.")


# ---------------------------------------------------------------- commands
def fix_lines(lines, rule, at=None):
    """Apply one fix the user gave ("wrong=right", optionally near a time) to the lines. Returns what changed."""
    if "=" not in rule:
        raise UserError(f"Write a fix like this: wrong=right (got: {rule}).")
    wrong, right = [x.strip() for x in rule.split("=", 1)]
    if not wrong:
        raise UserError("The fix has nothing before the = sign.")
    parts = [re.escape(p) for p in wrong.split()]
    rx = re.compile(r"(?<![\w'])" + r"(?:\[\?\])?\s+".join(parts) + r"(?:\[\?\])?(?![\w'])", re.IGNORECASE)
    target = None
    if at:
        t = parse_time(at)
        stamps = [(i, parse_time(m.group(1))) for i, l in enumerate(lines)
                  for m in [re.match(r"\[(\d+:\d+(?:\.\d+)?)\]", l)] if m]
        before = [i for i, s in stamps if s <= t + 0.5]
        target = before[-1] if before else (stamps[0][0] if stamps else None)
    done = []
    for i, line in enumerate(lines):
        if line.startswith("#") or (target is not None and i != target):
            continue
        new, n = rx.subn(lambda m: right, line)
        if n:
            stamp = re.match(r"\[(\d+:\d+)\]", line)
            done.append(f"  {stamp.group(1) if stamp else '?'}  {wrong} -> {right}" + (f" ({n} times)" if n > 1 else ""))
            lines[i] = new
    if not done:
        raise UserError(f"I could not find \"{wrong}\" in the words file" + (f" near {at}." if at else ".")
                        + " Check the spelling as it is written there. Nothing changed.")
    return done


def parse_time(text):
    try:
        return sum(float(x) * 60 ** k for k, x in enumerate(reversed(text.strip().split(":"))))
    except ValueError:
        raise UserError(f"\"{text}\" is not a time. Write it like 0:21 or 1:05.")


def _file_hash(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def scan_unsure(path):
    """Every word marked [?] in the words file: (line number, token number, word)."""
    found = []
    for li, line in enumerate(read_words_text(path).splitlines()):
        if line.startswith("#"):
            continue
        for ti, tok in enumerate(line.split(" ")):
            if UNSURE in tok:
                found.append((li, ti, tok.replace(UNSURE, "")))
    return found


def unsure_list(clip, wd):
    """The numbered [?] list. Numbers stay the same between replies while only pick edits the file."""
    path = words_path(clip)
    if not path.exists():
        raise UserError("There is no words file yet. Run transcribe.py first.")
    saved = load_json(wd / "unsure.json")
    if saved and saved.get("hash") == _file_hash(path):
        return path, saved
    items = [{"n": n, "line": li, "tok": ti, "word": w, "done": None}
             for n, (li, ti, w) in enumerate(scan_unsure(path), 1)]
    saved = {"hash": _file_hash(path), "items": items, "rebuilt": bool(saved)}
    save_json(wd / "unsure.json", saved)
    return path, saved


def cmd_unsure(clip, wd):
    """The full transcript for the chat. Words that were hard to hear are bold, with their number."""
    path, saved = unsure_list(clip, wd)
    if saved.pop("rebuilt", False):        # the user has now seen the new numbers
        save_json(wd / "unsure.json", saved)
    todo = {(it["line"], it["tok"]): it["n"] for it in saved["items"] if not it["done"]}
    shown = []
    for li, line in enumerate(read_words_text(path).splitlines()):
        if not line.strip() or line.startswith("#"):
            continue
        toks = line.split(" ")
        for ti, tok in enumerate(toks):
            if (li, ti) in todo:
                toks[ti] = f"**{tok.replace(UNSURE, '')}** ({todo[li, ti]})"
        shown.append("- " + re.sub(r"^\[(\d+:\d+(?:\.\d+)?)\]", r"\1", " ".join(toks).replace(UNSURE, "")))
    say("The user cannot see this output: type all of it into your reply, exactly, before you ask anything.", "")
    say("Your full transcript. Please read all of it, because any word can be wrong."
        + (f" {len(todo)} were hard to hear: they are bold, with a number." if todo else ""), "")
    say(*shown)
    say("", ("To fix a numbered word, give its number and the right word, like: 1 Zuri. Any other word"
             if todo else "To fix a word, write it") + " like this: wrong=right.",
        f"Or fix them in the words file: {rel(path)}")
    say(*left_out_lines(wd))


def left_out_lines(wd):
    """The words the speech model wrote where there was no voice, with an unsure guess: left out, listed."""
    gone = (load_json(wd / "words.json") or {}).get("ignored") or []
    if not gone:
        return []
    return ["", f"Left out: {len(gone)} word{'s' if len(gone) != 1 else ''} the speech model wrote where there was "
            "no voice, and it was unsure about them. They are not in the transcript above. Show this list too:",
            *[f"  {n}. {fmt_t(w['start'])} \"{w['text']}\"" for n, w in enumerate(gone, 1)],
            "To put one back, say its number (review.py restore N)."]


def cmd_restore(clip, wd, which):
    """Put a left-out word back into the transcript and the words file, at its own time."""
    wj = load_json(wd / "words.json")
    gone = (wj or {}).get("ignored") or []
    if not str(which).isdigit() or not 1 <= int(which) <= len(gone):
        raise UserError(f"Say the number of a left-out word, 1 to {len(gone)}. Nothing changed." if gone else
                        "No words were left out of this transcript. Nothing changed.")
    back = gone[int(which) - 1]
    path = words_path(clip)
    lines = read_words_text(path).splitlines()
    places = [(li, ti) for li, line in enumerate(lines) if line.strip() and not line.startswith("#")
              for ti, tok in enumerate(line.split(" ")) if ti or not re.match(r"^\[\d+:\d+", tok)]
    texts = [norm(lines[li].split(" ")[ti].replace(UNSURE, "")) for li, ti in places]
    words = wj["words"]
    # where each transcript word is in the file (the user may have changed words there)
    sm = difflib.SequenceMatcher(None, [norm(w["text"]) for w in words], texts, autojunk=False)
    spot = {}
    for op, a0, b0, c0, d0 in sm.get_opcodes():
        for j in range(a0, b0):
            spot[j] = c0 + (j - a0) if op == "equal" or b0 - a0 == d0 - c0 else (d0 - 1 if d0 > c0 else c0 - 1)
    k = sum(1 for w in words if w["start"] < back["start"])      # it goes after the k-th word
    after = spot.get(k - 1, -1) if k else -1
    if after < 0:
        li, ti = places[0] if places else (len(lines), 0)
    else:
        li, ti = places[after]
        ti += 1
    toks = lines[li].split(" ") if li < len(lines) else []
    toks.insert(ti, back["text"])
    if li < len(lines):
        lines[li] = " ".join(toks)
    else:
        lines.append(" ".join(toks))
    words = sorted(words + [{k: back[k] for k in ("text", "start", "end", "p")}], key=lambda w: w["start"])
    for i, w in enumerate(words):
        w["i"] = i
    save_json(wd / "words.json", dict(wj, words=words, ignored=[w for w in gone if w is not back]))
    write_words_text(path, "\n".join(lines) + "\n")
    if (wd / "approved.json").exists():
        (wd / "approved.json").unlink()
        (wd / "plan_ok.json").unlink(missing_ok=True)
        say("Your earlier approval of the words no longer counts: the words changed.")
    say(f"Put back: \"{back['text']}\" at {fmt_t(back['start'])}.", "")
    cmd_changes(clip, wd)


def open_in_word(path):
    """Open a file in Microsoft Word. False when Word is not on this computer."""
    if os.environ.get("AYO_NO_OPEN") or os.environ.get("CI"):
        return False
    cmd = None
    if sys.platform == "darwin":
        if Path("/Applications/Microsoft Word.app").exists():
            cmd = ["open", "-a", "Microsoft Word"]
    elif os.name == "nt":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                exe = winreg.QueryValue(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Winword.exe")
            except OSError:
                continue
            if exe and Path(exe.strip('"')).exists():
                cmd = [exe.strip('"')]
                break
    if not cmd:
        return False
    try:
        subprocess.Popen(cmd + [str((ROOT / path).resolve())])
        return True
    except OSError:
        return False


def cmd_open(clip, word=False):
    """Open the words file: Word when asked for, else the default text app (Word if that fails)."""
    path = words_path(clip)
    if not path.exists():
        raise UserError("There is no words file yet. Run transcribe.py first.")
    in_word = word and open_in_word(path)
    opened = in_word or open_for_user(path)
    if not opened and not word:
        in_word = opened = open_in_word(path)
    if word and not in_word:
        say("I could not find Microsoft Word on this computer.")
    say(("I opened the words file" + (" in Word. " if in_word else ". ") if opened else "") + f"It is here: {rel(path)}.",
        "Fix any word, then save the file" + (" and keep it as plain text." if in_word else "."))


def parse_picks(reply):
    picks = {}
    for part in re.split(r"[,;\n]+", reply):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^#?(\d+)\s*[.:)=-]?\s*(.+)$", part)
        if not m:
            raise UserError(f"I did not understand \"{part}\". Write the number, then the right word, like: 7 Zuri")
        word = m.group(2).strip().strip("\"'")
        if not word:
            raise UserError(f"Number {m.group(1)} has no word after it.")
        picks[int(m.group(1))] = word
    if not picks:
        raise UserError("Write the number, then the right word, like: 7 Zuri")
    return picks


TIME = r"\d+:\d{1,2}(?:\.\d+)?"


def parse_reply(reply):
    """Split the user's reply into numbered answers {n: word} and fixes [(rule, time)].
    Items are separated by new lines or ";". Numbered answers may also be separated by commas."""
    picks, fixes = {}, []
    for item in re.split(r"[;\n]+", reply or ""):
        item = item.strip()
        if not item:
            continue
        if "=" in item:
            m = re.match(rf"^(?:at\s+)?({TIME})\s+(.+)$", item) or re.match(rf"^(.+?)\s+(?:at|@)\s*({TIME})$", item)
            if m and re.fullmatch(TIME, m.group(1)):
                fixes.append((m.group(2).strip(), m.group(1)))
            elif m:
                fixes.append((m.group(1).strip(), m.group(2)))
            else:
                fixes.append((item, None))
        else:
            picks.update(parse_picks(item))
    if not picks and not fixes:
        raise UserError("Write the number and the right word, like: 7 Zuri. Or a fix like: wrong=right")
    return picks, fixes


def reanchor(lines, items):
    """After fixes, find each unchecked [?] word again (a fix can move words on its line)."""
    for li in {it["line"] for it in items if not it["done"]}:
        toks = lines[li].split(" ")
        marks = [ti for ti, t in enumerate(toks) if UNSURE in t]
        mine = sorted((it for it in items if not it["done"] and it["line"] == li), key=lambda it: it["tok"])
        if len(marks) == len(mine):
            for it, ti in zip(mine, marks):
                it["tok"] = ti
            continue
        free = list(marks)
        for it in mine:
            hit = next((ti for ti in free if toks[ti].replace(UNSURE, "") == it["word"]), None)
            if hit is None:
                it["done"] = "changed by a fix"
            else:
                it["tok"] = hit
                free.remove(hit)


def cmd_apply(clip, wd, reply, at=None):
    """Everything the user sent, in one go, all or nothing. Then every change, so they can say ok."""
    picks, fixes = parse_reply(reply)
    if at:
        fixes = [(rule, t or at) for rule, t in fixes]
    path, saved = unsure_list(clip, wd)
    if saved.pop("rebuilt", False) and picks:
        save_json(wd / "unsure.json", saved)
        raise UserError("The words file was changed outside the chat, so the numbers changed. "
                        "Show the new list (review.py unsure) and use the new numbers. Nothing changed.")
    by_n = {it["n"]: it for it in saved["items"]}
    bad = [n for n in picks if n not in by_n]
    if bad:
        raise UserError(f"There is no number {', '.join(map(str, bad))} in the list (1 to {len(by_n)}). Nothing changed.")
    lines = read_words_text(path).splitlines()
    done = []
    for n, word in sorted(picks.items()):
        it = by_n[n]
        toks = lines[it["line"]].split(" ")
        old = toks[it["tok"]].replace(UNSURE, "")
        if norm(word) in ("ok", "okay", "right", "correct", "yes"):
            toks[it["tok"]] = old
            done.append(f"  {n}  \"{old}\" is right")
            it["done"] = "ok"
        else:
            tail = re.search(r"[.,?!]+$", old)
            new = word + (tail.group(0) if tail and not re.search(r"[.,?!]$", word) else "")
            toks[it["tok"]] = new
            done.append(f"  {n}  \"{old}\" -> \"{new}\"")
            it["done"] = new
        lines[it["line"]] = " ".join(toks)
    for rule, t in fixes:
        done += fix_lines(lines, rule, t)          # raises before anything is written
    reanchor(lines, saved["items"])
    write_words_text(path, "\n".join(lines) + "\n")
    saved["hash"] = _file_hash(path)
    save_json(wd / "unsure.json", saved)
    left = sum(1 for it in saved["items"] if not it["done"])
    say("Changed in the words file:", *done)
    if left:
        say(f"{left} marked word{'s' if left != 1 else ''} not mentioned (they stay as they are).")
    say("")
    cmd_changes(clip, wd)


def cmd_fix(clip, rule, at):
    cmd_apply(clip, work_dir(clip), rule, at)


def compute(clip, wd):
    path = words_path(clip)
    wj = load_json(wd / "words.json")
    if not wj or not path.exists():
        raise UserError("There is no transcript to approve yet. Run transcribe.py first.")
    if f"# id: {wj['key']}" not in read_words_text(path):
        raise UserError(f"{rel(path)} belongs to an older transcript. Delete it and run transcribe.py again.")
    tokens = read_tokens(path)
    if not tokens:
        raise UserError(f"{rel(path)} has no words in it. Did it get emptied by mistake?")
    _, list_fixes = fixes_from_list(wj["words"], load_words()["fix"])
    words, changes = build_approved(wj["words"], tokens, list_fixes)
    return wj, words, changes


def show_changes(clip, words, changes, title):
    mine = [c for c in changes if c["source"] == "you"]
    listed = [c for c in changes if c["source"] != "you"]
    say(f"{title} ({len([w for w in words if not w.get('hidden')])} words). Every change:")
    if not changes:
        say("  No changes. The words are used exactly as transcribed.")
    rows = []
    for c in sorted(changes, key=lambda c: c["at"]):
        what = f"\"{c['from']}\" -> \"{c['to']}\"" if c["from"] and c["to"] else (
            f"added \"{c['to']}\"" if c["to"] else f"removed \"{c['from']}\" ({c.get('note', '')})")
        rows.append(f"  {fmt_t(c['at'])}  {what}" + ("  [from your word list]" if c["source"] != "you" else ""))
    for r in rows:                                  # every change: the user approves all of them
        say(r)
    say(f"({len(mine)} by you, {len(listed)} from your word list.)")


def cmd_changes(clip, wd):
    """Show every change the user made, without approving anything yet."""
    _, words, changes = compute(clip, wd)
    show_changes(clip, words, changes, "Your words, not approved yet")
    say("Nothing is saved yet. Say ok to approve these words, or send more fixes.")


def cmd_approve(clip, wd):
    wj, words, changes = compute(clip, wd)
    save_json(wd / "approved.json", {"words_key": wj["key"], "approved_at": time.strftime("%Y-%m-%d %H:%M"),
                                     "words": words, "changes": changes})
    (wd / "plan_ok.json").unlink(missing_ok=True)
    show_changes(clip, words, changes, "Words approved")


def cmd_status(clip, wd):
    wj, ap, ok = load_json(wd / "words.json"), load_json(wd / "approved.json"), load_json(wd / "plan_ok.json")
    path = words_path(clip)
    if not wj:
        say("Step: not transcribed yet.")
    elif not ap or ap.get("words_key") != wj.get("key"):
        n = sum(l.count(UNSURE) for l in read_words_text(path).splitlines()
                if not l.startswith("#")) if path.exists() else 0
        say(f"Step: waiting for the user to check {rel(path)} ({n} words marked [?]).")
    elif not ok:
        say("Step: words approved. Next: show the cut plan and wait for ok.")
    else:
        say("Step: words and cut plan approved. Ready to render.")


def cmd_speed(wd, rest):
    """The user's speed answer for this video: keep the saved one, or a new one (saved by choices.py)."""
    import caption_check
    import choices
    if not rest:
        raise UserError("Say: speed keep, or the speed, like: speed 1.1")
    before = float(load_style()["speed"])
    if " ".join(rest).lower() not in ("keep", "keep it"):
        try:
            choices.set_speed(" ".join(rest))
        except ValueError as e:
            raise UserError(f"{e} Nothing was changed.")
    caption_check.keep_speed(wd)
    now = float(load_style()["speed"])
    cuts = load_json(wd / "cuts.json") or {}
    say(f"Speed for this video: {caption_check.speed_name(now)}.")
    if now != before or (cuts and float(cuts.get("speed", now)) != now):
        say("The cut plan depends on the speed. Next: run find_cuts.py again and show the new plan.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("args", nargs="+", help="[clip] status | unsure | apply REPLY | restore N | open | changes | approve | plan-ok")
    ap.add_argument("--at")
    ap.add_argument("--word", action="store_true", help="open: use Microsoft Word")
    a = ap.parse_args()
    cmds = ("status", "unsure", "apply", "pick", "open", "fix", "changes", "approve", "plan-ok", "restore", "captions", "speed")
    k = next((i for i, x in enumerate(a.args) if x in cmds), None)
    if k is None:
        raise UserError("Say what to do: status, unsure, apply, open, changes, approve or plan-ok.")
    clip = find_clip(a.args[0] if k == 1 else None)
    cmd, rest = a.args[k], a.args[k + 1:]
    wd = work_dir(clip)
    if cmd == "status":
        cmd_status(clip, wd)
    elif cmd == "unsure":
        cmd_unsure(clip, wd)
    elif cmd in ("apply", "pick", "fix"):         # pick and fix are older names for apply
        if not rest:
            raise UserError("Write the answers after the word apply, like: apply \"7 Zuri, 9 ok; kola=Kola\"")
        cmd_apply(clip, wd, " ".join(rest) if cmd == "pick" else "; ".join(rest), a.at)
    elif cmd == "captions":
        if [x.lower() for x in rest] != ["keep"]:
            raise UserError("Say: captions keep. To change them, use the settings questions (choices.py set).")
        import caption_check
        caption_check.keep(wd)
        say("Captions kept for this video: " + caption_check.describe(load_style()).replace("Your captions: ", "") + ".")
    elif cmd == "speed":
        cmd_speed(wd, rest)
    elif cmd == "restore":
        if len(rest) != 1:
            raise UserError("Say which left-out word to put back, like: restore 2")
        cmd_restore(clip, wd, rest[0])
    elif cmd == "open":
        cmd_open(clip, a.word)
    elif cmd == "changes":
        cmd_changes(clip, wd)
    elif cmd == "approve":
        cmd_approve(clip, wd)
    elif cmd == "plan-ok":
        require_approved(wd, clip)
        cuts = load_json(wd / "cuts.json")
        if not cuts:
            raise UserError("There is no cut plan yet. Run find_cuts.py first.")
        import caption_check
        todo = caption_check.open_items(wd)
        if todo:
            raise UserError(f"The {' and the '.join(todo)} {'are' if len(todo) > 1 else 'is'} not confirmed for this "
                            "video. Show the captions and speed window printed with the cut plan (keep or change), "
                            "then ok the plan.")
        if float(cuts["speed"]) != float(load_style()["speed"]):
            raise UserError(f"The cut plan was made at speed {cuts['speed']}, and the speed is now "
                            f"{load_style()['speed']}. Run find_cuts.py again, show the new plan, then ok it.")
        if cuts.get("open"):
            raise UserError("These questions in the cut plan are not answered yet: " + ", ".join(cuts["open"])
                            + ". Ask each one (their words are in the plan), send the answers, then ok the plan.")
        stamp = plan_stamp(wd, cuts)
        if stamp["mode"] == "effects" and (effects_plan.load(wd, cuts) or {}).get("choice") == "list" \
                and effects_timing.load(wd, cuts) is None:
            raise UserError("The cuts changed since the effects were timed. Run choose_effects.py, show the "
                            "effects again, then ask for the ok.")
        if stamp["mode"] == "effects" and stamp["effects_key"] is None:
            raise UserError("The effects are not chosen yet. Ask which effects (or none), then ok the plan.")
        if stamp["mode"] == "effects":
            import broll                            # B-ROLL (new): answered, files there, stills shown
            broll.require(wd, cuts)
            sounds.require(effects_plan.rows_of(wd, cuts))
            from effects import brand
            brand.require(wd, effects_plan.rows_of(wd, cuts))
        save_json(wd / "plan_ok.json", dict(stamp, at=time.strftime("%Y-%m-%d %H:%M")))
        say("Cut plan approved" + (", effects included" if stamp["mode"] == "effects" else "") + ". Ready to render.")


if __name__ == "__main__":
    entry(main)
