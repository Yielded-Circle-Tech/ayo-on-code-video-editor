"""The first-run settings. Asked once, saved in config/style.json (names go to config/words.txt).

Usage:
  python scripts/choices.py ask                   (start.py, first run) the A, B, C picture, then the clickable
                                                  windows Claude asks with AskUserQuestion
  python scripts/choices.py show                  the same questions as a typed card, the fallback (numbers 1
                                                  to 13 never change). First run (or --picture): also the picture.
  python scripts/choices.py set "<the reply>"     save the answers, then make the picture with them
  python scripts/choices.py accuracy better       speech accuracy: auto, fast or better (not on the card)
  python scripts/choices.py reference "keep"      a later video with a new reference clip: keep or skip its rhythm
  python scripts/choices.py brand "#1E90FF"       the user's brand colour for the-bill and crayon-write

The windows and the card never mention reference clips (an advanced feature). With a new clip in
input/style, start.py studies it first and shows what it measured above the questions. The rhythm is
kept unless the user says "skip reference" (hidden item 14; "14 skip" works too).
--seen "2 words, large" adds what Claude saw in its stills (only words per caption and caption size).
The user's own answers on the card always win over the reference. Colours never come from it.

Items 1 to 6 must be answered on the first run ("ok" alone is not enough). Items 7 to 13 keep
their marked choice with "ok". Nothing is saved unless the whole reply makes sense.
"""
import argparse
import re
from pathlib import Path

import learn_style
from common import INPUT_STYLE, add_to_words, entry, load_style, save_style, say, video_files

ACCEPT = {"ok", "okay", "k", "yes", "y", "fine", "good", "sure", "accept", "default", "defaults", "all good",
          "go", "go ahead", "keep", "keep all", "done", "ok for the rest", "rest ok", "others ok", "the rest ok"}

COLOURS = {"white": "#FFFFFF", "black": "#000000", "yellow": "#FFEB3B", "gold": "#FFC300", "orange": "#FF9500",
           "red": "#FF3B30", "pink": "#FF4FA3", "purple": "#8E44EF", "violet": "#8E44EF", "blue": "#2F80ED",
           "cyan": "#22D3EE", "green": "#34C759", "lime": "#A3E635", "grey": "#BDBDBD", "gray": "#BDBDBD"}
NAMES_OF = {v: k for k, v in reversed(list(COLOURS.items()))}
POSITIONS = {"A": "bottom", "B": "lower", "C": "middle"}
REQUIRED = (1, 2, 3, 4, 5, 6)
TITLES = {1: "names and brands", 2: "captions", 3: "caption text colour", 4: "colour for the spoken word",
          5: "caption position", 6: "caption size", 7: "speed", 8: "pauses", 9: "words per caption",
          10: "filler words", 11: "retakes", 12: "loudness", 13: "quick draft", 14: "reference clip"}

# optional items: number -> (setting, [(value, label, [words the user may type])])
OPTIONS = {
    2: ("captions.mode", [("on", "on (text with a dark outline)", ["on", "yes", "outline", "plain", "normal"]),
                          ("box", "box (dark box behind the text)", ["box", "boxed"]),
                          ("off", "off", ["off", "no", "none"])]),
    6: ("captions.size", [("small", "small", ["small", "smaller"]), ("medium", "medium", ["medium", "normal", "mid"]),
                          ("large", "large", ["large", "big", "bigger", "larger"])]),
    7: ("speed", [(1.0, "natural 1.0", ["natural", "normal", "1.0", "1"]), (1.1, "snappy 1.1", ["snappy", "1.1"]),
                  (1.2, "fast 1.2", ["fast", "1.2"]), ("custom", "custom (like: 7 1.15)", ["custom"])]),
    8: ("pauses", [("relaxed", "relaxed", ["relaxed", "relax", "loose"]),
                   ("balanced", "balanced", ["balanced", "balance", "medium", "normal"]),
                   ("tight", "tight", ["tight", "tighter"])]),
    9: ("captions.words_per_card", [(2, "2", ["2", "two"]), (3, "3", ["3", "three"]), (4, "4", ["4", "four"])]),
    10: ("fillers", [("cut", "cut", ["cut", "remove"]), ("keep", "keep", ["keep"])]),
    11: ("retakes", [("ask", "ask each time", ["ask", "ask each time"]), ("suggest", "suggest", ["suggest", "auto"])]),
    12: ("loudness", [("leave", "leave", ["leave", "leave it", "as is"]),
                      ("even", "even out", ["even", "even out", "even-out", "evenout", "level"])]),
    13: ("draft_first", [(False, "no", ["no", "n", "false", "no draft", "full", "full video", "straight", "render",
                                         "render first", "go straight"]),
                         (True, "yes", ["yes", "y", "true", "draft", "draft first"])]),
    14: ("reference", [("use", "keep", ["use", "yes", "keep", "keep these", "keep them", "keep it"]),
                       ("skip", "skip", ["skip", "no", "none"])]),
}
SPEED_WARN = 1.25


