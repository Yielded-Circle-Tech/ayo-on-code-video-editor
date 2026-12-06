"""Cut, speed up, caption and render the finished 1080x1920 video, then check it.

A clean edit is rendered in one pass. With effects the order is: cut without captions, effects on
the whole video, your sounds and captions.

Usage:
  python scripts/render.py [clip]           start the render (runs on its own, keeps the computer
                                            awake) and wait for it, up to about 9 minutes
  python scripts/render.py --draft          quick small preview (540x960) instead
  python scripts/render.py --wait           keep waiting for a render that is still running
  python scripts/render.py --status         one line: how far it is

Reads work/<clip>/cuts.json and config/style.json. Writes output/<name>-edited.mp4,
output/<name>-edit-notes.md and work/<clip>/checks.json.
"""
import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from common import (NO_WINDOW, FPS, H, OUTPUT, ROOT, SR, UserError, W, audio_key, db_profile, entry, extract_wav,
                    filter_script_args, find_clip, fmt_t, has_filter, keep_awake, load_json, load_style, output_video,
                    load_words, need, norm, pause_rule, plain_reason, probe, read_wav, rel, run, save_json,
                    say, finished_levels, tool, work_dir, guard_clip, filter_path)
import broll
import modes
import sounds
import textfit
import sync_check
from effects import plan as effects_plan, stage as effects_stage
from review import require_approved, require_plan_ok

WAIT_LIMIT = 540


# ---------------------------------------------------------------- small helpers
def ass_colour(hex_rgb, alpha=0):
    h = hex_rgb.lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def balanced_sum(terms):
    """a+b+c... as a balanced tree. FFmpeg's parser fails on a flat sum of about 100 terms."""
    if len(terms) == 1:
        return terms[0]
    m = len(terms) // 2
    return f"({balanced_sum(terms[:m])}+{balanced_sum(terms[m:])})"


