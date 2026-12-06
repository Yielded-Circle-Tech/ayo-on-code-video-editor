"""What each effect needs, so no sample text can ever reach a user's video.

Stdlib only. The names are Vibha's 51 effects (scripts/effects/vibha). For each one:
  text    option names the user (or the approved words) must fill. Missing: the effect is skipped.
  extra   other words the user may give.
  blank   sent as empty when not given, because fx.py would show sample words otherwise.
  picture "needed": only with a picture from the user.
  blocked why it cannot be used.
Button words that are part of an effect's own look (Follow, Post, Reply, Comments) stay.
"""

# Offered by the editor. Keep in step with shortlist.md.
SHORTLIST = ("headline-box", "backdrop-word", "lean-in", "todo", "spotlight", "broll-split")


def fx(*text, extra=(), blank=(), picture=None, blocked=None, seconds=2.5):
    return {"text": text, "extra": extra, "blank": blank, "picture": picture, "blocked": blocked, "seconds": seconds}


OWN_SAMPLE = "it always draws sample text that is built into it"

EFFECTS = {
    "noise": fx(), "lineup": fx("text"), "locked-on": fx("text"), "orbit": fx(), "lean-in": fx(seconds=1.6),
    "backdrop-word": fx("text", seconds=2.0), "spotlight": fx(extra=("text",)), "the-bill": fx("text"),
    "moody": fx(), "swipe": fx(), "todo": fx("text", extra=("title",), seconds=3.5), "tap": fx(),
    "pause-point": fx("text"), "uninstall": fx("text"), "shortcut-rain": fx("text"),
    "reel-frame": fx("text", blocked="it always shows made-up like and comment counts"),
    "reject-stamp": fx("text"), "countdown-flip": fx(), "rabbit-hole": fx(), "cover-star": fx("text", "issue", "lines"),
    "scribble": fx("text"), "red-collage": fx("text", "lines", "tag"), "split-headline": fx("text", "hl", "pill"),
    "pastel-word": fx("text", "name", "handle", "role"), "check-pills": fx("text", "handle", "board"),
    "headline-box": fx("text", seconds=3.0), "profile-wall": fx("count", "label", "name", "sub"),
    "tier-list": fx("title", "item", "others"), "broll-split": fx(extra=("text",), picture="needed", seconds=3.5),
    "phone-fan": fx(blocked="its phone screens came out black in testing"), "dot-reveal": fx(),
    "headline-wall": fx(blocked="it always shows another account's name"), "checklist": fx("title", "text"),
    "glass-widgets": fx(blocked=OWN_SAMPLE), "timeline": fx("text", "sub", "tc"),
    "comment-box": fx("text", "handle", "reply", extra=("chip",), blank=("chip",), seconds=3.5),
    "liquid-glass-graph": fx("text", "to", extra=("from",)), "carousel-spin": fx(),
    "match-cut": fx(blocked=OWN_SAMPLE), "apple-toggles": fx("text"), "led-sign": fx("text"), "slow-push": fx(),
    "over-the-shoulder-zoom": fx("text", "to", seconds=3.5), "messages": fx("text", extra=("title",), seconds=3.5),
    "place-in-grid": fx("views"), "tape-label": fx("text"), "select-resize": fx("text"), "wave-trim": fx(),
    "huge-strike": fx("text"), "crayon-write": fx("text"), "fan-build": fx(),
}

# What may be typed into each text setting of each effect: (most lines or items, most letters in each,
# kind). Kinds: "title" keeps a whole sentence, "words" is a short phrase, "items" is a list, "number" is
# a figure. The lengths are our judgement from the effects' code, not tested on video.
def _slots(**kw):
    return kw


def W(most, letters):
    return (most, letters, "words")


def L(most, letters):
    return (most, letters, "items")


def N(most, letters):
    return (most, letters, "number")


def T(most, letters):
    return (most, letters, "title")


