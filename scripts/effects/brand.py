"""Your brand colour, for the effects that use it (the-bill and crayon-write).

The colour is the user's own choice, saved by choices.py brand. Nothing here ever picks one. Each
video that uses these effects shows the saved colour on a picture and asks: keep or change. The
answer is saved in work/<clip>/brand.json and is part of the plan's ok. A colour changed later
needs a new answer and a new ok.

Text on the colour is white or black, whichever reads better (at least 4.5 to 1, measured
with the WCAG contrast formula). Stdlib only, except picture() (Pillow, with the effects).
"""
import time
from pathlib import Path

from common import UserError, load_json, load_style, save_json

COLOUR_FX = ("the-bill", "crayon-write")
FILE = "brand.json"
LIGHT, DARK = "#FFFFFF", "#000000"        # mid grey needs pure black to reach 4.5 to 1


# ---------------------------------------------------------------- colours
def rgb(hex_):
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hex_of(rgb_):
    return "#" + "".join(f"{int(v):02X}" for v in rgb_[:3])


def luminance(hex_):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_on(colour):
    """White or near black text, whichever reads better on this colour."""
    return max((LIGHT, DARK), key=lambda t: contrast(t, colour))


outline_for = text_on                  # crayon-write's outline: the same rule


# ---------------------------------------------------------------- the user's answer, per video
def saved():
    return load_style().get("brand_colour")


def uses(rows):
    return [r for r in rows if r["fx"] in COLOUR_FX]


def answer(wd):
    """The colour the user said keep to for this video, when it is still the saved one. Else None."""
    data = load_json(Path(wd) / FILE) or {}
    colour = saved()
    return colour if colour and data.get("colour") == colour else None


def keep(wd):
    colour = saved()
    if not colour:
        raise UserError("There is no brand colour saved yet. Ask the user to type theirs, then "
                        "choose_effects.py colour \"<their colour>\".")
    save_json(Path(wd) / FILE, {"colour": colour, "at": time.strftime("%Y-%m-%d %H:%M")})
    return colour


def require(wd, rows):
    if uses(rows) and answer(wd) is None:
        names = ", ".join(dict.fromkeys(r["fx"] for r in uses(rows)))
        raise UserError(f"Your brand colour for {names} is not confirmed for this video. Show it and ask keep or "
                        "change (choose_effects.py prints the question), then ok the plan.")


def window(wd, rows, clip_name):
    """The question about the colour, for Claude. Empty when nothing needs asking."""
    if not uses(rows) or answer(wd):
        return []
    names = " and ".join(dict.fromkeys(r["fx"] for r in uses(rows)))
    colour = saved()
    L = ["", "One AskUserQuestion window, texts exactly as written (label | description).",
         "The part after -> is never shown."]
    if not colour:
        return L + [f"[Colour] {names} use your brand colour. Which colour? Please type its name or code "
                    "under Other.",
                    "  I will type it | Type the colour under Other -> choose_effects.py colour \"<what they typed>\"",
                    "  Remove these effects | Plan without them -> choose_effects.py remove <their rows>",
                    "Never suggest a colour."]
    pic = picture(wd, rows, colour, clip_name)
    return L + [f"Picture (read it, show it): {pic}" if pic else "No picture: effects are not set up here.",
                f"[Colour] Your brand colour is {colour}. It is used on {names} in this video. Keep it or change it?",
                f"  Keep | Use {colour} for this video -> choose_effects.py colour keep",
                "  Change | Type the new colour under Other -> choose_effects.py colour \"<what they typed>\""]


def picture(wd, rows, colour, clip_name):
    """A picture of these effects with this colour and the plan's own words, on a light and on a dark
    background (not on the user's video). None when the effects are not set up."""
    try:
        import importlib.util
        from effects import stage
        spec = importlib.util.spec_from_file_location("ayo_fx", stage.FX)
        fx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fx)
    except Exception:
        return None
    from common import OUTPUT
    out = OUTPUT / "preview" / f"{clip_name}-brand-colour.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    sample(fx, [(r["fx"], r["opts"].get("text", "")) for r in uses(rows)], rgb(colour), out)
    return out


def sample(fx, items, colour_rgb, out, width=540):
    """Draw each (effect, text) with this colour on a light and a dark panel, side by side."""
    from PIL import Image
    panels = []
    for name, text in items:
        if name == "the-bill":
            im, _ = fx.bill_image(text.split("|"), width * 2, colour_rgb)
        else:
            im, _ = fx.crayon_text(text, width * 2, colour_rgb)
        im = im.resize((max(1, im.width // 2), max(1, im.height // 2)))
        for bg in ((236, 236, 232), (28, 28, 30)):
            p = Image.new("RGB", (width, im.height + 60), bg)
            p.paste(im, ((width - im.width) // 2, 30), im)
            panels.append(p)
    rows = [panels[k:k + 2] for k in range(0, len(panels), 2)]
    h = sum(max(p.height for p in r) for r in rows)
    sheet = Image.new("RGB", (width * 2 + 12, h + 12 * len(rows)), (255, 255, 255))
    y = 0
    for r in rows:
        for k, p in enumerate(r):
            sheet.paste(p, (k * (width + 12), y))
        y += max(p.height for p in r) + 12
    sheet.save(out, quality=88)
    return out