def pid_alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- filter graphs
def audio_graph(cuts, style, rubberband):
    segs, speed = cuts["segments"], float(cuts["speed"])
    n = len(segs)
    g = [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit={n}" + "".join(f"[s{k}]" for k in range(n))]
    for k, (a, b) in enumerate(segs):
        d = b - a
        g.append(f"[s{k}]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS,"
                 f"afade=t=in:d=0.008,afade=t=out:st={max(0.0, d - 0.008):.4f}:d=0.008[c{k}]")
    chain = "".join(f"[c{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1"
    if abs(speed - 1) > 1e-3:
        if rubberband:
            chain += f",rubberband=tempo={speed:.4f}:pitchq=quality:formant=preserved:channels=together"
        else:
            chain += f",atempo={speed:.4f}"
    if style.get("loudness") == "even":
        chain += ",loudnorm=I=-16:TP=-1.5:LRA=11"
    g.append(chain + "[out]")
    return ";\n".join(g)


def video_graph(cuts, style, info, ass_rel, draft, can_tonemap, base=False, out="v"):
    """base: the cut video the effects are drawn on, in BT.709 colours. out: the label of the result
    (B-ROLL (new): "cut" when the clips and captions are added after it)."""
    segs, speed = cuts["segments"], float(cuts["speed"])
    sel = balanced_sum([f"between(t,{a - 0.001:.4f},{b - 0.001:.4f})" for a, b in segs])
    w, h = (540, 960) if draft else (W, H)
    steps = [f"fps={FPS}", f"select='{sel}'", f"setpts=N/({FPS}*TB)"]
    if abs(speed - 1) > 1e-3:
        steps += [f"setpts=PTS/{speed:.4f}", f"fps={FPS}"]
    if info["hdr"] and can_tonemap:
        steps += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                  "tonemap=tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv", "format=yuv420p"]
    if style.get("fit") == "pad":
        steps += [f"scale={w}:{h}:force_original_aspect_ratio=decrease", f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"]
    else:
        steps += [f"scale={w}:{h}:force_original_aspect_ratio=increase", f"crop={w}:{h}"]
    steps += ["setsar=1"]
    if base:
        steps += ["scale=out_color_matrix=bt709:out_range=tv"]
    if ass_rel:
        steps += [f"subtitles=filename={ass_rel}:fontsdir=assets/fonts"]
    steps += ["format=yuv420p", "tpad=stop_mode=clone:stop_duration=0.2"]
    return "[0:v]" + ",\n".join(steps) + f"[{out}]"


# ---------------------------------------------------------------- caption timing on the FINAL audio
def onsets(db, th, quiet):
    return [i / 100 for i in range(quiet, len(db)) if db[i] > th and db[i - 1] <= th and (db[i - quiet:i] <= th).all()]


def align(script, heard):
    """Give each corrected caption word a time from what Whisper heard in the final audio."""
    ref = [norm(w["text"]) for w in script]
    hyp = [w for w in heard if norm(w["text"])]
    sm = difflib.SequenceMatcher(None, ref, [norm(w["text"]) for w in hyp], autojunk=False)
    T = [None] * len(ref)
    for op, a, b, c, d in sm.get_opcodes():
        if op == "equal" or (op == "replace" and b - a == d - c):
            for k in range(b - a):
                T[a + k] = (hyp[c + k]["start"], hyp[c + k]["end"])
    heard_at = {k for k, t in enumerate(T) if t is not None}
    # words Whisper did not hear (particles, names): place them between their neighbours,
    # or fall back to the time mapped from the raw clip
    i = 0
    while i < len(T):
        if T[i] is None:
            j = i
            while j < len(T) and T[j] is None:
                j += 1
            lo = T[i - 1][1] if i else script[i]["start"]
            hi = T[j][0] if j < len(T) else max(lo + 0.3 * (j - i), script[j - 1]["end"])
            if hi <= lo:
                hi = lo + 0.25 * (j - i)
            for m in range(i, j):
                f0, f1 = (m - i) / (j - i), (m - i + 1) / (j - i)
                T[m] = (lo + (hi - lo) * f0, lo + (hi - lo) * f1)
            i = j
        i += 1
    return [dict(w, start=round(t[0], 3), end=round(t[1], 3), heard=k in heard_at)
            for k, (w, t) in enumerate(zip(script, T))]


def snap(words, db, th):
    """Move word starts onto the real sound onsets nearby (Whisper starts are often early)."""
    for w in words:
        w["anchor"] = False
    for quiet, win in ((8, 0.30), (5, 0.15)):
        on = onsets(db, th, quiet)
        used = set()
        prev = -1.0
        for k, w in enumerate(words):
            if w["anchor"]:
                prev = w["start"]
                continue
            nxt = next((x["start"] for x in words[k + 1:] if x["anchor"]), 1e9)
            near = [o for o in on if abs(o - w["start"]) <= win and prev + 0.08 < o < nxt - 0.08 and o not in used]
            if near:
                o = min(near, key=lambda x: abs(x - w["start"]))
                used.add(o)
                w["start"], w["anchor"] = round(o, 3), True
                w["end"] = max(w["end"], w["start"] + 0.08)
            prev = w["start"]
    prev = -1.0
    for w in words:
        if w["start"] < prev + 0.05:
            w["start"] = round(prev + 0.05, 3)
        w["end"] = max(w["end"], w["start"] + 0.05)
        prev = w["start"]
    return words


def final_sound(clip, wd, cuts, style, rubber, log):
    """The finished voice track (cuts, speed, loudness) and its small copy for listening."""
    (wd / "audio_graph.txt").write_text(audio_graph(cuts, style, rubber), encoding="utf-8")
    fa = wd / "final_audio.wav"
    run([tool("ffmpeg"), "-v", "error", "-y", "-i", str(clip), *filter_script_args(wd / "audio_graph.txt"),
         "-map", "[out]", "-c:a", "pcm_s16le", str(fa)], log=log, what="Making the sound")
    f16 = wd / "final16k.wav"
    if f16.exists():
        f16.unlink()
    extract_wav(fa, f16, log=log)
    return fa, f16


def final_timing(wd, cuts, style, final16k, log):
    need("numpy", "faster_whisper")
    from common import choose_model, load_model, model_status, transcribe_samples, whisper_hint
    samples, _ = read_wav(final16k)
    db = db_profile(samples)
    words_cfg = load_words()
    prompt, hot = whisper_hint(words_cfg)
    # Timing only (the caption words come from the checked transcript), so the lighter model with
    # greedy decoding is used when it is downloaded: about 3 times faster on a laptop.
    model_name = "base" if model_status("base") else choose_model(style)
    key = audio_key(samples, prompt, hot, 2)
    cache = load_json(wd / "final_heard.json")
    if cache and cache.get("key") == key:
        heard = cache["words"]
    else:
        heard = transcribe_samples(load_model(model_name), samples, db, prompt, hot, cuts["threshold"], log, beam=1)
        save_json(wd / "final_heard.json", {"key": key, "words": heard})
    timed = snap(align(cuts["words"], heard), db, finished_levels(cuts, db)["threshold"])
    save_json(wd / "final_words.json", timed)
    return timed, heard, db


# ---------------------------------------------------------------- captions (ASS subtitles)
def show_text(t, upper):
    t = re.sub("^[-\u2013\u2014]+", "", t)   # Whisper sometimes writes a particle as "-o"
    t = re.sub(r"[.,;:]+$", "", t)
    t = t.replace("{", "(").replace("}", ")").replace("\\", "/")
    return t.upper() if upper else t


def make_cards(words, per_card, protect):
    phrases, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        n = words[k + 1] if k + 1 < len(words) else None
        if n is None or re.search(r"[.,?!;:]$", w["text"]) or n["start"] - w["end"] > 0.35:
            phrases.append(cur)
            cur = []
    merged = []
    for ph in phrases:   # a lone word joins its neighbour
        if merged and (len(merged[-1]) == 1 and not re.search(r"[.?!]$", merged[-1][-1]["text"])):
            merged[-1] = merged[-1] + ph
        elif merged and len(ph) == 1 and ph[0]["start"] - merged[-1][-1]["end"] < 0.6 and len(merged[-1]) < per_card:
            merged[-1] = merged[-1] + ph
        else:
            merged.append(ph)
    cards = []
    for ph in merged:
        k = max(1, math.ceil(len(ph) / per_card))
        size = len(ph) / k
        cut_at = [round(size * i) for i in range(1, k)]
        parts, last = [], 0
        for c in cut_at + [len(ph)]:
            parts.append(ph[last:c])
            last = c
        # never start a card on a protected word: it stays with the word before it
        for i in range(1, len(parts)):
            while parts[i] and norm(parts[i][0]["text"]) in protect:
                parts[i - 1].append(parts[i].pop(0))
        cards += [p for p in parts if p]
    return cards


def ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_head(style):
    """Header and caption style. Plain white text with a dark outline unless the user chose otherwise."""
    cap = style["captions"]
    size = int(cap["sizes"].get(cap["size"], 118))
    box = cap["mode"] == "box"
    text_c = ass_colour(cap["text_colour"])
    outline_c = ass_colour(cap["box_colour"] if box else cap["outline_colour"])
    border, outline, shadow = (3, 14, 0) if box else (1, max(3, size // 14), 2)
    return [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Cap,{cap['font']},{size},{text_c},{text_c},{outline_c},&H80000000,-1,0,0,0,100,100,0,0,"
        f"{border},{outline},{shadow},2,60,60,0,1", "",
        "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


def caption_y(style, position=None):
    cap = style["captions"]
    size = int(cap["sizes"].get(cap["size"], 118))
    pos = float(cap["positions"].get(position or cap["position"], 0.66))
    return min(int(pos * H + size * 0.45), 1480)


MAX_LINE_W = 940       # px on the 1080 wide canvas, outline or box included: a 70 px margin each side
MIN_SCALE = 0.85       # shrink a too-wide card at most this much; below that, split it into shorter cards


def line_width(texts, size, box=False):
    pad = 28 if box else 2 * max(3, size // 14)
    return textfit.width_px(" ".join(texts), size) + pad


def fit_card(card, texts, size, box, protect):
    """Captions are ONE line, always. Returns [(words, texts, font size)]: the card as it is, slightly
    smaller, or split into shorter cards (never starting a card on a protected word)."""
    w = line_width(texts, size, box)
    if w <= MAX_LINE_W:
        return [(card, texts, size)]
    scale = MAX_LINE_W / w
    if scale >= MIN_SCALE or len(texts) == 1:
        return [(card, texts, max(20, int(size * scale)))]
    k = (len(texts) + 1) // 2
    while k < len(texts) and norm(card[k]["text"]) in protect:
        k += 1
    if k >= len(texts):
        return [(card, texts, max(20, int(size * scale)))]
    return fit_card(card[:k], texts[:k], size, box, protect) + fit_card(card[k:], texts[k:], size, box, protect)


def card_text(texts, size=None, active=None, text_c=None, hi_c=None):
    """One card's text on ONE line, with the active word in the highlight colour."""
    parts = []
    for j, t in enumerate(texts):
        if j:
            parts.append(" ")
        parts.append(f"{{\\c{hi_c}}}{t}{{\\c{text_c}}}" if (hi_c and j == active) else t)
    return "".join(parts)


def write_ass(path, words, style, total, seams=()):
    """Returns (number of caption cards, stats: shrunk, split, two_line, too_wide).
    seams: times when a split screen shows, so captions sit on its seam."""
    cap = style["captions"]
    size = int(cap["sizes"].get(cap["size"], 118))
    y = caption_y(style)
    protect = set(load_words()["protect"])
    box = cap["mode"] == "box"
    text_c = ass_colour(cap["text_colour"])
    hi_c = ass_colour(cap["highlight_colour"]) if cap.get("highlight_colour") else None
    up = bool(cap.get("uppercase"))
    stats = {"shrunk": 0, "split": 0, "two_line": 0, "too_wide": 0}
    cards = []
    for card in make_cards(words, int(cap["words_per_card"]), protect):
        fitted = fit_card(card, [show_text(w["text"], up) for w in card], size, box, protect)
        stats["split"] += len(fitted) > 1
        stats["shrunk"] += any(fs < size for _, _, fs in fitted)
        cards += fitted
    ev = []
    for ci, (card, texts, fs) in enumerate(cards):
        start = card[0]["start"]
        nxt = cards[ci + 1][0][0]["start"] if ci + 1 < len(cards) else total
        end = min(nxt, card[-1]["end"] + 0.4, total)
        end = max(end, min(start + 0.3, nxt, total))
        tag = f"{{\\pos({W // 2},{y})" + (f"\\fs{fs}" if fs != size else "") + "}"
        if line_width(texts, fs, box) > 1000:
            stats["too_wide"] += 1
        if not hi_c:                       # no highlight colour: one event per card
            ev.append((start, end, tag + card_text(texts)))
            continue
        for k, w in enumerate(card):
            ws = w["start"] if k else start
            we = card[k + 1]["start"] if k + 1 < len(card) else end
            if we > ws:
                ev.append((ws, we, tag + card_text(texts, fs, k, text_c, hi_c)))
    stats["two_line"] = sum(1 for _, _, t in ev if r"\N" in t or "\n" in t)
    if seams:
        normal = f"{{\\pos({W // 2},{y})"
        on_seam = f"{{\\pos({W // 2},{int(effects_stage.SEAM * H + size * 0.45)})"
        ev = [(a, b, t.replace(normal, on_seam, 1) if split else t)
              for a, b, t, split in effects_stage.split_events(ev, seams)]
    lines = ass_head(style) + [f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Cap,,0,0,0,,{t}" for a, b, t in ev]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(cards), stats


# ---------------------------------------------------------------- checks
def moov_first(path):
    with open(path, "rb") as f:
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                return False
            size, kind = int.from_bytes(hdr[:4], "big"), hdr[4:8]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = int.from_bytes(f.read(8), "big")
                f.seek(size - 16, 1)
            elif size < 8:
                return False
            else:
                f.seek(size - 8, 1)


def pauses(db, lv):
    """The pauses between sounds (start, end in 10 ms steps), measured the way the cut plan measures
    them: a blip of noise (up to 30 ms) does not end a pause, and a word's soft start and fading end
    (over the "tail" level, up to 0.25 s) are part of the word."""
    import numpy as np
    th, tail = lv["threshold"], lv.get("tail", lv["threshold"])
    quiet = db <= th
    i, n = 0, len(db)
    while i < n:                                     # tiny blips are quiet
        if not quiet[i]:
            j = i
            while j < n and not quiet[j]:
                j += 1
            if j - i <= 3 and db[i:j].max() < th + 20:
                quiet[i:j] = True
            i = j
        else:
            i += 1
    talk = np.where(~quiet)[0]
    if not len(talk):
        return []
    out, i = [], int(talk[0])
    while i <= talk[-1]:
        if quiet[i]:
            j = i
            while quiet[j]:
                j += 1
            a, b = i, j
            for _ in range(25):                      # the soft edges of the words on both sides
                if a < b and db[a] > tail:
                    a += 1
                if b > a and db[b - 1] > tail:
                    b -= 1
            if b > a:
                out.append((a, b))
            i = j
        else:
            i += 1
    return out


def run_checks(out, cuts, style, db, heard, draft):
    import numpy as np
    r = run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", str(out)], what="Checking the video")
    st = json.loads(r.stdout)["streams"]
    v = next(s for s in st if s["codec_type"] == "video")
    a = next((s for s in st if s["codec_type"] == "audio"), None)
    want = (540, 960) if draft else (W, H)
    rot = any("rotation" in sd and float(sd["rotation"]) != 0 for sd in v.get("side_data_list", []) or [])
    vd, ad = float(v.get("duration", 0)), float(a.get("duration", 0)) if a else 0
    fmt = {"size": f"{v['width']}x{v['height']}", "fps": v.get("avg_frame_rate"), "video_s": round(vd, 2),
           "audio_s": round(ad, 2), "rotation_flag": rot, "moov_first": moov_first(out)}
    problems = []
    if (v["width"], v["height"]) != want:
        problems.append(f"size is {fmt['size']}")
    if v.get("avg_frame_rate") != "30/1" or v.get("r_frame_rate") != "30/1":
        problems.append(f"frame rate is {v.get('avg_frame_rate')}")
    if abs(vd - ad) > 0.1:
        problems.append(f"sound {ad:.2f} s and picture {vd:.2f} s differ")
    if rot:
        problems.append("rotation flag still set")
    if not fmt["moov_first"]:
        problems.append("not web-ready (moov atom at the end)")

    limit, gap = pause_rule(style)
    # The finished sound's levels: with "Even it out" the room is louder too, so the raw clip's levels
    # as they are would hide a lost word or a long pause in the noise.
    lv = finished_levels(cuts, db)
    th, loud = lv["threshold"], lv["loud"]
    # A word heard in the finished video at the edge of a pause is part of the word, not the pause (in a
    # noisy room a word's end can sink under the noise).
    spans = sorted((w["start"], w["end"]) for w in heard if norm(w["text"]))
    sil = []
    for a, b in pauses(db, lv):
        a, b = a / 100, b / 100
        for s0, s1 in spans:
            if s0 <= a < s1:
                a = s1
            if s0 < b <= s1:
                b = s0
        if b - a > limit + 0.08:
            sil.append(fmt_t(a))
    loud_joins = []
    for jt in cuts.get("joins", []):
        k = int(jt * 100)
        if 3 <= k < len(db) - 3 and db[k - 3:k].mean() > loud and db[k:k + 3].mean() > loud:
            loud_joins.append(fmt_t(jt))

    protect = set(load_words()["protect"])
    exp = [norm(w["text"]) for w in cuts["words"]]
    got = [norm(w["text"]) for w in heard if norm(w["text"])]
    sm = difflib.SequenceMatcher(None, exp, got, autojunk=False)
    # "Not heard" means nothing was heard in that place. Words heard as something else (two listens
    # of the same sound often differ) are only counted, because the sound is still there.
    def sounds_there(w):
        """Is there speech where this word should be? (A word that was cut away maps to no time.)"""
        a0_, b0_ = int(w["start"] * 100) - 10, int(w["end"] * 100) + 10
        if w["end"] - w["start"] < 0.08 or a0_ < 0 or b0_ > len(db):
            return False
        return float((db[a0_:b0_] > loud).mean()) >= 0.3

    missing, differently = [], 0
    for op, a0, b0, c0, d0 in sm.get_opcodes():
        if op not in ("delete", "replace"):
            continue
        for k in range(a0, b0):
            w = cuts["words"][k]
            if op == "replace" and k - a0 < d0 - c0:
                differently += 1
            elif sounds_there(w):
                differently += 1
            else:
                missing.append(w["text"])
    particles_unheard = [m for m in missing if norm(m) in protect]
    missing = [m for m in missing if norm(m) not in protect]
    last_ok = bool(exp and got and exp[-1] == got[-1])
    first_sound = np.where(db > th)[0]                  # a soft first word counts
    lead_ms = int(first_sound[0] * 10) if len(first_sound) else None
    res = {"format": fmt, "format_problems": problems, "long_pauses_at": sil, "cuts_inside_words_at": loud_joins,
           "words_not_heard": missing, "words_heard_differently": differently,
           "particles_not_heard": particles_unheard, "last_word_ok": last_ok, "lead_ms": lead_ms}
    return res


def voice_pitch(samples, db, top_db):
    """Median voice pitch (Hz) from the loudest voiced 40 ms frames, by autocorrelation."""
    import numpy as np
    a = samples.astype(np.float64) / 32768.0
    idx = [i for i in np.argsort(db)[::-1][:400] if db[i] > top_db]
    f0 = []
    for i in idx[:200]:
        x = a[i * 160:i * 160 + 640]
        if len(x) < 640:
            continue
        x = x - x.mean()
        ac = np.correlate(x, x, "full")[639:]
        lo, hi = SR // 400, SR // 70           # 70 to 400 Hz
        if ac[0] <= 0:
            continue
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] / ac[0] > 0.5:
            f0.append(SR / k)
    return round(float(np.median(f0))) if len(f0) > 10 else None


def caption_sync(timed, db, th):
    """Caption timing check on the FINAL audio. Words that come right after a pause have a clear sound
    start; count how many of those captions start within 60 ms of it."""
    on = onsets(db, th, 5)
    if not on or not timed:
        return None
    import bisect
    after_gap = [timed[0]] + [b for a, b in zip(timed, timed[1:]) if b["start"] - a["end"] > 0.08]
    ok = 0
    for w in after_gap:
        k = bisect.bisect_left(on, w["start"])
        near = [abs(on[j] - w["start"]) for j in (k - 1, k) if 0 <= j < len(on)]
        ok += int(bool(near) and float(min(near)) <= 0.06)
    return {"on_time": int(ok), "after_a_pause": len(after_gap), "words": len(timed)}


# ---------------------------------------------------------------- the work itself
def set_status(wd, **kw):
    st = load_json(wd / "render_status.json", {}) or {}
    st.update(kw, updated=time.time())
    save_json(wd / "render_status.json", st)


def ffmpeg_with_progress(cmd, total, log, wd, stage, p0, p1):
    with open(log, "a", encoding="utf-8") as lf:
        lf.write("$ " + " ".join(str(c) for c in cmd) + "\n")
        lf.flush()
        p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=lf, text=True, cwd=ROOT, **NO_WINDOW)
        last = 0.0
        for line in p.stdout:
            m = re.match(r"out_time_us=(\d+)", line)
            if m and total > 0 and time.time() - last > 2:
                frac = min(1.0, int(m.group(1)) / 1e6 / total)
                set_status(wd, stage=stage, percent=round(p0 + (p1 - p0) * frac))
                last = time.time()
        rc = p.wait()
        lf.write(f"\n[exit code {rc}]\n\n")
    return rc


def last_error(log):
    try:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-4000:]


def do_render(clip, draft):
    wd = work_dir(clip)
    log = wd / "logs" / ("render-draft.log" if draft else "render.log")
    log.write_text("", encoding="utf-8")
    style = load_style()
    require_approved(wd, clip)
    require_plan_ok(wd)
    cuts = load_json(wd / "cuts.json")
    info = probe(clip)
    notes = []
    rubber = has_filter("rubberband")
    if abs(cuts["speed"] - 1) > 1e-3 and not rubber:
        notes.append("This FFmpeg has no rubberband, so the speed change uses atempo (still natural, slightly less smooth).")
    can_tm = has_filter("zscale") and has_filter("tonemap")
    if info["hdr"] and not can_tm:
        notes.append("This clip is HDR but this FFmpeg cannot convert it. Colours may look washed out.")
    fx_rows = []
    if modes.saved(wd) == "effects":
        fx_rows, skipped = effects_plan.resolve(effects_plan.load(wd, cuts), effects_plan.timed(wd, cuts))
        notes += skipped
        if fx_rows and not modes.effects_ready():
            raise UserError("Effects are not set up on this computer. Say \"set me up\" and add effects.")
    broll_rows, broll_audio = [], "mute"               # B-ROLL (new): the user's own clips, as approved
    if modes.saved(wd) == "effects":
        broll.require(wd, cuts)
        broll_rows, skipped = broll.rows_of(wd, cuts)
        notes += skipped
        broll_audio = (broll.load(wd, cuts) or {}).get("audio") or "mute"
        if any(r["hdr"] for r in broll_rows) and not can_tm:
            notes.append("A b-roll clip is HDR but this FFmpeg cannot convert it. Its colours may look washed out.")

    # 1. the final sound (cuts, speed, optional loudness)
    T = {"start": time.time()}
    set_status(wd, state="running", stage="sound", percent=2)
    fa, f16 = final_sound(clip, wd, cuts, style, rubber, log)
    voice, broll_report = fa, []      # B-ROLL (new): a kept clip sound goes under the voice first
    if broll_rows:
        voice, broll_report = broll.mix(fa, broll_rows, wd, broll_audio)
    audio, sound_report = voice, []
    if fx_rows:                      # the user's sounds, before the long video work: a bad file stops here
        audio, sound_report = sounds.mix(voice, fx_rows, wd)

    # 2. caption timing from the final sound
    T["sound"] = time.time()
    set_status(wd, stage="captions", percent=10)
    timed, heard, db = final_timing(wd, cuts, style, f16, log)
    total = len(db) / 100
    ass_rel = None
    n_cards, cap_stats = 0, {}
    if style["captions"]["mode"] != "off" and timed:
        ass = wd / "captions.ass"
        n_cards, cap_stats = write_ass(ass, timed, style, total, effects_stage.seams(fx_rows))
        ass_rel = filter_path(ass)

    # 3. the picture, one pass
    T["caption timing"] = time.time()
    set_status(wd, stage="video", percent=20)
    frames = sum(round((b - a) * FPS) for a, b in cuts["segments"])
    vdur = frames / FPS / float(cuts["speed"])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    final = output_video(clip, "draft" if draft else "edited")
    part = final.with_name(final.stem + ".part.mp4")
    if part.exists():
        part.unlink()
    enc = ["-c:v", "libx264", "-preset", "ultrafast" if draft else "veryfast", "-crf", "30" if draft else "20",
           "-pix_fmt", "yuv420p", "-r", str(FPS), "-threads", "0"]
    ending = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-t", f"{vdur:.3f}",
              "-metadata:s:v:0", "rotate=0", "-movflags", "+faststart", rel(part)]
    begin = [tool("ffmpeg"), "-hide_banner", "-nostats", "-y", "-progress", "pipe:1"]

    def ffmpeg(args, p0, p1, stage):
        if ffmpeg_with_progress([*begin, *args], vdur, log, wd, stage, p0, p1) != 0:
            raise UserError(f"The render failed. {plain_reason(last_error(log))} Full log: {rel(log)}")

    w, h = (540, 960) if draft else (W, H)
    if not fx_rows:                                          # a clean edit: one pass
        if broll_rows:                                       # B-ROLL (new): clips, then captions on top
            g = video_graph(cuts, style, info, None, draft, can_tm, out="cut") + ";\n" + \
                broll.graph("[cut]", broll_rows, 2, w, h, ass_rel, can_tm)
        else:
            g = video_graph(cuts, style, info, ass_rel, draft, can_tm)
        (wd / "video_graph.txt").write_text(g, encoding="utf-8")
        ffmpeg(["-i", str(clip), "-i", rel(audio), *broll.inputs(broll_rows),
                *filter_script_args(wd / "video_graph.txt"),
                "-map", "[v]", "-map", "1:a", "-af", f"apad,atrim=0:{vdur:.3f}", *enc, *ending], 20, 92, "video")
    else:
        tags = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
        base, drawn = wd / "fx_base.mp4", wd / "fx_out.mp4"
        (wd / "video_graph.txt").write_text(video_graph(cuts, style, info, None, draft, can_tm, base=True),
                                            encoding="utf-8")
        ffmpeg(["-i", str(clip), *filter_script_args(wd / "video_graph.txt"), "-map", "[v]", "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS),
                *tags, "-t", f"{vdur:.3f}", rel(base)], 20, 35, "cut for effects")
        T["cut for effects"] = time.time()
        set_status(wd, stage="effects", percent=35)
        drawn.unlink(missing_ok=True)
        effects_stage.run_effects(base, drawn, fx_rows, wd, 540 if draft else W, log,
                                  lambda p: set_status(wd, stage="effects", percent=round(35 + 45 * p)))
        T["effects"] = time.time()
        # B-ROLL (new): the clips over the effects video, then the captions on top (no clips: as before)
        (wd / "final_graph.txt").write_text(broll.graph("[0:v]", broll_rows, 2, w, h, ass_rel, can_tm),
                                            encoding="utf-8")
        ffmpeg(["-i", rel(drawn), "-i", rel(audio), *broll.inputs(broll_rows),
                *filter_script_args(wd / "final_graph.txt"),
                "-map", "[v]", "-map", "1:a", "-af", f"apad,atrim=0:{vdur:.3f}", *enc, *tags, *ending],
               80, 92, "captions and sound")
    os.replace(part, final)

    # 4. checks
    T["video"] = time.time()
    set_status(wd, stage="checks", percent=95)
    checks = run_checks(final, cuts, style, db, heard, draft)
    raw16, _ = read_wav(extract_wav(clip, wd / "audio16k.wav", log=log))
    raw_db = db_profile(raw16)
    final16, _ = read_wav(f16)
    checks["pitch_hz"] = {"before": voice_pitch(raw16, raw_db, cuts["speech"] - 12),
                          "after": voice_pitch(final16, db, cuts["speech"] - 12)}
    checks["caption_sync"] = caption_sync(timed, db, finished_levels(cuts, db)["threshold"])
    T["checks"] = time.time()
    checks["effects"] = [{k: r[k] for k in ("fx", "start", "end", "planned", "how", "word", "sound", "sound_md5")}
                         for r in fx_rows]
    known = sounds.links() if fx_rows else {}
    checks["effect_sounds"] = [dict(done, link=known.get(done["sound"])) for done in sound_report]
    if fx_rows:                       # where each effect really starts, in the picture and in the sound
        set_status(wd, stage="effect timing", percent=97)
        try:
            checks["effect_sync"] = sync_check.check(fx_rows, drawn, final, base, voice)
        except UserError as e:
            checks["effect_sync_error"] = str(e)
        T["effect timing"] = time.time()
    checks["broll"] = [dict({k: r[k] for k in ("file", "start", "end", "on", "how", "trimmed", "trim_why")},
                            sound=done["note"]) for r, done in zip(broll_rows, broll_report)]
    if broll_rows:                    # B-ROLL (new): where the video really cuts to each clip and back
        set_status(wd, stage="b-roll timing", percent=98)
        try:
            checks["broll_sync"] = sync_check.broll_check(broll_rows, final, vdur)
        except UserError as e:
            checks["broll_sync_error"] = str(e)
        T["b-roll timing"] = time.time()
    keys = list(T)
    checks["stage_seconds"] = {k: round(T[k] - T[keys[i - 1]], 1) for i, k in enumerate(keys) if i}
    checks["cards"] = n_cards
    checks["captions"] = cap_stats
    checks["notes"] = notes
    save_json(wd / "checks.json", checks)
    write_notes(clip, final, cuts, style, checks, notes)

    # 5. tidy up big temporary files (logs and small files stay, fix rounds need them)
    if not draft:
        for f in ("audio16k.wav", "final_audio.wav", "final16k.wav", "fx_audio.wav", "broll_audio.wav"):
            try:
                (wd / f).unlink()
            except OSError:
                pass
    for f in ("fx_base.mp4", "fx_out.mp4"):
        (wd / f).unlink(missing_ok=True)
    return final, checks


def write_notes(clip, final, cuts, style, ch, notes):
    cap = style["captions"]
    L = [f"# Edit notes: {Path(clip).name}", "",
         f"Finished video: {final.name} ({fmt_t(ch['format']['video_s'])} long, was {fmt_t(cuts['raw_duration'])}).", "",
         "## What was cut, and why", "",
         f"- Pauses: {cuts['pauses_shortened']} pauses longer than {cuts['pause_limit']} s were shortened to a "
         f"{cuts['pause_gap']} s gap. Nothing you said was cut to do this."]
    if cuts["pauses_kept_protected"]:
        L.append(f"- {cuts['pauses_kept_protected']} pauses were kept as they are, to keep a protected word with the word before it.")
    big = [r for r in cuts["removed"] if r["why"] != "filler"]
    for r in sorted(cuts["removed"], key=lambda r: r["start"]):
        if r["why"] == "filler" and any(b["start"] <= r["start"] and r["end"] <= b["end"] for b in big):
            continue
        what = {"filler": "filler sound", "retake": "retake (repeated take)"}.get(r["why"], r["why"])
        L.append(f"- {fmt_t(r['start'])} in your clip: {what}" + (f": \"{r['text']}\"" if r["text"] else ""))
    if cuts["fillers_kept"]:
        L.append(f"- Fillers kept (joined to a word, or you chose to keep them): {', '.join(cuts['fillers_kept'])}")
    if cuts["dropped_noise"]:
        L += ["", "## Sounds dropped as noise (please check by ear)", ""]
        L += [f"- {d['at']} in your clip: {d['kind']} ({int(d['len'] * 1000)} ms)" for d in cuts["dropped_noise"]]
    if ch.get("effects"):
        L += ["", "## Effects", ""]
        for e, s in zip(ch["effects"], ch.get("effect_sounds") or [{}] * len(ch["effects"])):
            heard = "no sound" if s.get("sound") in (None, sounds.NONE) else \
                f"sound {s['sound']} (page link: {s.get('link') or 'not recorded'})"
            L.append(f"- {fmt_t(e['start'])} to {fmt_t(e['end'])}: {e['fx']}, {heard}.")
        L.append("- Effects by Vibha Ramprakash (MIT). Whether they cover your face is not measured.")
    if ch.get("broll"):                                      # B-ROLL (new)
        L += ["", "## B-roll (your own clips, full screen, captions on top)", ""]
        for b in ch["broll"]:
            L.append(f"- {fmt_t(b['start'])} to {fmt_t(b['end'])}: {b['file']}, on \"{b['on']}\""
                     + (f", trimmed ({b['trim_why']})" if b["trimmed"] else "") + f", sound: {b['sound']}.")
    L += ["", "## Settings used", "",
          f"- Speed {cuts['speed']}x. Pauses: {style['pauses']}.",
          f"- Captions: {cap['mode']}, {cap['position']}, {cap['size']}, up to {cap['words_per_card']} words. "
          "The position is your choice: the frame check reports it if captions cover your microphone or an object, "
          "but never moves them." if cap["mode"] != "off" else "- Captions: off.",
          "", "## Checks", ""]
    f = ch["format"]
    L.append(f"- Format: {f['size']}, {str(f['fps']).replace('/1', '')} fps, sound {f['audio_s']} s, picture {f['video_s']} s, "
             f"{'web-ready' if f['moov_first'] else 'not web-ready'}." + (f" Problems: {', '.join(ch['format_problems'])}." if ch["format_problems"] else " All good."))
    L.append("- Long pauses left: " + (", ".join(ch["long_pauses_at"]) if ch["long_pauses_at"] else "none."))
    L.append("- Cuts inside a word: " + (", ".join(ch["cuts_inside_words_at"]) if ch["cuts_inside_words_at"] else "none."))
    if ch["words_not_heard"]:
        L.append("- Words the checker did not hear (please listen): " + ", ".join(ch["words_not_heard"]))
    else:
        L.append("- Words: every word is still there.")
    if ch.get("words_heard_differently"):
        L.append(f"- {ch['words_heard_differently']} words were heard slightly differently by the checker. "
                 "That is normal; the captions use your checked words.")
    if ch["particles_not_heard"]:
        L.append("- Small words like " + ", ".join(sorted(set(ch["particles_not_heard"]))) +
                 " are often not heard by the checker. They were not cut.")
    for n in notes:
        L.append(f"- Note: {n}")
    L += ["", "## Want changes?", "",
          "Watch the video in your normal video player. Then send all your fixes in one message, with times",
          "from this video. For example: \"At 0:12 the caption says Whats App. It should be WhatsApp.\"", ""]
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / (re.sub(r"-(edited|draft)$", "", final.stem) + "-edit-notes.md")).write_text("\n".join(L), encoding="utf-8")


def sound_lines(report):
    """What was done with the user's sounds, for the summary."""
    used = [r for r in report if r.get("used")]
    if not used:
        return ["Your sounds: none. No sound was added."] if report else []
    L = [f"Your sounds: on {len(used)} of {len(report)} effects, mixed under your voice (loudest moment about "
         f"{sounds.UNDER_VOICE} dB below it). Please listen."]
    short = [fmt_t(r["start"]) for r in used if r["cut"]]
    held = [fmt_t(r["start"]) for r in used if r["held_down"]]
    if short:
        L.append("  Cut short and faded out at " + ", ".join(short) + ".")
    if held:
        L.append("  Turned down for a moment to avoid clipping at " + ", ".join(held) + ".")
    return L


def summary_lines(final, checks):
    ok = not (checks["format_problems"] or checks["long_pauses_at"] or checks["cuts_inside_words_at"] or checks["words_not_heard"])
    L = [f"Done: {rel(final)} ({fmt_t(checks['format']['video_s'])}, {checks['format']['size']}, {checks['cards']} caption cards)."]
    L.append("Measured checks (format, pauses, words): all passed." if ok else "Measured checks: " + "; ".join(filter(None, [
        ("format: " + ", ".join(checks["format_problems"])) if checks["format_problems"] else "",
        ("long pauses at " + ", ".join(checks["long_pauses_at"])) if checks["long_pauses_at"] else "",
        ("possible cut inside a word at " + ", ".join(checks["cuts_inside_words_at"])) if checks["cuts_inside_words_at"] else "",
        ("words not heard: " + ", ".join(checks["words_not_heard"])) if checks["words_not_heard"] else ""])))
    if checks.get("lead_ms") is not None:
        L.append(f"Starts {checks['lead_ms']} ms before your first word.")
    if checks.get("effects"):
        f = checks["format"]
        L.append(f"Effects: {len(checks['effects'])} ({', '.join(e['fx'] for e in checks['effects'])}). "
                 f"Sound {f['audio_s']} s, picture {f['video_s']} s.")
        L += sound_lines(checks.get("effect_sounds") or [])
        if checks.get("effect_sync"):
            L += sync_check.summary(checks["effect_sync"])
        elif checks.get("effect_sync_error"):
            L.append("Effect timing was not measured: " + checks["effect_sync_error"])
    if checks.get("broll"):                                  # B-ROLL (new)
        L.append(f"B-roll: {len(checks['broll'])} clips ({', '.join(b['file'] for b in checks['broll'])}), "
                 f"full screen, sound: {checks['broll'][0]['sound']}. Your voice runs under every clip.")
        if checks.get("broll_sync"):
            L += sync_check.broll_summary(checks["broll_sync"])
        elif checks.get("broll_sync_error"):
            L.append("B-roll timing was not measured: " + checks["broll_sync_error"])
    p = checks.get("pitch_hz") or {}
    if p.get("before") and p.get("after"):
        L.append(f"Voice pitch: {p['before']} Hz before, {p['after']} Hz after.")
    sy = checks.get("caption_sync")
    if sy:
        L.append(f"Caption timing: {sy['on_time']} of {sy['after_a_pause']} words that follow a pause start on the "
                 "sound (within 60 ms), timed on the final, sped-up audio.")
    st = checks.get("stage_seconds")
    if st:
        L.append("Time: " + ", ".join(f"{k} {v:.0f} s" for k, v in st.items()) + f" (total {sum(st.values()):.0f} s).")
    cs = checks.get("captions") or {}
    if cs:
        L.append(f"Captions: {'all one line' if not cs.get('two_line') else str(cs['two_line']) + ' with two lines'}"
                 + (f", {cs['too_wide']} too wide" if cs.get("too_wide") else "")
                 + f" ({cs.get('shrunk', 0)} made a little smaller, {cs.get('split', 0)} split to fit).")
    for n in checks.get("notes", []):
        L.append("Note: " + n)
    return L


def check_only(clip, wd):
    style, cuts = load_style(), load_json(wd / "cuts.json")
    final = output_video(clip)
    heard = (load_json(wd / "final_heard.json") or {}).get("words")
    if not (cuts and final.exists() and heard):
        raise UserError("There is no finished video to check yet. Render it first.")
    f16 = wd / "check16k.wav"
    extract_wav(final, f16, log=wd / "logs" / "checks.log")
    samples, _ = read_wav(f16)
    checks = run_checks(final, cuts, style, db_profile(samples), heard, False)
    old = load_json(wd / "checks.json", {}) or {}
    checks["cards"], checks["notes"] = old.get("cards", 0), old.get("notes", [])
    save_json(wd / "checks.json", checks)
    write_notes(clip, final, cuts, style, checks, checks["notes"])
    f16.unlink()
    for line in summary_lines(final, checks):
        say(line)
    return 0


# ---------------------------------------------------------------- detached worker and waiting
def worker(clip, draft):
    guard_clip(clip)
    wd = work_dir(clip)
    set_status(wd, state="running", pid=os.getpid(), started=time.time(), stage="starting", percent=0,
               draft=draft, output=None, message="")
    try:
        with keep_awake():
            final, checks = do_render(clip, draft)
        set_status(wd, state="done", percent=100, output=rel(final), message="\n".join(summary_lines(final, checks)))
    except UserError as e:
        set_status(wd, state="failed", message=str(e))
    except Exception as e:  # never die silently
        import traceback
        (wd / "logs" / "render-crash.txt").write_text(traceback.format_exc(), encoding="utf-8")
        set_status(wd, state="failed", message=f"Something unexpected went wrong ({type(e).__name__}). "
                                               f"Details: {rel(wd / 'logs' / 'render-crash.txt')}")


def start_detached(clip, draft):
    args = [sys.executable, str(Path(__file__).resolve()), "--worker", str(clip)] + (["--draft"] if draft else [])
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT, close_fds=True)
    if os.name == "nt":
        # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP: a hidden console that FFmpeg shares, so no black
        # window ever shows (a fully detached process would make each FFmpeg open its own window)
        base = 0x08000000 | 0x00000200
        try:
            return subprocess.Popen(args, creationflags=base | 0x01000000, **kw)   # + CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            return subprocess.Popen(args, creationflags=base, **kw)
    return subprocess.Popen(args, start_new_session=True, **kw)


def wait(wd, limit=WAIT_LIMIT):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = load_json(wd / "render_status.json", {}) or {}
        if st.get("state") in ("done", "failed"):
            return st
        if st.get("pid") and not pid_alive(st["pid"]) and time.time() - st.get("updated", 0) > 5:
            st = load_json(wd / "render_status.json", {}) or {}
            if st.get("state") not in ("done", "failed"):
                set_status(wd, state="failed", message="The render stopped unexpectedly (was the computer asleep "
                                                       "or the lid closed?). Plug in, keep the lid open, and try again.")
                return load_json(wd / "render_status.json")
        time.sleep(2)
    return load_json(wd / "render_status.json", {}) or {}


def report(st):
    if st.get("state") == "done":
        say(st["message"])
        return 0
    if st.get("state") == "failed":
        say("Problem: " + st.get("message", "The render failed."))
        return 2
    say(f"Still rendering ({st.get('stage', '?')}, {st.get('percent', 0)}%). It keeps going on its own. "
        "To keep waiting, run: python scripts/render.py --wait")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--draft", action="store_true", help="a quick small draft (540x960)")
    ap.add_argument("--full", action="store_true", help="the full video, even when the settings ask for a draft first")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--worker")
    ap.add_argument("--foreground", action="store_true", help="render in this window (for tests)")
    ap.add_argument("--check-only", action="store_true", help="run the checks again on the finished video")
    a = ap.parse_args()
    need("numpy", "faster_whisper")

    if a.worker:
        worker(Path(a.worker), a.draft)
        return 0
    clip = find_clip(a.clip)
    wd = work_dir(clip)
    st = load_json(wd / "render_status.json", {}) or {}
    running = st.get("state") == "running" and pid_alive(st.get("pid"))
    if a.status:
        state = st.get("state", "not started")
        say(f"Render: {state}" + (f", {st.get('stage', '')} {st.get('percent', 0)}%" if state == "running" else
                                  (f". {st.get('output')}" if state == "done" else "")))
        return 0
    if a.wait:
        return after(clip, report(wait(wd)))
    if a.check_only:
        return check_only(clip, wd)
    # Hard gates: the user approved the words, then the cut plan. No way around them here.
    require_approved(wd, clip)
    require_plan_ok(wd)
    draft = a.draft or (not a.full and draft_wanted(clip, wd))
    if running:
        say("A render of this clip is already running. Waiting for it.")
        return after(clip, report(wait(wd)))
    cuts = load_json(wd / "cuts.json")
    if modes.saved(wd) == "effects" and effects_plan.resolve(effects_plan.load(wd, cuts),
                                                             effects_plan.timed(wd, cuts))[0]:
        say(effects_plan.RENDER_WARNING)
    if modes.saved(wd) == "effects" and broll.rows_of(wd, cuts)[0]:
        say(broll.RENDER_NOTE)                               # B-ROLL (new)
    if a.foreground:
        worker(clip, draft)
        return after(clip, report(load_json(wd / "render_status.json")))
    save_json(wd / "render_status.json", {"state": "running", "stage": "starting", "percent": 0, "updated": time.time()})
    p = start_detached(clip, draft)
    set_status(wd, pid=p.pid)
    say(f"Rendering {'a quick draft of ' if draft else ''}{clip.name}. It runs on its own and keeps the computer awake. "
        "Keep the laptop plugged in.")
    return after(clip, report(wait(wd)))


def draft_wanted(clip, wd):
    """The settings ask for a quick draft first, and there is no draft of this exact plan yet."""
    if not load_style().get("draft_first"):
        return False
    d = output_video(clip, "draft")
    return not (d.exists() and d.stat().st_mtime > (wd / "plan_ok.json").stat().st_mtime)


FACE_NOTE = ("Not measured: whether captions or effects cover the face or the microphone. No script checks this. "
             "Report only what you see in the stills, and say it was not measured.")


SEEN_ON_DRAFT = ("No new stills: you looked at the draft of this same plan. Say that, and that you did not look "
                 "at the full video. Not measured: whether captions cover the face or the microphone.")


def seen_on_draft(clip, wd):
    """There is a draft of this exact plan, so its stills were already looked at."""
    d, ok = output_video(clip, "draft"), wd / "plan_ok.json"
    return d.exists() and ok.exists() and d.stat().st_mtime > ok.stat().st_mtime


def after(clip, code):
    """When the render is done: save the stills for Claude to look at (once per plan: not again for the
    full video after its draft), and one line on token use."""
    st = load_json(work_dir(clip) / "render_status.json", {}) or {}
    if code != 0 or st.get("state") != "done":
        return code
    from grab_frames import finished_video, grab
    video = finished_video(str(clip))
    if video.stem.endswith("-draft"):
        say("This is the quick draft (small and fast). Watch it, then say ok for the full video, or send fixes.")
    if not video.stem.endswith("-draft") and seen_on_draft(clip, work_dir(clip)):
        say(SEEN_ON_DRAFT)
    else:
        try:
            checked = load_json(work_dir(clip) / "checks.json", {}) or {}
            middles = sorted((e["start"] + e["end"]) / 2                 # B-ROLL (new): each clip too
                             for e in checked.get("effects", []) + checked.get("broll", [])) or None
            say("Stills to look at: " + ", ".join(rel(f) for f in grab(video, at=middles)))
            say(FACE_NOTE)
        except UserError as e:
            say(f"(No stills: {e})")
    try:
        import token_report
        say(token_report.summary(write=True))
    except Exception:
        pass        # outside a Claude chat (tests) there is no token count
    return code


if __name__ == "__main__":
    entry(main)
