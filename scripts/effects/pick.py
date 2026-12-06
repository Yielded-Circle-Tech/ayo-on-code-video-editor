"""The effects index and "You choose": Claude picks moments by meaning, these rules check every pick.

Claude reads only the index and the numbered transcript printed here. A pick is a key word, an effect,
the on-screen text and a one line reason. The text must be words the user said near that word, in
order, with matching numbers. A title keeps the whole sentence, a "not" is never dropped, an effect
that crosses words out needs a sentence that rejects them, and a bare list number is never shown. The
same effect is used at most twice unless the user asks. Brand looks, and effects that draw words or
numbers nobody said, are only used when the user names them. Stdlib only.
"""
import re
import unicodedata

import sounds
from common import UserError, fmt_t, norm
from effects import catalog, plan, timing

AMOUNTS = {"few": 20, "some": 12, "many": 8}        # about one effect every this many seconds
NEAR_WORDS = 25                                     # how far from the key word the on-screen words may be
NEAR_LIST = 60                                      # a list or a number may be further away
# words that turn the meaning round: dropping one would put the opposite on screen
REVERSERS = set("not never no none nobody nothing neither nor without stop avoid quit cannot ain't can't cant "
                "don't dont doesn't doesnt didn't didnt isn't isnt aren't arent wasn't wasnt weren't werent won't "
                "shouldn't shouldnt couldn't couldnt wouldn't wouldnt haven't havent hasn't hasnt".split())
REJECTS = REVERSERS | {"myth", "wrong", "mistake", "forget", "bad", "fake", "lie", "lies"}
NEG_REACH = 6                                       # this many words back, in the same clause
CROSSES = ("reject-stamp", "huge-strike")           # effects that cross their words out
LIST_MARKS = set("number step point tip reason rule part first second third fourth fifth sixth firstly "
                 "secondly next finally lastly".split())