def get(style, path):
    for k in path.split("."):
        style = style[k]
    return style


def put(style, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        style = style.setdefault(k, {})
    style[keys[-1]] = value


def has_reference():
    return bool(video_files(INPUT_STYLE))


def colour_name(hex_or_none):
    if not hex_or_none:
        return "none"
    return NAMES_OF.get(hex_or_none.upper(), hex_or_none)


def parse_colour(text, allow_none):
    t = text.strip().strip(".").lower()
    if allow_none and t in ("none", "no", "off", "no highlight", "nothing"):
        return None, None
    if t in COLOURS:
        return COLOURS[t], None
    m = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", t)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return "#" + h.upper(), None
    names = ", ".join(list(COLOURS)[:10])
    return "error", (f"\"{text.strip()}\" is not a colour I know. Use a name ({names}) or a code like #FFFFFF"
                     + (", or none." if allow_none else "."))


def chosen(n, value, cur):
    return value == cur or (value == "custom" and n == 7 and cur not in (1.0, 1.1, 1.2))


def inline(n, cur, mark):
    """One optional item's choices on one line, the current one marked."""
    out = []
    for value, label, _ in OPTIONS[n][1]:
        if value == "custom":
            label = f"a number like 1.15" if not chosen(n, value, cur) else f"{cur}"
        out.append(label + (f" ({mark})" if chosen(n, value, cur) else ""))
    return ", ".join(out[:-1]) + " or " + out[-1] if len(out) > 1 else out[0]


def optional_lines(style, mark):
    cap = style["captions"]
    return [f"- 7 Speed: {inline(7, style['speed'], mark)}",
            f"- 8 Pauses: {inline(8, style['pauses'], mark)}",
            f"- 9 Words per caption: {inline(9, cap['words_per_card'], mark)}",
            f"- 10 Filler words (um, uh): {inline(10, style['fillers'], mark)}",
            f"- 11 Possible retakes: {inline(11, style['retakes'], mark)}",
            f"- 12 Loudness: {inline(12, style['loudness'], mark)}",
            f"- 13 Quick draft before the full video: {inline(13, style['draft_first'], mark)}"]


def q(header, question, *options):
    """One question in a window. Each option is (label, description, the part it adds to the "set" reply)."""
    return {"header": header, "question": question, "options": list(options)}


def change_windows(style):
    """Items 7 to 13 as two windows, asked after "Change some". The current choice comes first.
    Words per caption is last, so it can be left out when there are no captions."""
    def item(header, question, n, current, *options):
        rows = [(label, desc, f"{n} {word}", value) for label, desc, word, value in options]
        rows.sort(key=lambda r: r[3] != current)
        return q(header, question, *[(label + (" (Recommended)" if value == current else ""), desc, part)
                                     for label, desc, part, value in rows])

    speed, words = style["speed"], style["captions"]["words_per_card"]
    speeds = [("Natural 1.0", "Your own pace", "natural", 1.0), ("Snappy 1.1", "A little faster", "snappy", 1.1),
              ("Fast 1.2", "Clearly faster", "fast", 1.2)]
    if speed not in (1.0, 1.1, 1.2):
        speeds.append((f"{speed}", "Your number", f"{speed}", speed))
    a = [
        item("Speed", "How fast should the video play? For another speed, type a number like 1.15 under Other.",
             7, speed, *speeds),
        item("Pauses", "How tight should the pauses be?", 8, style["pauses"],
             ("Relaxed", "Longer pauses stay", "relaxed", "relaxed"), ("Balanced", "In between", "balanced", "balanced"),
             ("Tight", "Short pauses", "tight", "tight")),
        item("Filler words", "Filler words (um, uh)?", 10, style["fillers"],
             ("Cut", "Remove them", "cut", "cut"), ("Keep", "Leave them in", "keep", "keep")),
        item("Retakes", "When a sentence seems to be said twice?", 11, style["retakes"],
             ("Ask each time", "You decide", "ask", "ask"), ("Suggest", "A suggestion to approve", "suggest", "suggest")),
    ]
    b = [
        item("Loudness", "Loudness?", 12, style["loudness"],
             ("Leave it", "As recorded", "leave", "leave"), ("Even it out", "A steadier volume", "even", "even")),
        item("Quick draft", "Make a quick draft before the full video? Going straight to the full video takes fewer "
             "steps and uses less of your plan.", 13, style["draft_first"],
             ("No", "Straight to the full video, uses less of your plan", "no", False),
             ("Yes", "See a small preview first, uses some of your plan", "yes", True)),
        item("Words", "Words per caption?", 9, words,
             *[(f"{k} words", "On each caption", f"{k}", k) for k in (2, 3, 4)]),
    ]
    return a, b


def windows(style):
    """The first-run settings as clickable windows: (window 1, window 2). A part in brackets is an
    instruction."""
    def named(n, value):
        return next((label for v, label, _ in OPTIONS[n][1] if v == value), str(value))

    now = (f"Speed {named(7, style['speed']) if style['speed'] in (1.0, 1.1, 1.2) else style['speed']}, "
           f"pauses {style['pauses']}, {style['captions']['words_per_card']} words per caption, "
           f"filler words {style['fillers']}, retakes: {named(11, style['retakes'])}, "
           f"loudness: {named(12, style['loudness'])}, quick draft: {named(13, style['draft_first'])}")
    one = [
        q("Position", "Where should the captions sit? Look at the A, B, C picture (saved in output/preview).",
          ("A: bottom", "As in picture A", "5 A"), ("B: lower", "As in picture B", "5 B"),
          ("C: middle", "As in picture C", "5 C"), ("No captions", "Video without text", "2 off")),
        q("Names", "Names or brands you say, so they are spelled right? Type them under Other, with commas.",
          ("No names", "Nothing to add", "1 none"),
          ("Add later", "You can tell me any time", "1 none")),
        q("Other", f"Keep these other settings? {now}.",
          ("Keep them (Recommended)", "You can change them later", ""),
          ("Change some", "Pick what to change next", "(ask windows 3 and 4)")),
    ]
    two = [
        q("Caption look", "How should the captions look?",
          ("Outline (Recommended)", "Text with a dark outline", "2 on"), ("Box", "Dark box behind the text", "2 box")),
        q("Size", "Caption size?", ("Medium (Recommended)", "Fits most videos", "6 medium"),
          ("Large", "Bigger text", "6 large"), ("Small", "Smaller text", "6 small")),
        q("Text colour", "Caption text colour? For another, type a name or a code like #FFFFFF under Other.",
          ("White", "White text", "3 white"), ("Yellow", "Yellow text", "3 yellow")),
        q("Spoken word", "Colour for the word being spoken? For another, type a name or a code under Other.",
          ("None", "Same colour as the rest", "4 none"), ("Yellow", "Yellow", "4 yellow"),
          ("Cyan", "Light blue", "4 cyan"), ("Green", "Green", "4 green")),
    ]
    return one, two


def windows_text(style):
    """The windows as short instructions for Claude."""
    L = ["Ask with AskUserQuestion, one call per window, texts exactly as written (label | description).",
         "The part after -> goes in the reply and is never shown."]
    item = {"Names": 1, "Text colour": 3, "Spoken word": 4}
    item["Speed"] = 7
    notes = ["", " (skip it after No captions)", " (only after Change some)",
             " (only after Change some. No captions: leave out [Words])"]
    for i, window in enumerate((*windows(style), *change_windows(style)), 1):
        L += ["", f"Window {i}{notes[i - 1]}"]
        for asked in window:
            L.append(f"[{asked['header']}] {asked['question']}")
            L += [f"  {label} | {desc} -> {part or '(nothing)'}" for label, desc, part in asked["options"]]
            if asked["header"] in item:
                L.append(f"  typed under Other -> {item[asked['header']]} <their text>")
    L += ["", "Other typed answers: add the item number if missing (position is 5, size is 6).",
          "",
          "Then one call, all parts, one per line: choices.py set \"<the reply>\"",
          "Only if AskUserQuestion is not available: choices.py show, and paste its card."]
    return "\n".join(L)


def card(style, ref=None, first=None, prop=None):
    """The card as a friendly chat message (Markdown). Claude pastes it as it is, not in a code block."""
    ref = has_reference() if ref is None else ref
    first = (not style.get("first_run_done")) if first is None else first
    cap = style["captions"]
    mark = "recommended" if first else "now"
    pos_now = {v: k for k, v in POSITIONS.items()}.get(cap["position"], "B")

    def bullets(n, cur):
        out = []
        for value, label, _ in OPTIONS[n][1]:
            label = label.replace(" (", ": ").replace(")", "")
            out.append(f"- {label}" + (f" ({mark})" if chosen(n, value, cur) and (first is False or n in (2, 6))
                                       else ""))
        return out

    now = (lambda text: f" Now: {text}.") if not first else (lambda text: "")
    L = ["**Your video settings.** I ask these once. You can change any of them later.", "",
         "**1. Any names or brands you say in your videos, like your name or your business?** "
         "Whisper will spell them right. Type none if not.", "",
         "**2. Captions?**", *bullets(2, cap["mode"]), "",
         "**3. Caption text colour?** A colour name like white, or a code like #FFFFFF."
         + now(colour_name(cap["text_colour"])), "",
         "**4. Colour for the word being spoken?** A colour name or a code, or none."
         + now(colour_name(cap.get("highlight_colour"))), "",
         "**5. Where should the captions sit?** Look at the A, B, C picture." + now(pos_now),
         "- A: bottom", "- B: lower", "- C: middle", "",
         "**6. Caption size?**", *bullets(6, cap["size"]), "",
         "**Optional.** Reply ok to keep these as they are:",
         *optional_lines(style, mark),
         "",
         "Example reply: `1 Mama Put Kitchen, 2 on, 3 white, 4 none, 5 B, 6 medium, ok`", "",
         "**Please answer 1 to 6, then ok for the rest.**" if first else "**What would you like to change?**"]
    return "\n".join(L)


def match_option(n, text):
    text = text.strip().strip(".").strip().lower()
    if n == 7:
        m = re.fullmatch(r"(?:custom\s*)?(\d+(?:\.\d+)?)\s*x?", text)
        if m:
            v = float(m.group(1))
            if not 0.5 <= v <= 2.0:
                return "error", f"Speed {v} is out of range. Use a number from 0.5 to 2.0, like 1.15."
            return round(v, 2), None
        if text == "custom":
            return "error", "For a custom speed, add the number, like: 7 1.15"
    for value, label, words in OPTIONS[n][1]:
        plain_label = re.sub(r"\s*\([^)]*\)", "", label).lower()
        if (text in words or text == plain_label) and value != "custom":
            return value, None
    names = ", ".join(label.split(" (")[0] for value, label, _ in OPTIONS[n][1])
    return "error", f"For {n} ({TITLES[n]}) I did not understand \"{text}\". Choose one of: {names}."


LABEL_WORDS = {1: "names", 2: "captions", 3: "colour", 4: "highlight", 5: "position", 6: "size", 7: "speed",
               8: "pauses", 9: "words", 10: "filler", 11: "retakes", 12: "loudness", 13: "draft", 14: "reference"}
HEADINGS = {"needed:", "needed", "optional:", "optional", "required:", "required", "additions:", "settings:",
            "your settings:"}


def clean_value(n, text):
    """Undo what copying the card adds: the label ("Speed:"), [marks] and notes in brackets."""
    t = text.strip()
    if ":" in t:
        head, tail = t.rsplit(":", 1)
        if LABEL_WORDS[n] in head.lower() or (n in (3, 4) and "colo" in head.lower()):
            t = tail.strip()
    if ":" in t and n not in (1, 3, 4):              # a copied bullet: "on: text with a dark outline"
        head = t.split(":", 1)[0].strip().lower()
        if any(head in words or head == label.split(" (")[0] for _, label, words in OPTIONS.get(n, (0, []))[1]):
            t = head
    if n != 1 and re.search(r"\((?:recommended|now)\)", t, re.I):     # a copied line: keep the marked choice
        parts = [x for x in re.split(r",|\bor\b", t) if re.search(r"\((?:recommended|now)\)", x, re.I)]
        if len(parts) == 1:
            t = re.sub(r"\((?:recommended|now)\)", "", parts[0], flags=re.I).strip()
    marked = re.findall(r"\[([^\[\]]+)\]", t)
    if len(marked) == 1 and n != 1:
        t = marked[0]
    t = t.replace("[", "").replace("]", "").strip()
    if n not in (1, 5):
        t = re.sub(r"\s*\([^)]*\)", "", t).strip()      # "on (text with a dark outline)" -> "on"
    return t


def parse_item(n, text, ref):
    t = clean_value(n, text)
    if n == 1:
        if "?" in t:        # the question was copied too: keep only the answer after it
            t = t.rsplit("?", 1)[1]
        t = re.sub(r"(?i)whisper will spell them right\.?|type none if not\.?", "", t).strip()
        if t.lower().strip(".") in ("none", "no", "nothing", "-"):
            return [], None
        names = [x.strip().strip("\"'") for x in re.split(r"[,/]+", t) if x.strip().strip("\"'")]
        if not names:
            return "error", "Item 1 is empty. Write your names and brands, or \"none\"."
        if any(len(x) > 60 for x in names):
            return "error", "One of the names in item 1 is very long. Separate names with commas."
        return names, None
    if n == 3:
        return parse_colour(t, allow_none=False)
    if n == 4:
        return parse_colour(t, allow_none=True)
    if n == 5:
        k = t.lower().strip(".")
        for letter, pos in POSITIONS.items():
            if k in (letter.lower(), pos, f"{letter.lower()} {pos}", f"{letter.lower()}: {pos}"):
                return pos, None
        if k in ("low", "down"):
            return "bottom", None
        if k in ("centre", "center", "mid"):
            return "middle", None
        m = re.search(r"(?i)(?:^|[-_\s\\/])([abc])[-_]?(bottom|lower|middle)?\.(?:jpe?g|png)$", t) or \
            re.search(r"(?i)[-_]([abc])[-_](bottom|lower|middle)\b", t)      # the user named the picture file
        if m:
            return POSITIONS[m.group(1).upper()], None
        return "error", f"For 5 (caption position) pick A, B or C from the pictures (got \"{t}\")."
    if n == 14 and not ref:
        if t.lower() in ("skip", "no", "none") or t.lower().startswith("not needed"):
            return "skip", None
        return "error", "Item 14 is not needed: there is no clip in input/style."
    return match_option(n, t)


def parse(reply, ref=True, first=True, captions_now="on", ref_default=None, ref_fills=()):
    """Return (answers {number: value}, errors [str]). Never raises.
    ref_default: item 14 when the reply leaves it out. ref_fills: items a kept reference answers."""
    text = (reply or "").replace("\r", "").replace("**", "").replace("`", "")
    text = re.sub(r"(?m)^[ \t]*(?:[-*•>]+[ \t]*)+", "", text)     # copied bullets and quote marks
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return {}, ["The reply was empty. Answer items 1 to 6, then \"ok\" for the rest."]
    # a reference clip is not on the card (technical users only): "skip reference" or "keep reference"
    text = re.sub(r"(?i)\b(?:skip|no)\s+(?:the\s+)?reference(?:\s+clip)?\b", "\n14 skip", text)
    text = re.sub(r"(?i)\bkeep\s+(?:the\s+)?reference(?:\s+clip)?\b", "\n14 keep", text)
    # split before each item number at the start of a line, or after ";" or ","
    chunks =re.split(r"(?:^|\n|;|,)\s*(?=(?:1[0-4]|[1-9])(?:\s*[:.)=]\s*|\s+)\S)", text)
    answers, errors, accepted = {}, [], False
    for chunk in chunks:
        chunk = chunk.strip().strip(";,").strip()
        if not chunk:
            continue
        for part in chunk.split("\n"):           # lines without a number: "ok", or a plain option word
            part = part.strip()
            if not part:
                continue
            m = re.match(r"(1[0-4]|[1-9])(?:\s*[:.)=]\s*|\s+)(.+)$", part, re.S)
            if m:
                n, value_text = int(m.group(1)), m.group(2)
                if n != 1 and "," in value_text:          # "6 small, ok"
                    first_part, *rest = [x.strip() for x in value_text.split(",")]
                    if all(x.lower().strip(" .!") in ACCEPT for x in rest if x):
                        value_text, accepted = first_part, True
            elif re.fullmatch(r"(1[0-4]|[1-9])", part):
                errors.append(f"\"{part}\" has a number but no answer. Write it like \"6 medium\".")
                continue
            elif re.fullmatch(r"\d+(\s.*)?", part):
                errors.append(f"There is no item {part.split()[0]}. The items go from 1 to 13.")
                continue
            elif part.lower().strip(" .!") in ACCEPT:
                accepted = True
                continue
            elif part.lower() in HEADINGS:
                continue
            else:
                hits = [k for k in (7, 8, 9, 10, 11, 12, 13) if any(part.lower() in w for _, _, w in OPTIONS[k][1])]
                if len(hits) == 1:
                    n, value_text = hits[0], part
                else:
                    errors.append(f"I did not understand \"{part}\". Start each answer with its number, like \"6 large\".")
                    continue
            value, err = parse_item(n, value_text, ref)
            if err:
                errors.append(err)
                continue
            if n in answers and answers[n] != value:
                errors.append(f"Item {n} was given two different answers. Pick one.")
                continue
            answers[n] = value
    if first and not errors:
        captions = answers.get(2, None)
        need = [1, 2] + ([] if captions == "off" else [3, 4, 5, 6])
        if answers.get(14, ref_default) == "use":
            need = [n for n in need if n not in ref_fills]
        missing = [n for n in need if n not in answers]
        if missing:
            errors.append("Please also answer: " + ", ".join(f"{n} ({TITLES[n]})" for n in missing) + ".")
    return answers, errors


def apply(style, answers):
    names = []
    for n, v in answers.items():
        if n == 1:
            names = v
        elif n == 3:
            style["captions"]["text_colour"] = v
        elif n == 4:
            style["captions"]["highlight_colour"] = v
        elif n == 5:
            style["captions"]["position"] = v
        else:
            put(style, OPTIONS[n][0], v)
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["ask", "show", "set", "accuracy", "reference", "brand"])
    ap.add_argument("reply", nargs="?", default="")
    ap.add_argument("--style-file", help="for tests: use this file instead of config/style.json")
    ap.add_argument("--clip", help="the video (default: the newest in input/raw)")
    ap.add_argument("--picture", action="store_true", help="show: also make the A, B, C picture (first run: always)")
    ap.add_argument("--no-picture", action="store_true")
    ap.add_argument("--seen", default="", help="what the reference stills seem to use: \"2 words, large\"")
    a = ap.parse_args()
    path = Path(a.style_file) if a.style_file else None
    style = load_style(path)

    if a.action in ("ask", "show"):
        if (a.picture or not style.get("first_run_done")) and not (a.no_picture or a.style_file):
            picture(a.clip, final=False)
        if a.action == "ask":
            say("", windows_text(style))
            return 0
        prop = learn_style.pending() if has_reference() else None
        say("", "Paste the card below in the chat as it is (not in a code block):", "", card(style, prop=prop))
        return 0
    if a.action == "accuracy":
        value = a.reply.strip().lower()
        if value not in ("auto", "fast", "better"):
            say("Nothing was saved. Accuracy can be: auto, fast or better.")
            return 1
        style["accuracy"] = value
        save_style(style, path)
        say({"auto": "Saved: accuracy auto (the computer picks the model by its memory).",
             "fast": "Saved: accuracy fast (lighter model, smaller download, less exact).",
             "better": "Saved: accuracy better. The next transcription listens again with the better model "
                       "(about 484 MB to download if it is not there yet)."}[value])
        return 0

    if a.action == "reference":
        return reference_reply(style, path, a.reply, a.seen)
    if a.action == "brand":
        try:
            colour = set_brand(a.reply, path)
        except ValueError as e:
            say(f"Nothing was saved. {e}")
            return 1
        say(f"Saved: your brand colour is {colour}.")
        return 0

    first = not style.get("first_run_done")
    ref = has_reference()
    prop = learn_style.pending() if ref else None
    seen = learn_style.parse_seen(a.seen) if a.seen else {}
    answers, errors = parse(a.reply, ref, first, ref_default="use" if prop else None,
                            ref_fills={learn_style.CARD_ITEM[k] for k in seen} if prop else ())
    if errors:
        say("Nothing was saved. Please fix this and reply again:")
        for e in errors:
            say("- " + e)
        return 1
    names = apply(style, answers)
    kept = None
    if prop:
        kept = answers.get(14, "use") == "use"
        lines, match = learn_style.keep(style, prop, seen, set(answers)) if kept else ([], False)
        if not kept:
            learn_style.skip(style, prop)
    style["first_run_done"] = True
    added = add_to_words("names", names) if (names and not a.style_file) else names
    save_style(style, path)
    cap = style["captions"]
    say("Saved." + (f" Names added to your word list: {', '.join(added)}." if added else ""))
    if kept is not None:
        say_reference(kept, lines, match)
    if cap["mode"] != "off":
        say(f"Captions: {cap['mode']}, {colour_name(cap['text_colour'])} text, highlight "
            f"{colour_name(cap.get('highlight_colour'))}, {cap['position']}, {cap['size']}.")
    else:
        say("Captions: off.")
    if style["speed"] > SPEED_WARN:
        say(f"Note: speed {style['speed']} is above {SPEED_WARN}. Many voices sound rushed above that.")
    say(f"Quick draft before the full video: {'yes' if style['draft_first'] else 'no, straight to the full video'}.")
    if cap["mode"] != "off" and not a.no_picture and not a.style_file:
        picture(a.clip, final=True)
    return 0


