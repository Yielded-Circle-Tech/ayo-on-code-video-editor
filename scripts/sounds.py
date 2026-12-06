"""The user's own downloaded sound effects, played softly at the start of an effect.

Usage:
  python scripts/sounds.py                      list the sounds in input/sounds
  python scripts/sounds.py play 2               hear a sound (number or file name)
  python scripts/sounds.py link 2 PAGE_LINK     record the web page a sound came from

The user downloads every sound and puts it in input/sounds, which is never committed or zipped.
Nothing here makes, fetches or chooses a sound. A sound is chosen for each effect with
choose_effects.py sound. A chosen file that is missing, or changed since it was chosen, stops the
edit: no other sound is ever used in its place.

In the video a sound starts with its effect (silence at its start is skipped), plays for at most
MAX_PLAY seconds or the length of the effect, and fades out when cut short. Its loudest moment sits
UNDER_VOICE dB below the speaker, its peak stays under PEAK_DB, and it is turned down for a moment
wherever voice plus sound would go over CEILING. The voice itself is never changed. Stdlib only,
except that numpy is loaded to work on the sound.
"""
import argparse
import hashlib
import re
import subprocess
import wave
from pathlib import Path

from common import INPUT, NO_WINDOW, UserError, entry, open_for_user, rel, say, tool

TYPES = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
WHERE = "input/sounds"
LINKS = "links.txt"
PAGE = "https://pixabay.com/sound-effects/"
NONE = "none"
MAX_PLAY = 3.0                  # seconds of a sound that are used, at most
UNDER_VOICE = 12                # dB: the loudest 50 ms of a sound against the speaking voice
PEAK_DB = -9.0                  # the highest peak a sound may reach
SILENT_VOICE_DB = -20.0         # peak of a sound when there is no voice to compare with
CEILING = 0.97                  # voice plus sound stays under this (1 is full volume)
RATE = 48000
LOOK = 15                       # seconds of a file that are read
FADE_IN, FADE_OUT = 0.005, 0.25


# ---------------------------------------------------------------- the folder
def folder():
    """The user's sounds folder, made when it is not there yet."""
    d = INPUT / "sounds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def files():
    return sorted((p for p in folder().iterdir() if p.is_file() and p.suffix.lower() in TYPES),
                  key=lambda p: p.name.casefold())


def other_files():
    """Files in the folder that are not used, so the user can be told."""
    return [p for p in folder().iterdir()
            if p.is_file() and p.suffix.lower() not in TYPES and p.name != LINKS and not p.name.startswith(".")]


def find(text):
    """The file with this number in the list, or exactly this name. Never a near match."""
    text, have = str(text).strip(), files()
    if text.isdigit() and 1 <= int(text) <= len(have):
        return have[int(text) - 1]
    for p in have:
        if p.name.casefold() == text.casefold():
            return p
    raise UserError(f"There is no sound \"{text}\" in {WHERE}. "
                    + ("Sounds there: " + ", ".join(f"{n}. {p.name}" for n, p in enumerate(have, 1)) + "."
                       if have else "That folder has no sounds yet."))


def fingerprint(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- where each sound came from
def _link_lines():
    f = folder() / LINKS
    return f.read_text(encoding="utf-8-sig", errors="replace").splitlines() if f.is_file() else []


def links():
    """{file name: the page link the user recorded}."""
    out = {}
    for line in _link_lines():
        name, bar, url = line.partition("|")
        if bar and not line.lstrip().startswith("#") and name.strip() and url.strip():
            out[name.strip()] = url.strip()
    return out


def set_link(which, url):
    """Record the page link the user gave for a sound."""
    path, url = find(which), str(url).strip()
    if not re.fullmatch(r"https?://[^\s|]+", url):
        raise UserError("A page link starts with https:// and has no spaces. Copy it from your browser's "
                        "address bar.")
    lines = _link_lines() or ["# Where each sound came from: file name | page link"]
    lines = [x for x in lines if x.partition("|")[0].strip() != path.name]
    (folder() / LINKS).write_text("\n".join(lines + [f"{path.name} | {url}"]) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- what the user sees
def seconds(path):
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                        str(path)], capture_output=True, text=True, **NO_WINDOW)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def steps():
    return ["To add sounds:",
            f"1. Open {PAGE} in your browser. You pick the sounds.",
            f"2. Download them and move the files into the {WHERE} folder of this editor. File types: "
            f"{' '.join(TYPES)}.",
            "3. Optional: record each sound's page link: sounds.py link NUMBER PAGE_LINK.",
            "No sounds? Effects can be rendered with No sound, if you choose that."]


