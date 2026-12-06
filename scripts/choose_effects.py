"""Choose the effects of a "Clean edit + effects" video, at the cut plan.

Usage (the clip is the one start.py is working on):
  python scripts/choose_effects.py you                 ask how many: few, some or many
  python scripts/choose_effects.py you some            print what Claude reads to pick by meaning
  python scripts/choose_effects.py pick "W;fx;text;why" ...   check and save the picks
        [--unsure W] keeps a word with an unsure time, [--repeat-ok NAME] only when the user asked
  python scripts/choose_effects.py transcript          the full transcript of the finished video
  python scripts/choose_effects.py index               one line for every effect
  python scripts/choose_effects.py rules               fallback: moments found by fixed rules
  python scripts/choose_effects.py list                show the shortlist
  python scripts/choose_effects.py none                no effects
  python scripts/choose_effects.py add NAME [--at 0:12] [--seconds 2] [--text "..."] [--set key=value]
  python scripts/choose_effects.py change 2 [--at 0:20] [--seconds 3] [--text "..."] [--set key=value]
  python scripts/choose_effects.py remove 1,3
  python scripts/choose_effects.py screenshot PATH     the user's picture, needed for broll-split
  python scripts/choose_effects.py colour keep          the user keeps their brand colour for this video
  python scripts/choose_effects.py colour "#1E90FF"     the user's new brand colour (saved by choices.py)
  python scripts/choose_effects.py suggest "1=2" "2=none"  Claude's suggestion, one of the user's own files
        (or none) for every row. Nothing is chosen: it prints the table and the window for the user
  python scripts/choose_effects.py sound use            the user said "Use these": the suggestion, as shown
  python scripts/choose_effects.py sound "1=2" "3=none"  the user's sound for each row, or none
        left: a row, rows like 1,3, or all. right: a number or file name from sounds.py, or none
  python scripts/choose_effects.py                     show what is chosen

Times are finished-video times. Text lines or items are separated by |. Nothing is rendered here:
the user approves the whole plan, effects included, and any later change needs a new ok.
"""
import argparse
from pathlib import Path

import broll
import modes
import sounds
from common import UserError, entry, find_clip, fmt_t, load_json, save_json, say, work_dir
from effects import brand, catalog, pick, plan, timing
from find_cuts import parse_t
from review import require_approved

SHORTLIST = Path(__file__).resolve().parent / "effects" / "shortlist.md"
ASK_PLAN = ("ask \"Use this plan?\": \"ok\" (approve it and render) or \"Not yet\" (changes under Other). On ok: "
            "review.py plan-ok && PY scripts/render.py")
NEXT_RENDER = "Next: show the plan above, then " + ASK_PLAN
ASK_SOUNDS = ("ask the [Colour] and [Sounds] windows above (the ones printed). Never suggest or pick a colour. "
              "Sounds: when the lines above ask for a suggestion, run suggest first and show its table and window. "
              "A sound is chosen only by the user's answer. After them, the plan is shown again and you ask for "
              "the ok")
NEXT_SOUNDS = "Next: show the plan above, the picture and the sound files, then " + ASK_SOUNDS
PICKED = ("Next: improve or drop weak rows first (run pick again with the whole list, at most twice more). Then "
          "show the user \"What I understood\" (main message, likely audience, structure, call to action), the "
          "table exactly as printed, one line on anything you left out, the line about render time, then ")
NEXT_PICKED = PICKED + ASK_PLAN
# B-ROLL (new): b-roll is asked after the effects, before the sounds and the ok
ASK_BROLL = ("ask the [B-roll] window printed above (or the b-roll question it shows), then run its command. The "
             "sounds and \"Use this plan?\" come after it")
NEXT_BROLL = "Next: show the plan above, then " + ASK_BROLL


