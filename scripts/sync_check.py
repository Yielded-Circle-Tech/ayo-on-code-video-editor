"""Where does every effect really start, compared with the word it starts on?

render.py calls check() after each render with effects. By hand, on a finished video:
    python scripts/sync_check.py --work work/NAME --video output/NAME-edited.mp4 --clean CLEAN.mp4
CLEAN is the same cut without effects.

planned start = the key word's time on the finished video, minus 0.15 s.
picture start = the first frame that differs from the same cut without effects.
sound start   = where your chosen sound is found in the finished sound, minus the clean sound.
An effect with No sound is checked in the picture only. A start more than 0.2 s from the plan is
flagged. A key word whose time is unsure is never passed, and neither is a start that could not be
found. Reads only. Prints a short table.
"""
import argparse
import subprocess
from pathlib import Path

import sounds
from common import FPS, NO_WINDOW, UserError, entry, fmt_t, load_json, say, tool
from effects import timing

LIMIT = 0.2
RATE = 48000
SMALL_W, SMALL_H = 135, 240
STRONG, SHARE = 30, 0.8      # a pixel changed by more than STRONG of 255; SHARE: percent of pixels that count
ALIKE = 0.6                  # how alike (0 to 1) the added sound and the chosen file must be to count as found


def pipe(args):
    r = subprocess.run([tool("ffmpeg"), "-v", "error", *args], capture_output=True, **NO_WINDOW)
    if r.returncode != 0:
        raise UserError("FFmpeg could not read the video: " + r.stderr.decode("utf-8", "replace")[-200:])
    return r.stdout


def sound(path):
    import numpy as np
    raw = pipe(["-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"])
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def find_sound(residual, template, near, reach=0.6):
    """The second the template starts within reach of a time, or None when nothing there is like it."""
    import numpy as np
    a = max(0, int((near - reach) * RATE))
    part = residual[a:int((near + reach) * RATE) + len(template)]
    n = len(template)
    if len(part) <= n or not n:
        return None
    size = 1 << int(np.ceil(np.log2(len(part) + n)))
    corr = np.fft.irfft(np.fft.rfft(part, size) * np.conj(np.fft.rfft(template, size)), size)
    corr = np.abs(corr[:len(part) - n + 1])
    total = np.concatenate([[0.0], np.cumsum(part ** 2)])
    power = total[n:] - total[:-n]
    alike = corr / np.sqrt(np.maximum(power, 0.05 * power.max()) * (template ** 2).sum() + 1e-20)
    best = int(alike.argmax())
    return round((a + best) / RATE, 3) if alike[best] >= ALIKE else None


def frames(path, t0, seconds):
    import numpy as np
    raw = pipe(["-ss", f"{t0:.4f}", "-i", str(path), "-t", f"{seconds:.4f}", "-map", "0:v:0",
                "-vf", f"scale={SMALL_W}:{SMALL_H},format=gray", "-f", "rawvideo", "-"])
    n = len(raw) // (SMALL_W * SMALL_H)
    return np.frombuffer(raw[:n * SMALL_W * SMALL_H], dtype=np.uint8).reshape(n, SMALL_H, SMALL_W).astype(np.int16)


def picture_start(video, clean, start, end, free_from=0.0, reach=0.5):
    """The time of the first frame near start that differs from the clean cut, or None. A percent of
    strongly changed pixels is used, so a small new word counts too. free_from: the end of the effect
    before this one."""
    import numpy as np

    def diff(t0, seconds):
        x, y = frames(video, t0, seconds), frames(clean, t0, seconds)
        n = min(len(x), len(y))
        return (np.abs(x[:n] - y[:n]) > STRONG).mean(axis=(1, 2)) * 100

    t0 = max(0, round(max(start - reach, free_from + 0.04) * FPS)) / FPS
    d = diff(t0, max(0.1, start - t0) + reach)
    # the usual difference between two encodes, taken where no effect runs
    quiet = d[:max(0, int((start - t0 - 0.25) * FPS))]
    if len(quiet) < 4:
        quiet = diff(round((end + 0.1) * FPS) / FPS, 0.2)
    base = float(np.percentile(quiet, 95)) if len(quiet) else 0.0
    limit = max(base * 2, base + SHARE)
    for k in range(len(d) - 1):
        if d[k] > limit and d[k + 1] > limit:
            return round(t0 + k / FPS, 3)
    return None


def verdict(r):
    wanted = ("picture", "sound") if r["has_sound"] else ("picture",)
    off = [abs(r[k] - r["planned"]) for k in wanted if r[k] is not None]
    if any(v > LIMIT + 1e-9 for v in off):
        return "FLAG"
    if len(off) < len(wanted):
        return "not measured"
    return "ok" if r["how"] in timing.SURE else "unsure"