KEEP_WORDS = {"keep", "keep these", "keep them", "keep it", "yes", "y", "ok", "okay", "use", "use it", "sure", "fine"}
SKIP_WORDS = {"skip", "no", "n", "no thanks", "dont", "don't", "skip it"}


def say_reference(kept, lines, match):
    if not kept:
        say("Reference clip skipped. I will not ask about this clip again.")
        return
    say("Reference rhythm kept: " + ("; ".join(lines) if lines else "no changes") + ". Your own answers came first.")
    if match:
        say("Speed: matched to its pace right after I listen to your video.")


def reference_reply(style, path, reply, seen_text):
    """A later video with a new reference clip: one question, keep or skip."""
    prop = learn_style.pending()
    if not prop:
        say("No reference clip is waiting for an answer. Nothing was changed.")
        return 0
    t = re.sub(r"[.!]+$", "", (reply or "").strip().lower()).strip()
    if t not in KEEP_WORDS | SKIP_WORDS:
        say("Nothing was saved. Reply keep or skip.")
        return 1
    kept = t in KEEP_WORDS
    seen = learn_style.parse_seen(seen_text) if kept and seen_text else {}
    lines, match = learn_style.keep(style, prop, seen) if kept else ([], False)
    if not kept:
        learn_style.skip(style, prop)
    save_style(style, path)
    say_reference(kept, lines, match)
    return 0


def set_speed(text, path=None):
    """Save the speed the user chose or typed ("1.1", "snappy"). Raises ValueError (nothing saved) when
    it is not a speed. Returns the speed."""
    value, error = match_option(7, str(text))
    if value == "error" or value == "custom":
        raise ValueError(error or "Type a speed like 1.15.")
    style = load_style(path)
    style["speed"] = float(value)
    save_style(style, path)
    return float(value)


def set_brand(text, path=None):
    """Save the brand colour the user typed. Raises ValueError (nothing saved) when it is not a colour."""
    colour, error = parse_colour(text or "", allow_none=False)
    if error:
        raise ValueError(error)
    style = load_style(path)
    style["brand_colour"] = colour
    save_style(style, path)
    return colour


def picture(clip_name, final):
    """The caption picture on the user's own video. Missing video: say so, never fail the card."""
    from common import UserError, find_clip
    try:
        clip = find_clip(clip_name)
    except UserError as e:
        say(f"(No caption picture: {e})")
        return
    import preview_captions
    preview_captions.make(clip, final=final)


if __name__ == "__main__":
    entry(main)