def window_text():
    """The three choices as one clickable window, for Claude."""
    return "\n".join([
        "One AskUserQuestion window, texts exactly as written (label | description).",
        "The part after -> is never shown.", "",
        "[Effects] Which effects for this video?",
        "  You choose | The editor picks the moments, you approve or change -> choose_effects.py you",
        "  I choose | You name the effects -> choose_effects.py list",
        "  No effects | Cuts and captions only -> choose_effects.py none",
        "A screenshot the user gave for a split screen goes first: choose_effects.py screenshot \"<path>\""])


def amount_window():
    """How many effects, as one clickable window, for Claude."""
    return "\n".join([
        "One AskUserQuestion window, texts exactly as written (label | description).",
        "The part after -> is never shown.", "",
        "[How many] How many effects?",
        "  Few | A light touch, up to about one every 20 seconds -> choose_effects.py you few",
        "  Some | Up to about one every 12 seconds -> choose_effects.py you some",
        "  Many | Up to about one every 8 seconds -> choose_effects.py you many"])


def waiting(rows):
    """True while some effect still needs the user to choose its sound (or to choose again)."""
    return bool(sounds.problems(rows)) or any(r["sound"] is None for r in rows)


def asks(wd, rows, clip):
    """The questions the user still has to answer before the plan's ok: the brand colour, the sounds."""
    from common import clip_name
    return brand.window(wd, rows, clip_name(clip)) + (sound_window(rows) if waiting(rows) else [])


ONE_WINDOW = ["One AskUserQuestion window, texts exactly as written (label | description).",
              "The part after -> is never shown."]


def sound_window(rows):
    """The user's sound files and the sound questions, for Claude. With files: first Claude's suggestion
    (choose_effects.py suggest), then one window to use it, change some, or have no sounds."""
    have = sounds.files()
    L = ["", *sounds.problems(rows), *sounds.listing(), ""]
    if not have:
        return L + search_window(rows)
    if not suggested(rows):
        return L + ["Suggest a sound for each effect before asking: one of the user's files listed above, by its "
                    "number, or none. Go by the file names and what each effect shows; never a file that is not "
                    "listed, never a link. Then ONE call with every row:",
                    "  choose_effects.py suggest \"1=2\" \"2=none\"",
                    "It chooses nothing: it prints the table and the window for the user."]
    return L + suggestion_window(rows)


def search_window(rows):
    """With no sound files yet: fixed search words for each effect (catalog.SOUND_SEARCH), in a table and
    again in the window's own question, so the user sees them while answering."""
    words = [catalog.search_words(r["fx"]) for r in rows]
    L = [f"What to search for on {sounds.PAGE} (short sounds, 1 to 3 seconds):",
         "| Row | Time | Effect | Words | Search for | Or try |", "|---|---|---|---|---|---|"]
    L += [f"| {n} | {fmt_t(r['start'])} | {r['fx']} | {r['said']} | {a} | {b} |"
          for n, (r, (a, b)) in enumerate(zip(rows, words), 1)]
    short = ", ".join(f"{n} {a}" for n, (a, _) in enumerate(words, 1))
    return L + ["", "Show this table exactly as printed, then the window. Use only these search words: never "
                "other words, a file name or a link.", "", *ONE_WINDOW, "",
                f"[Sounds] No sound files yet. Search Pixabay for: {short}. Put the downloads in "
                f"{sounds.WHERE}. What now?",
                "  I added sounds | Show the sound list again -> choose_effects.py",
                "  No sound | No sound on any effect -> choose_effects.py sound all=none"]


def suggested(rows):
    """True when every effect has a suggestion whose file is still there, unchanged."""
    for r in rows:
        name = r.get("suggested")
        if name is None:
            return False
        if name != sounds.NONE:
            path = sounds.folder() / name
            if not path.is_file() or sounds.fingerprint(path) != r.get("suggested_md5"):
                return False
    return bool(rows)