SLOTS = {
    "lineup": _slots(text=L(7, 14)), "locked-on": _slots(text=W(1, 18)), "backdrop-word": _slots(text=W(1, 14)),
    "spotlight": _slots(text=W(1, 14)), "the-bill": _slots(text=L(6, 20)),
    "todo": _slots(text=L(4, 28), title=W(1, 20)), "pause-point": _slots(text=W(1, 14)),
    "uninstall": _slots(text=W(1, 22)), "shortcut-rain": _slots(text=L(10, 8)),
    "reject-stamp": _slots(text=W(1, 14)),
    "cover-star": _slots(text=W(1, 8), issue=W(1, 30), lines=L(4, 16)), "scribble": _slots(text=W(1, 10)),
    "red-collage": _slots(text=W(1, 8), lines=L(3, 14), tag=W(1, 24)),
    "split-headline": _slots(text=T(3, 14), hl=W(1, 14), pill=W(1, 18)),
    "pastel-word": _slots(text=W(1, 10), name=W(1, 16), handle=W(1, 24), role=W(1, 14)),
    "check-pills": _slots(text=L(6, 12), handle=W(1, 20), board=W(1, 24)),
    "headline-box": _slots(text=T(2, 24)),
    "profile-wall": _slots(count=N(1, 9), label=W(1, 12), name=W(1, 20), sub=W(1, 20)),
    "tier-list": _slots(title=W(1, 30), item=W(1, 10), others=L(4, 18)), "broll-split": _slots(text=W(1, 18)),
    "checklist": _slots(title=W(1, 30), text=L(5, 28)),
    "timeline": _slots(text=W(1, 12), sub=W(1, 28), tc=W(1, 8)),
    "comment-box": _slots(text=W(1, 20), handle=W(1, 20), reply=W(1, 40), chip=W(1, 20)),
    "liquid-glass-graph": {"text": W(1, 16), "to": N(1, 8), "from": N(1, 8)},
    "apple-toggles": _slots(text=L(4, 22)), "led-sign": _slots(text=W(2, 10)),
    "over-the-shoulder-zoom": _slots(text=L(2, 18), to=N(2, 8)),
    "messages": _slots(text=L(4, 34), title=W(1, 14)), "place-in-grid": _slots(views=N(9, 6)),
    "tape-label": _slots(text=T(1, 24)), "select-resize": _slots(text=N(1, 6)),
    "huge-strike": _slots(text=W(1, 10)), "crayon-write": _slots(text=W(1, 12)),
}
LIMITS = {name: slots["text"][:2] for name, slots in SLOTS.items() if "text" in slots}

# Looks copied from a real product. Used only when the user asks for one by name.
BRAND = {
    "comment-box": "Instagram", "tap": "Instagram button",
    "profile-wall": "Instagram", "place-in-grid": "Instagram", "messages": "iMessage",
    "apple-toggles": "iPhone settings", "checklist": "Claude", "tier-list": "TierMaker and Claude colours",
    "liquid-glass-graph": "Apple glass", "over-the-shoulder-zoom": "Apple glass",
}
# Effects that draw words or numbers nobody said. Also only by name.
DRAWS = {
    "swipe": "the words before and after",
    "uninstall": "a made-up percent counter", "countdown-flip": "a 3, 2, 1 count you may not have said",
    "timeline": "a made-up time code", "liquid-glass-graph": "a rising graph you may not have said",
    "over-the-shoulder-zoom": "rising graphs you may not have said",
}

# For the index: what each effect shows, and what it is good for (our judgement, untested).
INDEX = {
    "noise": ("frames from your video pile up behind your head", "too much content or noise"),
    "lineup": ("numbered tiles fan out above your head", "naming several things"),
    "locked-on": ("corner marks snap onto your face, camera follows", "this is the point"),
    "orbit": ("frames from your video circle your head", "talking about your videos"),
    "lean-in": ("a fast zoom in", "one strong word"),
    "backdrop-word": ("one big word drops in behind you", "a number, result or key word"),
    "spotlight": ("the room goes dark, you stay lit", "a call to action or key line"),
    "the-bill": ("a large receipt in your brand colour prints lines above your head", "costs or a list of steps"),
    "moody": ("a darker colour grade", "a problem or hard truth"),
    "swipe": ("a before and after slider, colour only", "a change"),
    "todo": ("a checklist card that ticks as you say each item", "steps or a list"),
    "tap": ("a Follow button pops up and flips", "asking for a follow"),
    "pause-point": ("the frame freezes, a drawn arrow points", "look at this"),
    "uninstall": ("a glitch with an uninstall bar", "removing or quitting something"),
    "shortcut-rain": ("keyboard keys rain behind you", "tools or typing"),
    "reject-stamp": ("a big red stamp slams down", "a no, a myth or a mistake"),
    "countdown-flip": ("a flip clock counts down above your head", "just before a reveal"),
    "rabbit-hole": ("the frame tunnels into itself", "going deep or losing time"),
    "cover-star": ("you become a magazine cover", "an introduction or announcement"),
    "scribble": ("marker doodles draw around you with a label", "a playful aside"),
    "red-collage": ("black and white you, a giant red word, stacked lines", "a bold statement"),
    "split-headline": ("a headline card slides down and pushes you lower", "the main claim"),
    "pastel-word": ("a soft backdrop, giant word and profile card", "introducing yourself"),
    "check-pills": ("blue pills get clicked on a grid backdrop", "ticking off features"),
    "headline-box": ("a zoom with a two line headline", "the hook or main claim"),
    "profile-wall": ("a profile grid with a counter", "views or followers"),
    "tier-list": ("a tier list drops in, one item flies to the top", "ranking things"),
    "broll-split": ("your screenshot on top, you below", "showing the thing you name"),
    "dot-reveal": ("the picture builds from glowing dots", "an opening or reveal"),
    "checklist": ("a task list that ticks green", "steps being done"),
    "timeline": ("a red grade with an editing timeline", "talking about editing"),
    "comment-box": ("a comment sheet types, posts and replies", "asking for a comment"),
    "liquid-glass-graph": ("a glass card with a rising graph and number", "a growth number"),
    "carousel-spin": ("frames from your video spin around you", "many videos or items"),
    "apple-toggles": ("a settings card flips switches on", "turning things on"),
    "led-sign": ("the lights drop, an LED sign types behind you", "one short loud word"),
    "slow-push": ("a slow zoom to your face, the room blurs", "a serious or personal line"),
    "over-the-shoulder-zoom": ("the camera pushes into two corners with graphs", "two numbers"),
    "messages": ("message notifications stack up", "what people ask you"),
    "place-in-grid": ("you shrink into a profile grid", "your content"),
    "tape-label": ("a strip of tape with your line on your chest", "a short whole sentence"),
    "select-resize": ("a selection box drags your number bigger", "a number"),
    "wave-trim": ("silent parts are trimmed from a waveform", "talking about cuts"),
    "huge-strike": ("a huge word, then crossed out", "something wrong or over"),
    "crayon-write": ("a crayon writes your word in your brand colour", "a word to remember"),
    "fan-build": ("frames from your video deal into a fan", "a set of videos"),
}


