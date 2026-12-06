"""The effects steps of a render: run the effects on the cut video, and move captions to the seam while
a split screen shows. render.py calls these (the user's sounds are mixed by sounds.py). Stdlib only."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from common import NO_WINDOW, UserError, rel
from effects import brand, catalog

FX = Path(__file__).resolve().parent / "vibha" / "scripts" / "fx.py"

# The split screen slides in and out: captions sit on the seam only while it is mostly open.
SPLIT_IN, SPLIT_OUT, SEAM = 0.15, 0.1, 0.5


def fx_plan(rows, wd):
    """The plan file fx.py reads, made only from the approved effects."""
    out = []
    for r in rows:
        rule = catalog.EFFECTS[r["fx"]]
        d = {"fx": r["fx"], "start": r["start"], "end": r["end"], **r["opts"]}
        for k in rule["blank"]:
            d.setdefault(k, "")
        missing = [k for k in rule["text"] if not d.get(k)]
        if rule["blocked"] or missing:               # never reaches fx.py: it would show sample text
            raise UserError(f"{r['fx']} cannot be rendered without your own text. Choose the effects again.")
        if r["picture"]:
            d["images"] = str((Path(wd) / r["picture"]).parent.resolve())
        if r["fx"] in brand.COLOUR_FX:
            brand.require(wd, rows)                  # the colour the user said keep to for this video
            d["color"] = brand.answer(wd)
        out.append(d)
    return out


def run_effects(base, out, rows, wd, width, log, progress=None):
    """Draw the effects on the cut video. progress(0 to 1) is called as it goes."""
    plan = Path(wd) / "fx_plan.json"
    plan.write_text(json.dumps(fx_plan(rows, wd), indent=1, ensure_ascii=False), encoding="utf-8")
    cmd = [sys.executable, "-B", "-u", "-X", "utf8", str(FX), str(base), str(out), "--plan", str(plan),
           "--width", str(width)]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    with open(log, "a", encoding="utf-8") as lf:
        lf.write("$ " + " ".join(cmd) + "\n")
        lf.flush()
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=lf, text=True, encoding="utf-8", errors="replace",
                             env=env, **NO_WINDOW)
        tracking = True
        for line in p.stdout:
            lf.write(line)
            if line.startswith("Pass 2"):
                tracking = False
                if progress:
                    progress(0.3)
            m = re.match(r"\s*([\d.]+)s / ([\d.]+)s", line)
            if m and progress and not tracking and float(m.group(2)):
                progress(0.3 + 0.7 * float(m.group(1)) / float(m.group(2)))
        code = p.wait()
        lf.write(f"\n[exit code {code}]\n\n")
    if code != 0 or not Path(out).exists():
        raise UserError(f"The effects step failed. Full log: {rel(log)}")


def seams(rows):
    """Times when the captions sit on the seam of a split screen."""
    return [(r["start"] + SPLIT_IN, r["end"] - SPLIT_OUT) for r in rows if r["fx"] == "broll-split"]


def split_events(events, windows):
    """Cut caption events (start, end, text) at the seam windows. Returns (start, end, text, on_seam)."""
    out = []
    for start, end, text in events:
        points = sorted({start, end, *[t for w in windows for t in w if start < t < end]})
        for a, b in zip(points, points[1:]):
            mid = (a + b) / 2
            out.append((a, b, text, any(s <= mid < e for s, e in windows)))
    return out