def suggestion_window(rows):
    """The table of suggested sounds and the one window: Use these, Change some, No sounds, Hear them first.
    Change some leads to one question per effect, each button with its row and sound number."""
    have = sounds.files()
    num = {p.name: n for n, p in enumerate(have, 1)}
    shown = lambda name: "no sound" if name == sounds.NONE else name
    L = ["Suggested sounds, from your own files (nothing is chosen yet):",
         "| Row | Time | Effect | Words | Suggested sound |", "|---|---|---|---|---|"]
    L += [f"| {n} | {fmt_t(r['start'])} | {r['fx']} | {r['said']} | {shown(r['suggested'])} |"
          for n, r in enumerate(rows, 1)]
    hear = list(dict.fromkeys(num[r["suggested"]] for r in rows if r["suggested"] != sounds.NONE))
    L += ["", *ONE_WINDOW, "", "[Sounds] Use these sounds for the effects?",
          "  Use these | Each effect gets the sound in the table -> choose_effects.py sound use",
          "  Change some | Choose the sound for each effect -> ask the [Sound N] questions below",
          "  No sounds | No sound on any effect -> choose_effects.py sound all=none"]
    if hear:
        L.append("  Hear them first | Play the suggested sounds -> "
                 + " && ".join(f"PY scripts/sounds.py play {k}" for k in hear) + ", then ask this window again")
    L += ["", "Only after \"Change some\": these questions, up to 4 per window, texts exactly as written. Then ONE "
          "call: choose_effects.py sound, followed by every answer after -> (like \"1=2\" \"2=none\"). A sound "
          "number the user types under Other: ROW=that number."]
    for n, r in enumerate(rows, 1):
        first = r["suggested"]
        L.append(f"[Sound {n}] {fmt_t(r['start'])} {r['fx']}, \"{r['said']}\": which sound?")
        L.append(f"  Keep {shown(first)} | The suggested sound -> {n}={num.get(first, sounds.NONE)}")
        others = [p for p in have if p.name != first][:2 if first != sounds.NONE else 3]
        L += [f"  {p.name} | Sound {num[p.name]} from your list -> {n}={num[p.name]}" for p in others]
        if first != sounds.NONE:
            L.append(f"  No sound | Nothing for this effect -> {n}={sounds.NONE}")
    return L


def row_answers(rows, answers):
    """{item number: (file name or none, fingerprint)} from answers like 1=2, 1,3=none or all=none.
    Every answer is checked before anything is saved."""
    if not rows:
        raise UserError("There are no effects to give a sound to. Choose the effects first.")
    changes = {}
    for answer in answers:
        left, eq, right = (x.strip() for x in str(answer).partition("="))
        picks = [str(n) for n in range(1, len(rows) + 1)] if left.lower() == "all" else \
            [x.strip() for x in left.split(",") if x.strip()]
        if not eq or not right or not picks or not all(x.isdigit() and 1 <= int(x) <= len(rows) for x in picks):
            raise UserError(f"Write it as row=sound, with rows 1 to {len(rows)} or all, like 1=2 or all=none "
                            f"(got: {answer}). Nothing was changed.")
        if right.lower() in (sounds.NONE, "no sound"):
            chosen = (sounds.NONE, None)
        else:
            path = sounds.find(right)
            chosen = (path.name, sounds.fingerprint(path))
        for x in picks:
            changes[rows[int(x) - 1]["item"]] = chosen
    return changes


def set_sounds(wd, cuts, answers, items):
    """Apply the user's answers, like 1=2 or all=none, or "use": the suggestion the user was shown."""
    rows = plan.resolve({"choice": "list", "effects": items}, plan.timed(wd, cuts))[0]
    if [str(x).strip().lower() for x in answers] in (["use"], ["use these"]):
        if not rows or not all(r.get("suggested") is not None for r in rows):
            raise UserError("Not every effect has a suggested sound (the effects changed). Suggest again "
                            "(choose_effects.py suggest) and show the window again. Nothing was changed.")
        for r in rows:
            name = r["suggested"]
            if name != sounds.NONE and (not (sounds.folder() / name).is_file()
                                        or sounds.fingerprint(sounds.folder() / name) != r["suggested_md5"]):
                raise UserError(f"The suggested sound {name} is not in {sounds.WHERE} as it was. Nothing was "
                                "changed. Suggest again from the files there, or ask the user.")
        answers = [f"{n}={r['suggested']}" for n, r in enumerate(rows, 1)]
    changes = row_answers(rows, answers)
    plan.save(wd, "list", [dict(item, **({"sound": changes[n][0], "sound_md5": changes[n][1]} if n in changes else {}))
                           for n, item in enumerate(items)])