def listing():
    have, known = files(), links()
    L = [f"Sounds folder: {folder()}"]
    if not have:
        L += ["No sounds there yet.", *steps()]
    for n, p in enumerate(have, 1):
        long = seconds(p)
        about = "length unknown" if long is None else f"{long:.1f} s"
        if long and long > MAX_PLAY:
            about += f" (at most the first {MAX_PLAY:g} s is used)"
        L.append(f"{n}. {p.name}, {about}, link: {known.get(p.name, 'not recorded')}")
    unused = other_files()
    if unused:
        L.append("Not used (not a sound file type): " + ", ".join(sorted(p.name for p in unused)))
    return L


def play(which):
    """Open one sound in the computer's own player."""
    path = find(which)
    open_file(path)
    return path


def open_file(path):
    if open_for_user(path):
        say(f"Playing {path.name} in your player. In the video it is turned down under your voice.")
    else:
        say(f"Open this file to hear it: {rel(path)}")


# ---------------------------------------------------------------- the checks before an ok and a render
def problems(rows):
    """One line for each effect whose chosen file cannot be used as chosen. rows: effects in time order."""
    out = []
    for n, r in enumerate(rows, 1):
        name = r.get("sound")
        if name in (None, NONE):
            continue
        path = folder() / name
        if not path.is_file():
            out.append(f"Row {n}: the sound {name} is not in {WHERE} any more.")
        elif fingerprint(path) != r.get("sound_md5"):
            out.append(f"Row {n}: the file {name} changed since you chose it.")
    return out


def require(rows):
    """Stop unless every effect has a sound the user chose (or No sound) and each chosen file is there."""
    bad = problems(rows)
    if bad:
        raise UserError(" ".join(bad) + " Put the file back, choose another sound, or choose No sound "
                        "(choose_effects.py sound ROW=none). No other sound is used in its place.")
    waiting = [str(n) for n, r in enumerate(rows, 1) if r.get("sound") is None]
    if waiting:
        raise UserError(f"Choose a sound for each effect, or No sound. Not chosen yet: row {', '.join(waiting)}.")


def describe(row):
    name = row.get("sound")
    if name is None:
        return "not chosen"
    if name == NONE:
        return "no sound"
    path = folder() / name
    if not path.is_file():
        return f"MISSING: {name}"
    return name if fingerprint(path) == row.get("sound_md5") else f"CHANGED: {name}"