def check(rows, picture_video, sound_video, clean_picture, clean_sound):
    """rows: the effects in time order (fx, start, end, planned, how, word, sound). The picture is compared
    between picture_video and clean_picture, the sound between sound_video and clean_sound."""
    x, y = sound(sound_video), sound(clean_sound)
    n = min(len(x), len(y))
    residual = x[:n] - y[:n]
    out, free_from = [], 0.0
    for r in rows:
        done = {key: r[key] for key in ("fx", "word", "how", "start", "planned")}
        done["picture"] = picture_start(picture_video, clean_picture, r["start"], r["end"], free_from)
        done["has_sound"] = r.get("sound") not in (None, sounds.NONE)
        done["sound"] = None
        if done["has_sound"]:
            try:
                done["sound"] = find_sound(residual, sounds.prepared(r)[0].mean(axis=1), r["start"])
            except UserError:
                pass                                    # the file is gone: not measured
        done["verdict"] = verdict(done)
        out.append(done)
        free_from = r["end"]
    return out


def summary(results):
    """The lines for the user."""
    ok = sum(r["verdict"] == "ok" for r in results)
    L = [f"Effect timing: {ok} of {len(results)} start within {LIMIT} s of their key word's plan "
         "(measured in the picture, and in the sound where there is one)."]
    for r in results:
        def gap(v):
            return "not found" if v is None else f"{v - r['planned']:+.2f} s"
        note = {"unsure": ", the word's time is unsure, so this is not a pass"}.get(r["verdict"], "")
        heard = f"sound {gap(r['sound'])}" if r["has_sound"] else "no sound"
        L.append(f"  {r['verdict']}: {r['fx']} on \"{r['word']}\" at {fmt_t(r['planned'])}, picture "
                 f"{gap(r['picture'])}, {heard}{note}.")
    return L


# ---------------------------------------------------------------- B-ROLL (new): the cut to a clip and back
BROLL_LIMIT = 0.1            # a full-screen clip should cut in and out on its planned frame
CUT_SHARE = 40               # percent of pixels that change strongly from one frame to the next at a cut


def cut_at(video, near, reach=0.4):
    """The time of the frame where most of the picture changes at once, near a time. None: no cut there."""
    import numpy as np
    t0 = max(0.0, round((near - reach) * FPS) / FPS)
    f = frames(video, t0, 2 * reach)
    if len(f) < 2:
        return None
    d = (np.abs(np.diff(f, axis=0)) > STRONG).mean(axis=(1, 2)) * 100
    k = int(d.argmax())
    return round(t0 + (k + 1) / FPS, 3) if d[k] >= CUT_SHARE else None


def broll_check(rows, video, total=None):
    """rows: the clips in time order (file, start, end, on). Where the finished video cuts to each clip
    and back to the speaker. A clip that runs to the end of the video has no cut back."""
    out = []
    for r in rows:
        done = {key: r[key] for key in ("file", "start", "end", "on")}
        done["picture"] = cut_at(video, r["start"])
        at_end = total is not None and r["end"] >= total - 1.0 / FPS
        done["back"] = None if at_end else cut_at(video, r["end"])
        found = [abs(done["picture"] - r["start"]) if done["picture"] is not None else None]
        if not at_end:
            found.append(abs(done["back"] - r["end"]) if done["back"] is not None else None)
        done["verdict"] = ("not measured" if None in found else
                           "FLAG" if max(found) > BROLL_LIMIT + 1e-9 else "ok")
        out.append(done)
    return out


def broll_summary(results):
    ok = sum(r["verdict"] == "ok" for r in results)
    L = [f"B-roll timing: {ok} of {len(results)} clips cut in and out within {BROLL_LIMIT} s of the plan "
         "(measured in the picture)."]
    for r in results:
        def gap(v, want):
            return "not found" if v is None else f"{v - want:+.2f} s"
        L.append(f"  {r['verdict']}: {r['file']} on \"{r['on']}\" at {fmt_t(r['start'])}, in {gap(r['picture'], r['start'])}"
                 + (f", back {gap(r['back'], r['end'])}" if r["back"] is not None or r["verdict"] != "ok" else
                    ", runs to the end") + ".")
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="the clip's work folder")
    ap.add_argument("--video", required=True, help="the finished video with effects")
    ap.add_argument("--clean", required=True, help="the same cut without effects")
    a = ap.parse_args()
    for p in (a.video, a.clean):
        if not Path(p).is_file():
            raise UserError(f"I cannot find {p}.")
    wd = Path(a.work)
    rows = (load_json(wd / "checks.json") or {}).get("effects")
    if not rows:
        raise UserError("This folder has no finished effects render to measure.")
    if "planned" not in rows[0]:
        raise UserError("That render is older than this check, so it has no planned starts. Render it again.")
    say(*summary(check(rows, a.video, a.video, a.clean, a.clean)))


if __name__ == "__main__":
    entry(main)