TWICE = 2                                           # the same effect at most this often, unless asked
NUMBERS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
NUMBERS.update({w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
PAUSE = 0.6                                         # a silence this long also ends a sentence


# ---------------------------------------------------------------- the index
def pickable(name):
    return not (catalog.EFFECTS[name]["blocked"] or name in catalog.BRAND or name in catalog.DRAWS)


def index_line(name):
    rule, slots = catalog.EFFECTS[name], catalog.SLOTS.get(name, {})
    shows, best = catalog.INDEX[name]
    needs = (["your screenshot"] if rule["picture"] == "needed" else []) + list(rule["text"])
    needs = ", ".join(needs) or "nothing"
    if rule["extra"]:
        needs += f" (may add: {', '.join(rule['extra'])})"
    longest = ", ".join(f"{k} {most}x{letters}" + (" whole sentence" if kind == "title" else "")
                        for k, (most, letters, kind) in slots.items()) or "no text"
    brand = f"brand look: yes ({catalog.BRAND[name]})" if name in catalog.BRAND else "brand look: no"
    if name in catalog.DRAWS:
        brand += f", by name only: draws {catalog.DRAWS[name]}"
    return " | ".join((name, shows, best, needs, longest, brand))


def index():
    """One line for every effect that can run by name."""
    return [index_line(n) for n, r in catalog.EFFECTS.items() if not r["blocked"]]


# ---------------------------------------------------------------- words said
def tokens(text):
    """Comparison tokens of a text: lower case, numbers as digits ("twenty one" and "21" are the same)."""
    out = []
    for raw in re.split(r"[\s\-/]+", str(text).lower().replace("’", "'")):
        s = "".join(c for c in raw if unicodedata.category(c) != "Sc").strip(".,;:!?\"'()[]")
        if re.fullmatch(r"\d[\d,]*(\.\d+)?%?", s):
            parts = [s.replace(",", "").rstrip("%")] + (["%"] if s.endswith("%") else [])
            out += [(p, False) for p in parts]
        elif s in ("percent", "%"):
            out.append(("%", False))
        elif norm(s) in NUMBERS:
            value = NUMBERS[norm(s)]
            if out and out[-1][1] and 0 < value < 10 and int(out[-1][0]) >= 20 and int(out[-1][0]) % 10 == 0:
                out[-1] = (str(int(out[-1][0]) + value), False)
            else:
                out.append((str(value), True))
        elif norm(s):
            out.append((norm(s), False))
    return out


def spoken(words):
    """[(token, position of its word)] for the whole transcript, with two word numbers joined."""
    out = []
    for k, w in enumerate(words):
        for token, number_word in tokens(w["text"]):
            prev = out[-1] if out else None
            if (prev and prev[2] and token.isdigit() and 0 < int(token) < 10 and prev[0].isdigit()
                    and int(prev[0]) >= 20 and int(prev[0]) % 10 == 0):
                out[-1] = (str(int(prev[0]) + int(token)), prev[1], False, k)
            else:
                out.append((token, k, number_word, k))
    return [(t[0], t[1], t[3]) for t in out]


def runs(said, text):
    """Every place the text was said in order: (first word position, last word position)."""
    want = [t for t, _ in tokens(text)]
    if not want:
        return []
    return [(said[a][1], said[a + len(want) - 1][2]) for a in range(len(said) - len(want) + 1)
            if [t for t, _, _ in said[a:a + len(want)]] == want]


def starts_clause(words, k):
    return k == 0 or bool(re.search(r"[.?!,;:]$", words[k - 1]["text"])) or words[k]["start"] - words[k - 1]["end"] > PAUSE


def ends_sentence(words, k):
    return (k == len(words) - 1 or bool(re.search(r"[.?!][\"')]?$", words[k]["text"]))
            or words[k + 1]["start"] - words[k]["end"] > PAUSE)


def plain(text):
    return text.lower().replace("’", "'").strip(".,;:!?\"'()")


def dropped_not(words, a):
    """The "not" (or other reversing word) said before the word at position a, in the same clause."""
    for k in range(a - 1, max(-1, a - 1 - NEG_REACH), -1):
        if re.search(r"[.?!,;:]$", words[k]["text"]) or words[k + 1]["start"] - words[k]["end"] > PAUSE:
            return None
        if plain(words[k]["text"]) in REVERSERS:
            return plain(words[k]["text"])
    return None


def sentence_words(words, k):
    return next(s for s in plan.sentences(words) if any(w is words[k] for w in s))


def sentence_of(words, k):
    return " ".join(w["text"] for w in sentence_words(words, k))


def check_text(words, key, name, opts):
    """Raise unless every on-screen setting is made of words the user said near word number `key`."""
    at = next(k for k, w in enumerate(words) if w["i"] == key)
    said = spoken(words)
    for slot, value in opts.items():
        kind = catalog.SLOTS[name][slot][2]
        reach = NEAR_LIST if kind in ("items", "number") else NEAR_WORDS
        phrases = value.split("|") if kind in ("items", "number") else [value.replace("|", " ")]
        for phrase in phrases:
            phrase = phrase.split("::")[0]
            said_tokens = [t for t, _ in tokens(phrase)]
            if (any(t in LIST_MARKS for t in said_tokens)
                    and all(t in LIST_MARKS or t.isdigit() for t in said_tokens)):
                raise UserError(f"{name}: \"{phrase}\" is only a list number. Show what the point is, or leave this "
                                "moment out.")
            found = [(a, b) for a, b in runs(said, phrase) if a <= at + reach and b >= at - reach]
            if not found:
                raise UserError(f"{name}: you did not say \"{phrase}\" near that word. On-screen words are words "
                                "you said, in order, and a number must match.")
            if kind == "title":
                if not any(starts_clause(words, a) and ends_sentence(words, b) for a, b in found):
                    raise UserError(f"{name}: \"{phrase}\" leaves out part of your sentence: "
                                    f"\"{sentence_of(words, found[0][0])}\" A title keeps the whole sentence. Pick "
                                    "another effect, or fewer words only if the user types or approves them.")
            elif name in CROSSES:
                if not any(plain(w["text"]) in REJECTS for a, _ in found for w in sentence_words(words, a)):
                    raise UserError(f"{name} crosses its words out, but your sentence does not reject \"{phrase}\", "
                                    "so the screen would say the opposite.")
            elif all(dropped_not(words, a) for a, _ in found):
                raise UserError(f"{name}: \"{phrase}\" drops the \"{dropped_not(words, found[0][0])}\" said "
                                "just before it. Keep it.")


# ---------------------------------------------------------------- the picks
def aim(duration, amount):
    return max(1, int(duration / AMOUNTS[amount] + 0.5))


def parse(spec):
    """"WORD;effect;text;reason[;setting=value]" as a dictionary."""
    parts = [p.strip() for p in str(spec).split(";")]
    if len(parts) < 4 or not parts[0].isdigit():
        raise UserError(f"Write a pick as WORD;effect;text;reason (got: {spec}).")
    word, name, text, reason, extra = int(parts[0]), parts[1], parts[2], parts[3], parts[4:]
    if not reason:
        raise UserError(f"The pick on word {word} needs a one line reason.")
    opts, seconds = ({"text": text} if text else {}), None
    for pair in extra:
        if "=" not in pair:
            raise UserError(f"Write a setting like key=value (got: {pair}).")
        k, v = [x.strip() for x in pair.split("=", 1)]
        if k == "seconds":
            seconds = float(v)
        else:
            opts[k] = v
    return {"word": word, "name": name, "opts": opts, "reason": reason, "seconds": seconds}


def _one(cuts, spec, unsure_ok, picture):
    p = parse(spec)
    words, times = cuts["words"], cuts.get("timing") or {}
    at = next((k for k, w in enumerate(words) if w["i"] == p["word"]), None)
    if at is None:
        raise UserError(f"There is no word number {p['word']} in the finished video.")
    name = catalog.name_of(p["name"])
    if not name:
        raise UserError(f"There is no effect called {p['name']}.")
    if not pickable(name):
        why = (catalog.EFFECTS[name]["blocked"] or
               (f"it copies the {catalog.BRAND[name]} look" if name in catalog.BRAND else
                f"it draws {catalog.DRAWS[name]}"))
        raise UserError(f"{name} is not for \"You choose\": {why}. It is only used when the user asks for it by name.")
    item, _ = plan.make_item(name, p["word"], -timing.LEAD, p["seconds"], p["opts"],
                             picture if catalog.EFFECTS[name]["picture"] else None)
    check_text(words, p["word"], name, item["opts"])
    how = times.get(p["word"], {}).get("how")
    if how not in timing.SURE and p["word"] not in unsure_ok:
        near = [f"{w['i']} \"{w['text']}\"" for w in words[max(0, at - 3):at + 4]
                if times.get(w["i"], {}).get("how") in timing.SURE]
        raise UserError(f"Word {p['word']} \"{words[at]['text']}\" has an unsure time. Pick another key word"
                        + (f", for example: {', '.join(near)}" if near else "")
                        + f". To keep it, add --unsure {p['word']}: it will be shown as unsure.")
    return dict(item, why=p["reason"])


def check_picks(cuts, specs, unsure_ok=(), picture=None, repeat_ok=()):
    """Items ready to save, or UserError listing every problem. cuts carries the measured times."""
    items, problems = [], []
    for spec in specs:
        try:
            items.append(_one(cuts, spec, set(unsure_ok), picture))
        except UserError as e:
            problems.append(str(e))
    used = [i["fx"] for i in items]
    problems += [f"{name} is used {used.count(name)} times. Use the same effect at most twice, unless the user asks "
                 f"for more (then add --repeat-ok {name})." for name in dict.fromkeys(used)
                 if used.count(name) > TWICE and name not in repeat_ok]
    rows, skipped = plan.resolve({"choice": "list", "effects": items}, cuts)
    problems += skipped
    problems += [f"todo at {fmt_t(r['start'])}: every item must be said inside the effect, so each tick lands on its "
                 f"word. This one ends at {fmt_t(r['end'])}. Use only items said before that, up to 4 seconds, or "
                 "another effect." for r in rows if r["fx"] == "todo" and "ticks" not in r["opts"]]
    if problems:
        raise UserError("\n".join(problems) + "\nNothing was saved. Fix these and send all picks again.")
    return items


# ---------------------------------------------------------------- what is printed
def coverage(rows, cuts, wanted):
    """How the picks spread over the video, and the long stretches with nothing."""
    total, words = cuts["final_duration"], cuts["words"]
    third = [sum(k * total / 3 <= r["start"] < (k + 1) * total / 3 for r in rows) for k in range(3)]
    edges = [0.0] + [t for r in rows for t in (r["start"], r["end"])] + [total]
    gaps = [(edges[k], edges[k + 1]) for k in range(0, len(edges), 2)]
    longest = max(gaps, key=lambda g: g[1] - g[0])
    L = [f"Guide {wanted}, picked {len(rows)}. By third of the video: {', '.join(map(str, third))}. "
         f"Longest stretch with no effect: {longest[1] - longest[0]:.0f} s ({fmt_t(longest[0])} to {fmt_t(longest[1])})."]
    for a, b in gaps:
        if b - a > 2 * total / max(1, wanted):
            said = " ".join(w["text"] for w in words if a <= w["start"] < b)
            L.append(f"No effect from {fmt_t(a)} to {fmt_t(b)}: \"{said[:160]}\". Look for a real moment there. "
                     "If there is none, say so. Never add filler.")
    return L


SHOWN = 20                                          # words of "your words" before a sentence is shortened
HOW = {"sound": "sure (sound)", "agree": "sure (two listens)"}


def said_around(words, k):
    """The sentence of the word at position k, shortened around it when it is very long."""
    sent = next(s for s in plan.sentences(words) if any(w is words[k] for w in s))
    at = next(n for n, w in enumerate(sent) if w is words[k])
    a, b = (0, len(sent)) if len(sent) <= SHOWN else (max(0, at - 8), min(len(sent), at + 11))
    return (("... " if a else "") + " ".join(w["text"] for w in sent[a:b]) + (" ..." if b < len(sent) else ""))


def _shown(row):
    return " / ".join(str(v).replace("|", " / ") for k, v in row["opts"].items() if k != "ticks")


def review(rows, cuts):
    """What to look at again before the user sees the plan: repeats, thin reasons and changed meaning."""
    words, L = cuts["words"], []
    used, seen = {}, {}
    for n, r in enumerate(rows, 1):
        used.setdefault(r["fx"], []).append(n)
    for fx, ns in used.items():
        if len(ns) == 2:
            L.append(f"{fx} is used twice: rows {ns[0]} and {ns[1]}. Is there a better match for one of them?")
        elif len(ns) > 2:
            L.append(f"{fx} is used {len(ns)} times: keep that only if the user asked.")
    for n, r in enumerate(rows, 1):
        shown = _shown(r)
        if shown and shown.lower() in seen:
            L.append(f"rows {seen[shown.lower()]} and {n} show the same words.")
        seen.setdefault(shown.lower(), n)
        if len(r["why"].split()) < 4:
            L.append(f"Row {n}: the reason is very short. Say how it helps the viewer.")
        k = next(i for i, w in enumerate(words) if w["i"] == r["key"])
        turned = [plain(w["text"]) for w in sentence_words(words, k) if plain(w["text"]) in REVERSERS]
        if turned and (shown or r["fx"] in CROSSES):
            L.append(f"Row {n}: your sentence says \"{turned[0]}\". Make sure \"{shown}\" does not say the "
                     f"opposite: \"{sentence_of(words, k)}\"")
        if not shown and plain(r["word"]) in LIST_MARKS:
            L.append(f"Row {n} sits on a list number. Keep it only if the point itself needs it.")
    if not L:
        return ["Check before showing: Nothing flagged by the scripts. Still read every row for meaning, repeats "
                "and gaps."]
    return ["Check before showing (improve or drop weak rows, then run pick again):", *L]


def table(rows, cuts):
    def cell(s):
        return str(s).replace("|", " / ")

    L = ["| Row | Time | Your words | Key word | Effect (what you see) | On-screen text | Sound | Reason | Timing |",
         "|---|---|---|---|---|---|---|---|---|"]
    for n, r in enumerate(rows, 1):
        k = next(n for n, w in enumerate(cuts["words"]) if w["i"] == r["key"])
        text = "; ".join(cell(v) for key, v in r["opts"].items() if key != "ticks")
        if r["picture"]:
            text = "your screenshot" + (f", {text}" if text else "")
        seen = f"{r['fx']} ({catalog.INDEX[r['fx']][0]})"
        L.append("| " + " | ".join((str(n), fmt_t(r["start"]), cell(said_around(cuts["words"], k)), cell(r["word"]),
                                    seen, text or "none", cell(sounds.describe(r)), cell(r["why"]) or "none",
                                    HOW.get(r["how"], "unsure"))) + " |")
    return L


def transcript(cuts):
    """The whole transcript of the finished video, for the user."""
    return [f"[{fmt_t(s[0]['start'])}] " + " ".join(w["text"] for w in s) for s in plan.sentences(cuts["words"])]


def brief(cuts, amount, picture=None):
    """Everything Claude reads to pick: the aim, the rules, the numbered words and the index."""
    times = cuts.get("timing") or {}
    total, wanted = cuts["final_duration"], aim(cuts["final_duration"], amount)
    L = ["First read all the words. Work out, from these words only: the main message, the likely audience, the "
         "structure, and the call to action. Never invent facts. Write \"not clear\" when the words do not show it.",
         "Then pick moments that help the viewer understand: the hook, the main benefits or points, proof if it is "
         "given, and the call to action if there is one. A list number on its own is not a moment.",
         "For each moment compare at least two effects below and take the one whose look matches the meaning. No "
         "effect is better than a weak one.",
         f"Guide: up to about {wanted} effects over {total:.0f} s ({amount}: about one every {AMOUNTS[amount]} s). A "
         "guide, never a reason to add filler. The same effect at most twice, unless the user asks. Spread them over "
         "the video. One at a time, 1.5 to 4 s, at least 0.3 s apart.",
         "On-screen text: only words said near the key word, in order. A digit must match the number said. A "
         "title keeps the whole sentence. Never drop a \"not\": the screen must never say the opposite. If a "
         "sentence does not fit, pick another effect.",
         "The effect starts just before the key word. A word marked ~ has an unsure time: pick another.",
         "Your screenshot: " + ("saved, broll-split can be used." if picture else "none, so no broll-split."),
         "", "Words (number:word):"]
    for sent in plan.sentences(cuts["words"]):
        L.append(f"[{fmt_t(sent[0]['start'])}] " + " ".join(
            f"{w['i']}:{w['text']}" + ("" if times.get(w["i"], {}).get("how") in timing.SURE else "~") for w in sent))
    L += ["", "Effects (name | shows | best for | needs | longest text as lines x letters | brand look):"]
    L += [index_line(n) for n in catalog.EFFECTS if pickable(n)]
    L += ["", "By name only (never pick these yourself): "
          + ", ".join(n for n, r in catalog.EFFECTS.items() if not r["blocked"] and not pickable(n)) + ".",
          "", "Then one call: choose_effects.py pick \"WORD;effect;text;reason\" \"...\" (lines or items in text "
          "are separated by |, other settings go after the reason as ;setting=value)."]
    return L