def set_suggestion(wd, cuts, answers, items):
    """Claude's suggestion: one of the user's own files, or none, for every row. Nothing is chosen."""
    rows = plan.resolve({"choice": "list", "effects": items}, plan.timed(wd, cuts))[0]
    changes = row_answers(rows, answers)
    left = [str(n) for n, r in enumerate(rows, 1) if r["item"] not in changes]
    if left:
        raise UserError(f"Suggest a sound (or none) for every effect. Missing: row {', '.join(left)}. "
                        "Nothing was saved.")
    plan.save(wd, "list", [dict(item, **({"suggested": changes[n][0], "suggested_md5": changes[n][1]}
                                         if n in changes else {})) for n, item in enumerate(items)])


def section(wd, cuts):
    """The effects part printed under the cut plan."""
    data = plan.load(wd, cuts)
    timed = plan.timed(wd, cuts)
    L = plan.lines(data, timed)
    if data and data["choice"] == "list" and not timed["timing"]:
        L.append("The cuts changed since the effects were timed: run choose_effects.py to time them again.")
    if data is None:
        L += ["After the cut questions are answered, ask this:", window_text()]
    else:
        L += broll.section(wd, cuts)               # B-ROLL (new): its rows, stills or window
        rows = plan.resolve(data, timed)[0]
        if rows:
            L += asks(wd, rows, wd.name)
            L += ["", plan.RENDER_WARNING]
    return L


def options(a, name):
    out = {}
    if a.text is not None:
        key = "text" if "text" in catalog.EFFECTS[name]["text"] + catalog.EFFECTS[name]["extra"] else None
        if not key:
            raise UserError(f"{name} takes no text setting called text. Use --set, with: "
                            f"{', '.join(catalog.EFFECTS[name]['text']) or 'nothing'}.")
        out[key] = a.text
    for pair in a.set:
        if "=" not in pair:
            raise UserError(f"Write a setting like key=value (got: {pair}).")
        k, v = pair.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def checked_save(wd, cuts, items, new=None):
    """Save the list. A new or changed effect that would be skipped is refused, nothing saved."""
    data = {"choice": "list", "effects": items}
    rows, notes = plan.resolve(data, plan.timed(wd, cuts))
    if new is not None and new not in [r["item"] for r in rows]:
        raise UserError(" ".join(notes) + " Nothing was changed.")
    plan.save(wd, "list", items)


def add(wd, cuts, a, items):
    name = catalog.name_of(a.value)
    if not name:
        raise UserError(f"There is no effect called {a.value}. choose_effects.py list shows the shortlist.")
    rule = catalog.EFFECTS[name]
    if rule["blocked"]:
        raise UserError(f"{name} is not available: {rule['blocked']}.")
    picture = plan.keep_picture(wd, a.picture) if a.picture else \
        (plan.screenshot(wd) if rule["picture"] == "needed" else None)
    opts = options(a, name)
    listed = plan.resolve({"choice": "list", "effects": items}, plan.timed(wd, cuts))[0]
    taken = [(r["start"], r["end"]) for r in listed]
    at = parse_t(a.at) if a.at else None
    found = plan.suggest(cuts, name, taken, picture, at)
    if not found:
        raise UserError(f"Say where {name} goes, with a time from the video, like --at 0:12.")
    word, offset, seconds, text = found
    if text and "text" in rule["text"] and "text" not in opts:
        opts["text"] = text                    # the approved words, never made up
    item, gone = plan.make_item(name, word, offset, a.seconds if a.seconds is not None else seconds, opts, picture)
    items = items + [item]
    checked_save(wd, cuts, items, len(items) - 1)
    return gone


