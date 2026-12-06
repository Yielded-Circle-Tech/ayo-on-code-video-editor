"""Measure caption text width from the font file itself (stdlib only), so captions always fit on ONE line.

width_px(text, ass_size) returns the width libass draws for that text at that ASS font size.
EM_PER_SIZE was calibrated against real libass output (see tests/test_textfit.py).
"""
import struct
from functools import lru_cache
from pathlib import Path

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Poppins-Bold.ttf"
EM_PER_SIZE = None     # set below from the font: libass scales the font so that one "size" = this many em


@lru_cache(maxsize=4)
def _font(path=str(FONT)):
    d = Path(path).read_bytes()
    tables = {}
    for i in range(struct.unpack(">H", d[4:6])[0]):
        tag, _, off, ln = struct.unpack(">4sIII", d[12 + 16 * i:28 + 16 * i])
        tables[tag.decode("latin-1")] = (off, ln)
    upem = struct.unpack(">H", d[tables["head"][0] + 18:tables["head"][0] + 20])[0]
    o = tables["OS/2"][0]
    win_asc, win_desc = struct.unpack(">HH", d[o + 74:o + 78])
    o = tables["hhea"][0]
    n_hm = struct.unpack(">H", d[o + 34:o + 36])[0]
    o = tables["hmtx"][0]
    adv = [struct.unpack(">H", d[o + 4 * i:o + 4 * i + 2])[0] for i in range(n_hm)]
    cmap = {}
    o = tables["cmap"][0]
    subs = [struct.unpack(">HHI", d[o + 4 + 8 * i:o + 12 + 8 * i]) for i in range(struct.unpack(">H", d[o + 2:o + 4])[0])]
    for plat, enc, off in sorted(subs, key=lambda s: (s[0] != 3, s[1] != 10)):
        so = o + off
        fmt = struct.unpack(">H", d[so:so + 2])[0]
        if fmt == 12:
            n = struct.unpack(">I", d[so + 12:so + 16])[0]
            for k in range(n):
                a, b, g = struct.unpack(">III", d[so + 16 + 12 * k:so + 28 + 12 * k])
                for c in range(a, b + 1):
                    cmap.setdefault(c, g + c - a)
        elif fmt == 4:
            segx2 = struct.unpack(">H", d[so + 6:so + 8])[0]
            ends = so + 14
            starts = ends + segx2 + 2
            deltas = starts + segx2
            ranges = deltas + segx2
            for k in range(segx2 // 2):
                end, start = struct.unpack(">H", d[ends + 2 * k:ends + 2 * k + 2])[0], struct.unpack(">H", d[starts + 2 * k:starts + 2 * k + 2])[0]
                delta = struct.unpack(">h", d[deltas + 2 * k:deltas + 2 * k + 2])[0]
                ro = struct.unpack(">H", d[ranges + 2 * k:ranges + 2 * k + 2])[0]
                for c in range(start, end + 1):
                    if c == 0xFFFF:
                        continue
                    if ro == 0:
                        g = (c + delta) & 0xFFFF
                    else:
                        gi = ranges + 2 * k + ro + 2 * (c - start)
                        g = struct.unpack(">H", d[gi:gi + 2])[0]
                        g = (g + delta) & 0xFFFF if g else 0
                    cmap.setdefault(c, g)
    return {"upem": upem, "win": win_asc + win_desc, "adv": adv, "cmap": cmap}


def em_per_size():
    f = _font()
    return EM_PER_SIZE if EM_PER_SIZE else f["upem"] / f["win"]


def width_px(text, size):
    """Width in pixels (on the 1080 px wide canvas) of text in the caption font at ASS font size `size`."""
    f = _font()
    adv = f["adv"]
    units = 0
    for ch in text:
        g = f["cmap"].get(ord(ch), 0)
        units += adv[min(g, len(adv) - 1)]
    return units / f["upem"] * size * em_per_size()