# With no sound files yet: what the user can search for on Pixabay for each effect, then another try.
# Only search words: never a file, a link or a download. Our judgement, untested.
SOUND_SEARCH = {
    "noise": ("glitch", "static noise"), "lineup": ("pop", "ui pop"), "locked-on": ("target lock", "beep"),
    "orbit": ("whoosh", "swoosh"), "lean-in": ("whoosh", "zoom in"), "backdrop-word": ("impact boom", "low boom"),
    "spotlight": ("light switch", "spotlight"), "the-bill": ("receipt printer", "cash register"),
    "moody": ("dark hit", "low drone"), "swipe": ("swipe", "swoosh"), "todo": ("tick", "check mark"),
    "tap": ("button click", "pop"), "pause-point": ("record scratch", "freeze"), "uninstall": ("glitch", "error"),
    "shortcut-rain": ("keyboard typing", "keyboard click"), "reel-frame": ("pop", "ui pop"),
    "reject-stamp": ("stamp", "rubber stamp"), "countdown-flip": ("clock ticking", "flip clock"),
    "rabbit-hole": ("tunnel whoosh", "deep whoosh"), "cover-star": ("camera shutter", "photo flash"),
    "scribble": ("marker writing", "pen scribble"), "red-collage": ("impact hit", "boom"),
    "split-headline": ("slide whoosh", "swoosh"), "pastel-word": ("soft pop", "chime"),
    "check-pills": ("click", "ui click"), "headline-box": ("whoosh", "impact hit"),
    "profile-wall": ("counter", "pop"), "tier-list": ("swoosh", "pop"), "broll-split": ("swoosh", "slide"),
    "phone-fan": ("swoosh", "card slide"), "dot-reveal": ("sparkle", "shimmer"),
    "headline-wall": ("whoosh", "pop"), "checklist": ("tick", "check mark"), "glass-widgets": ("ui pop", "glass"),
    "timeline": ("rewind", "click"), "comment-box": ("typing", "notification"),
    "liquid-glass-graph": ("riser", "rising whoosh"), "carousel-spin": ("spin whoosh", "whoosh"),
    "match-cut": ("whoosh", "transition"), "apple-toggles": ("toggle switch", "switch click"),
    "led-sign": ("electric buzz", "neon"), "slow-push": ("soft riser", "swell"),
    "over-the-shoulder-zoom": ("zoom whoosh", "riser"), "messages": ("message notification", "ding"),
    "place-in-grid": ("pop", "shrink whoosh"), "tape-label": ("tape rip", "duct tape"),
    "select-resize": ("mouse click", "drag"), "wave-trim": ("scissors cut", "snip"),
    "huge-strike": ("marker swipe", "slash"), "crayon-write": ("crayon writing", "pencil writing"),
    "fan-build": ("card deal", "cards shuffle"),
    None: ("swoosh", "pop"),
}


def search_words(name):
    """The two Pixabay search words for an effect (a fallback pair for a name not in the table)."""
    return SOUND_SEARCH.get(name, SOUND_SEARCH[None])


def name_of(text):
    """"Lean in", "/lean-in" and "lean_in" all mean lean-in. None when there is no such effect."""
    name = "-".join((text or "").strip().lstrip("/").lower().replace("_", " ").replace("-", " ").split())
    return name if name in EFFECTS else None