# ---------------------------------------------------------------- the mix
def decode(path, limit=None):
    """The sound of a file as [samples][2] numbers, 48 kHz."""
    import numpy as np
    cmd = [tool("ffmpeg"), "-v", "error", *(["-t", str(limit)] if limit else []), "-i", str(path), "-map", "0:a:0",
           "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, **NO_WINDOW)
    if r.returncode != 0:
        raise UserError(f"I cannot read the sound in {Path(path).name}. Use another file, or choose No sound.")
    return np.frombuffer(r.stdout, dtype=np.float32).astype(np.float64).reshape(-1, 2)


def prepared(row):
    """(the part of the chosen file that this effect plays, at its own volume; True when it was cut short)."""
    import numpy as np
    path = folder() / row["sound"]
    data = decode(path, LOOK)
    level = np.abs(data).max(axis=1) if len(data) else np.zeros(0)
    if not len(level) or level.max() < 1e-3:                    # quieter than -60 dB
        raise UserError(f"{path.name} is silent in its first {LOOK} seconds. Use another file, or choose No sound.")
    first = int(np.argmax(level > max(level.max() * 10 ** (-45 / 20), 1e-4)))
    data = data[first:]
    n = int(round(min(MAX_PLAY, row["end"] - row["start"]) * RATE))
    cut = len(data) > n
    part = data[:n].copy()
    _fade(part, FADE_IN, FADE_OUT if cut else 0.01)
    return part, cut


def _fade(part, fade_in, fade_out):
    import numpy as np
    for seconds_, end in ((fade_in, False), (fade_out, True)):
        n = min(int(seconds_ * RATE), len(part) // 3)
        if n:
            ramp = np.linspace(0.0, 1.0, n)
            if end:
                part[-n:] *= ramp[::-1][:, None]
            else:
                part[:n] *= ramp[:, None]


def voice_db(sound):
    """How loud the speaker is, in dB. Only the parts with speech count, so pauses do not lower it.
    None when there is no voice to measure."""
    import numpy as np
    block = RATE // 20                                          # 50 ms
    n = len(sound) // block
    if not n:
        return None
    power = (sound[:n * block] ** 2).mean(axis=1).reshape(n, block).mean(axis=1)
    top = float(np.percentile(power, 95))
    if top < 1e-7:                                              # quieter than -70 dB
        return None
    return float(10 * np.log10(power[power >= top * 10 ** -2.5].mean()))      # within 25 dB of the loud parts


def _loudest_db(part):
    """The loudest 50 ms of a short sound, in dB."""
    import numpy as np
    power, block = (part ** 2).mean(axis=1), RATE // 20
    total = np.concatenate([[0.0], np.cumsum(power)])
    if len(power) <= block:
        return float(10 * np.log10(total[-1] / block + 1e-20))
    return float(10 * np.log10((total[block:] - total[:-block]).max() / block + 1e-20))


def _hold_down(voice, added, half=240):
    """For each sample, how much of the added sound fits: 1 everywhere, except smoothly less where the
    voice plus the sound would go over the ceiling (or over the voice itself, where that is higher)."""
    import numpy as np
    top = np.maximum(CEILING, np.abs(voice))
    room = np.where(np.abs(added) > 1e-9, (top - np.sign(added) * voice) / np.maximum(np.abs(added), 1e-9), 1.0)
    fits = np.clip(room.min(axis=1), 0.0, 1.0)
    if fits.min() >= 1.0:
        return fits
    from numpy.lib.stride_tricks import sliding_window_view
    width = 2 * half + 1
    low = sliding_window_view(np.pad(fits, half, mode="edge"), width).min(axis=1)
    return sliding_window_view(np.pad(low, half, mode="edge"), width).mean(axis=1)


def mix(voice_path, rows, wd):
    """(the sound file for the video, what was done for each effect). With No sound everywhere, the voice
    file itself is returned, untouched. Else a new file of the same length: the voice plus the sounds."""
    import numpy as np
    require(rows)
    report = [{"fx": r["fx"], "start": r["start"], "sound": r["sound"], "used": None, "cut": False,
               "held_down": False} for r in rows]
    if all(r["sound"] == NONE for r in rows):
        return Path(voice_path), report
    voice = decode(voice_path)
    spoken = voice_db(voice)
    out = voice.copy()
    for r, done in zip(rows, report):
        if r["sound"] == NONE:
            continue
        part, cut = prepared(r)
        a = int(round(r["start"] * RATE))
        part = part[:max(0, len(out) - a)]
        if not len(part):
            continue
        peak = float(np.abs(part).max()) or 1e-9
        if spoken is None:
            gain = 10 ** (SILENT_VOICE_DB / 20) / peak
        else:
            gain = min(10 ** ((spoken - UNDER_VOICE - _loudest_db(part)) / 20), 10 ** (PEAK_DB / 20) / peak)
        added = part * gain
        here = out[a:a + len(added)]
        fits = _hold_down(here, added)
        out[a:a + len(added)] = here + added * fits[:, None]
        done.update(used=round(len(added) / RATE, 3), cut=bool(cut), held_down=bool(fits.min() < 0.99))
    target = Path(wd) / "fx_audio.wav"
    with wave.open(str(target), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(np.round(out * 32768), -32768, 32767).astype("<i2").tobytes())
    return target, report


# ---------------------------------------------------------------- command line
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", nargs="?", default="list", choices=["list", "play", "link"])
    ap.add_argument("values", nargs="*", help="a sound's number or name, then the page link")
    a = ap.parse_args()
    if a.action == "play":
        if len(a.values) != 1:
            raise UserError("Say which sound to hear, like: sounds.py play 2")
        play(a.values[0])
    elif a.action == "link":
        if len(a.values) != 2:
            raise UserError("Give the sound and its page link, like: sounds.py link 2 https://...")
        path = set_link(a.values[0], a.values[1])
        say(f"Link recorded for {path.name}.", "", *listing())
    else:
        say(*listing())
    return 0


if __name__ == "__main__":
    entry(main)