def change(wd, cuts, a, items):
    rows, _ = plan.resolve({"choice": "list", "effects": items}, plan.timed(wd, cuts))
    if not str(a.value).isdigit() or not 1 <= int(a.value) <= len(rows):
        raise UserError(f"Give the number of the effect to change, 1 to {len(rows)}.")
    n = rows[int(a.value) - 1]["item"]
    old = items[n]
    opts = dict(old["opts"], **options(a, old["fx"]))
    word, offset = plan.anchor(cuts, parse_t(a.at)) if a.at else (old["word"], old["offset"])
    picture = plan.keep_picture(wd, a.picture) if a.picture else old.get("picture")
    item, gone = plan.make_item(old["fx"], word, offset,
                                a.seconds if a.seconds is not None else old["seconds"], opts, picture)
    item.update({k: old[k] for k in ("sound", "sound_md5") if k in old})
    items = items[:n] + [item] + items[n + 1:]
    checked_save(wd, cuts, items, n)
    return gone


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", nargs="?", default="show",
                    choices=["show", "you", "pick", "rules", "transcript", "index", "list", "none", "add", "change",
                             "remove", "screenshot", "sound", "suggest", "colour", "color"])
    ap.add_argument("values", nargs="*", help="effect name, number(s), picture path, amount, picks or row=sound")
    ap.add_argument("--unsure", type=int, action="append", default=[], help="keep a key word with an unsure time")
    ap.add_argument("--repeat-ok", action="append", default=[], help="the user asked for this effect more than twice")
    ap.add_argument("--clip")
    ap.add_argument("--at")
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--text")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--picture")
    a = ap.parse_args()
    a.value = a.values[0] if a.values else None

    clip = find_clip(a.clip)
    wd = work_dir(clip)
    if modes.of(clip) != "effects":
        raise UserError("This video is a clean edit, so it has no effects. To add them: start.py --mode 2")
    require_approved(wd, clip)
    cuts = load_json(wd / "cuts.json")
    if not cuts:
        raise UserError("There is no cut plan yet. Run find_cuts.py first.")
    if a.action == "list":
        say(SHORTLIST.read_text(encoding="utf-8"),
            "Next: show this list, and let the user name effects (and times) under Other. Then one "
            "choose_effects.py add call per effect, joined with &&.")
        return 0
    if a.action == "index":
        say(*pick.index())
        return 0
    if a.action == "transcript":
        say(*pick.transcript(plan.timed(wd, cuts)))
        return 0
    if a.action == "you":
        if a.value is None:
            say(amount_window())
            return 0
        if a.value not in pick.AMOUNTS:
            raise UserError("How many effects: few, some or many?")
        timing.ensure(clip, wd, cuts)
        saved = load_json(wd / "pick.json") or {}
        save_json(wd / "pick.json", dict(saved, amount=a.value))
        say(*pick.brief(plan.timed(wd, cuts), a.value, plan.screenshot(wd)))
        return 0
    if a.action == "pick" and not a.values:
        raise UserError("pick needs at least one pick, like \"12;lean-in;;the result\".")
    if a.action == "color":
        a.action = "colour"
    if a.action in ("add", "change", "remove", "screenshot", "sound", "suggest", "colour") and not a.value:
        raise UserError(f"{a.action} needs a value, for example: choose_effects.py {a.action} "
                        + {"add": "lean-in --at 0:12", "change": "2 --text \"...\"", "remove": "1,3",
                           "screenshot": "path/to/picture.png", "sound": "\"1=2\" \"3=none\"",
                           "suggest": "\"1=2\" \"2=none\"",
                           "colour": "keep"}[a.action])
    if a.action == "screenshot":
        plan.save_screenshot(wd, a.value)
        say("Screenshot saved for a split screen.")
        return 0

    chosen = (plan.load(wd, cuts) or {}).get("choice") == "list"
    if a.action in ("pick", "rules", "add", "change", "remove", "sound", "suggest", "colour") or \
            (a.action == "show" and chosen):
        timing.ensure(clip, wd, cuts)                 # listens to the final sound once per cut plan
    data = plan.load(wd, cuts)
    items = data["effects"] if data and data["choice"] == "list" else []
    gone = []
    if a.action == "pick":
        picked = pick.check_picks(plan.timed(wd, cuts), a.values, a.unsure, plan.screenshot(wd), a.repeat_ok)
        items = plan.keep_sounds(items, picked)
        plan.save(wd, "list", items)
    elif a.action == "rules":
        items = plan.keep_sounds(items, plan.propose(cuts, plan.screenshot(wd)))
        plan.save(wd, "list", items)
        if len(items) < plan.FEWEST:
            say(f"I found only {len(items)} good moment(s) in the words of this video.")
        gone = [c for i in items for c in i["removed"]]
    elif a.action == "none":
        plan.save(wd, "none")
    elif a.action == "sound":
        set_sounds(wd, cuts, a.values, items)
    elif a.action == "suggest":
        if not sounds.files():
            raise UserError(f"There are no sound files in {sounds.WHERE} to suggest from.")
        set_suggestion(wd, cuts, a.values, items)
    elif a.action == "colour":
        import choices
        if str(a.value).strip().lower() not in ("keep", "keep it"):
            try:
                choices.set_brand(" ".join(a.values))        # the user's own colour: saved by choices.py
            except ValueError as e:
                raise UserError(f"{e} Nothing was changed.")
        say(f"Brand colour for this video: {brand.keep(wd)}.")
    elif a.action == "add":
        gone = add(wd, cuts, a, items)
    elif a.action == "change":
        gone = change(wd, cuts, a, items)
    elif a.action == "remove":
        rows, _ = plan.resolve({"choice": "list", "effects": items}, plan.timed(wd, cuts))
        picks = [x.strip() for x in str(a.value).split(",") if x.strip()]
        if not picks or not all(x.isdigit() and 1 <= int(x) <= len(rows) for x in picks):
            raise UserError(f"Give the numbers to remove, 1 to {len(rows)}.")
        drop = {rows[int(x) - 1]["item"] for x in picks}
        plan.save(wd, "list", [item for n, item in enumerate(items) if n not in drop])

    data = plan.load(wd, cuts)
    say("The user cannot see this output: type the effects into your reply before you ask anything.", "")
    if gone:
        say(f"I removed these from effect text: {' '.join(dict.fromkeys(gone))}")
    if a.action == "pick":
        timed = plan.timed(wd, cuts)
        rows = plan.resolve(data, timed)[0]
        amount = (load_json(wd / "pick.json") or {}).get("amount", "some")
        say(*pick.table(rows, timed), "", *pick.coverage(rows, timed, pick.aim(cuts["final_duration"], amount)), "",
            *pick.review(rows, timed), "")
        if rows:
            say(plan.RENDER_WARNING)
        pending = asks(wd, rows, clip)
        if pending:
            say(*pending)
        say(*broll.section(wd, cuts))              # B-ROLL (new)
        say(f"Video length: {fmt_t(cuts['final_duration'])}.", "",
            PICKED + (ASK_BROLL if broll.waiting(wd, cuts) else ASK_SOUNDS if pending else ASK_PLAN))
        return 0
    for line in section(wd, cuts):
        say(line)
    say(f"Video length: {fmt_t(cuts['final_duration'])}.")
    if data is not None:
        say("", NEXT_BROLL if broll.waiting(wd, cuts) else              # B-ROLL (new)
            NEXT_SOUNDS if asks(wd, plan.rows_of(wd, cuts), clip) else NEXT_RENDER)
    return 0


if __name__ == "__main__":
    entry(main)
