"""Shared helpers for every script. Stdlib only at import time.

Every path is found from this file's own location, so the folder can live anywhere
(and can later move into a plugin) without changes.
"""
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import traceback
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
# Tests point these somewhere else so they never touch the user's own settings or videos.
CONFIG = Path(os.environ.get("AYO_CONFIG_DIR") or ROOT / "config")
INPUT = Path(os.environ.get("AYO_INPUT_DIR") or ROOT / "input")
INPUT_RAW = INPUT / "raw"
INPUT_STYLE = INPUT / "style"
# The editor's main folder, where people sometimes drop a video (start.py moves it into input/raw).
MAIN = Path(os.environ.get("AYO_MAIN_DIR") or ROOT)
# Test mode (AYO_TEST=1): only test clips may be used, never the user's own videos.
TEST_MODE = bool(os.environ.get("AYO_TEST"))
OUTPUT = Path(os.environ.get("AYO_OUTPUT_DIR") or ROOT / "output")
WORK = Path(os.environ.get("AYO_WORK_DIR") or ROOT / "work")
FONTS = ROOT / "assets" / "fonts"

FPS = 30
W, H = 1080, 1920
SR = 16000          # analysis sample rate
HOP = 160           # 10 ms at 16 kHz
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".3gp", ".mts", ".m2ts", ".wmv"}
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mm", "mmm"}
TESTED_PY = ((3, 11), (3, 13))


# On Windows, start FFmpeg and other console programs with no window (no black window flashing).
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}     # CREATE_NO_WINDOW


class UserError(Exception):
    """A problem the user can fix. The message is plain English and shown as is."""


# ---------------------------------------------------------------- output
def say(*lines):
    for line in lines:
        print(line, flush=True)


def entry(main):
    """Run main() and turn every error into a short, plain message (full details go to a log)."""
    try:
        rc = main()
        sys.exit(rc or 0)
    except UserError as e:
        say(f"Problem: {e}")
        sys.exit(2)
    except KeyboardInterrupt:
        say("Stopped.")
        sys.exit(130)
    except SystemExit:
        raise
    except Exception:
        WORK.mkdir(exist_ok=True)
        log = WORK / "logs" / f"crash-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        say("Problem: something unexpected went wrong inside the script.",
            f"Details were saved to {rel(log)}. Please attach that file if you report a bug.")
        sys.exit(3)


def rel(p):
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def filter_path(p):
    """A file path for inside an FFmpeg filter (like subtitles=). Inside this folder it is short and
    relative; elsewhere (a test folder) the drive colon is escaped, or FFmpeg reads it as a separator."""
    r = rel(p)
    if not Path(r).is_absolute():
        return r
    s = Path(p).resolve().as_posix().replace(":", "\\:").replace("'", "\\'")
    return f"'{s}'"


def fmt_t(s):
    s = max(0.0, float(s))
    return f"{int(s // 60)}:{s % 60:04.1f}"


# ---------------------------------------------------------------- json
def patiently(fn, tries=50, pause=0.1):
    """Windows refuses a file for a moment while another script writes or reads it (the render's
    progress file). Wait and try again, for about 5 seconds."""
    for left in range(tries - 1, -1, -1):
        try:
            return fn()
        except PermissionError:
            if not left:
                raise
            time.sleep(pause)


def load_json(path, default=None):
    def read():
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    try:
        return patiently(read)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as e:
        raise UserError(f"The file {rel(path)} is damaged ({e.msg} on line {e.lineno}). "
                        "Fix it, or delete it to go back to the defaults.")


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    patiently(lambda: os.replace(tmp, path))


# ---------------------------------------------------------------- settings
DEFAULT_STYLE = {
    "first_run_done": False,
    "speed": 1.0,
    "pauses": "balanced",
    "pause_presets": {"relaxed": {"limit": 0.60, "gap": 0.30},
                      "balanced": {"limit": 0.35, "gap": 0.15},
                      "tight": {"limit": 0.20, "gap": 0.12}},
    "start_pad": 0.05,
    "end_pad": 0.30,
    "fillers": "cut",
    "retakes": "ask",
    "loudness": "leave",
    "draft_first": False,
    "reference": "skip",
    "accuracy": "auto",
    "fit": "fill",
    # Neutral captions: plain white with a dark outline, no highlight colour unless the user gives one.
    "captions": {"mode": "on", "position": "lower", "size": "medium", "words_per_card": 3,
                 "font": "Poppins", "font_file": "assets/fonts/Poppins-Bold.ttf", "uppercase": False,
                 "text_colour": "#FFFFFF", "highlight_colour": None, "outline_colour": "#000000",
                 "box_colour": "#000000",
                 "positions": {"bottom": 0.76, "lower": 0.66, "middle": 0.50, "upper": 0.22},
                 "sizes": {"small": 96, "medium": 118, "large": 140}},
    "storyboard": False,
    "brand_colour": None,          # only the user's own choice (choices.py brand), never a default colour
    "effects": [],
    "learned_from": None,
    "reference_checked": None,
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


STYLE_FILE, STYLE_DEFAULT = CONFIG / "style.json", CONFIG / "style.default.json"
WORDS_FILE, WORDS_DEFAULT = CONFIG / "words.txt", CONFIG / "words.default.txt"


def load_style(path=None):
    """The user's own config/style.json, or the shipped defaults when it does not exist yet."""
    path = Path(path) if path else STYLE_FILE
    data = load_json(path) if path.exists() else load_json(STYLE_DEFAULT, {})
    style = _merge(DEFAULT_STYLE, data or {})
    if style["captions"].get("mode") in ("plain", "colour"):          # older settings files
        style["captions"]["mode"] = "on"
    # The numbers behind the choices (pause presets, caption positions and sizes) are the editor's,
    # not the user's: they always come from the shipped defaults, so a fix reaches every user.
    base = _merge(DEFAULT_STYLE, load_json(STYLE_DEFAULT, {}) or {})
    style["pause_presets"] = base["pause_presets"]
    style["captions"]["positions"] = base["captions"]["positions"]
    style["captions"]["sizes"] = base["captions"]["sizes"]
    return style


def save_style(style, path=None):
    """Save only the user's choices (not the engine numbers, see load_style)."""
    mine = json.loads(json.dumps(style))
    mine.pop("pause_presets", None)
    mine.get("captions", {}).pop("positions", None)
    mine.get("captions", {}).pop("sizes", None)
    save_json(Path(path) if path else STYLE_FILE, mine)


def pause_rule(style):
    p = style["pause_presets"].get(style["pauses"]) or style["pause_presets"]["balanced"]
    return float(p["limit"]), float(p["gap"])


def load_words():
    """config/words.txt -> {"protect": [...], "names": [...], "fix": {wrong_lower: right}}"""
    out = {"protect": [], "names": [], "fix": {}}
    path = WORDS_FILE if WORDS_FILE.exists() else WORDS_DEFAULT
    if not path.exists():
        return out
    section = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[(\w+)\]", line)
        if m:
            section = m.group(1).lower()
            continue
        if section == "protect":
            out["protect"].append(line.lower())
        elif section == "names":
            out["names"].append(line)
        elif section == "fix" and "=" in line:
            a, b = line.split("=", 1)
            if a.strip() and b.strip():
                out["fix"][a.strip().lower()] = b.strip()
    return out


def add_to_words(section, lines):
    """Add lines to a section of the user's config/words.txt (made from the default on first use)."""
    if not WORDS_FILE.exists():
        WORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
        WORDS_FILE.write_text(WORDS_DEFAULT.read_text(encoding="utf-8-sig") if WORDS_DEFAULT.exists()
                              else f"[{section}]\n", encoding="utf-8")
    text = WORDS_FILE.read_text(encoding="utf-8-sig")
    have = {l.strip().lower() for l in text.splitlines()}
    new = []
    for l in lines:
        if l.strip() and l.strip().lower() not in have:
            have.add(l.strip().lower())
            new.append(l.strip())
    if not new:
        return []
    rows = text.splitlines()
    head = next((k for k, r in enumerate(rows) if r.strip().lower() == f"[{section}]"), None)
    if head is None:
        out = rows + ["", f"[{section}]"] + new
    else:
        j = head + 1                  # keep the comment lines under the header first
        while j < len(rows) and rows[j].strip().startswith("#"):
            j += 1
        out = rows[:j] + new + rows[j:]
    WORDS_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    return new


def norm(word):
    """Comparison key for a word: lower case, letters, digits, ' and % only."""
    return re.sub(r"[^a-z0-9%']", "", word.lower().replace("\u2019", "'"))


# ---------------------------------------------------------------- clips and work folders
def is_test_clip(path):
    """A clip tests may use: tests/sample.mp4, or a file inside the test's own folders (never the real ones)."""
    p = Path(path).resolve()
    if p == (ROOT / "tests" / "sample.mp4").resolve():
        return True
    for d, real in ((INPUT, ROOT / "input"), (OUTPUT, ROOT / "output"), (WORK, ROOT / "work"), (MAIN, ROOT)):
        d = d.resolve()
        if d != real.resolve() and (p == d or d in p.parents):
            return True
    outside = os.environ.get("AYO_TEST_OUTSIDE_DIR")      # a test's made-up clips from outside this folder
    return bool(outside) and Path(outside).resolve() in p.parents


def guard_clip(path):
    """In test mode, stop before touching a real clip."""
    if TEST_MODE and not is_test_clip(path):
        raise UserError(f"Test mode: {Path(path).name} is a real clip, not a test clip. "
                        "Tests never use real clips, so I stopped. Nothing was read or changed.")
    return path


def video_files(folder):
    """The videos in a folder, newest first (in test mode, stops if one is a real clip)."""
    clips = sorted((p for p in Path(folder).glob("*") if p.suffix.lower() in VIDEO_EXT),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for p in clips:
        guard_clip(p)
    return clips


def find_clip(arg=None, folder=INPUT_RAW, what="video"):
    if arg:
        p = Path(arg)
        tries = [p] if p.is_absolute() else [Path.cwd() / p, MAIN / p, folder / p]
        # a bare name with no extension ("my-clip") is fine too
        tries += [t.with_name(t.name + e) for t in tries if not t.suffix for e in sorted(VIDEO_EXT)]
        for t in tries:
            if t.is_file():
                return guard_clip(t.resolve())
        raise UserError(f"I cannot find the file {arg} in {rel(folder)}. Check the name and try again.")
    if folder == INPUT_RAW:
        # the clip start.py is working on, so every later script edits the same video
        cur = Path((load_json(WORK / "current.json") or {}).get("clip") or "")
        if cur.name and cur.is_file():
            return guard_clip(cur)
    clips = video_files(folder)
    if not clips:
        raise UserError(f"No {what} found in {rel(folder)}. Put your {what} file in that folder, then try again.")
    return clips[0]


NAME_MAX, CODE_LEN = 40, 6


def slug(name, file_name=None):
    """A name safe for folders and output files. A name that needs no change and is 40 characters or
    fewer stays as it is. A changed or shortened one gets "-" and a 6-character code made from the
    full original file name, so similar names do not clash. Same file name, same code, every run."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")
    if s and s == name and len(s) <= NAME_MAX:
        return s                                       # so a name made here stays the same if made again
    code = hashlib.md5((file_name or name).encode("utf-8", "surrogatepass")).hexdigest()[:CODE_LEN]
    return f"{(s or 'clip')[:NAME_MAX - CODE_LEN - 1].rstrip('-')}-{code}"


def clip_name(clip):
    """The one name every script uses for a clip's work folder and output files."""
    p = Path(clip)
    return slug(p.stem, p.name)


def output_video(clip, kind="edited"):
    """output/<name>-edited.mp4 (the finished video) or output/<name>-draft.mp4."""
    return OUTPUT / f"{clip_name(clip)}-{kind}.mp4"


def work_dir(clip):
    d = WORK / clip_name(clip)
    (d / "logs").mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- tools
def doctor_info():
    return load_json(WORK / "doctor.json", {}) or {}


def tool(name):
    """Full path of ffmpeg / ffprobe. Saved paths first (a fresh install may not be on PATH yet)."""
    saved = doctor_info().get("tools", {}).get(name)
    if saved and Path(saved).exists():
        return saved
    found = shutil.which(name)
    if found:
        return found
    for cand in _known_tool_paths(name):
        if cand.exists():
            return str(cand)
    raise UserError(f"{name} is not installed (or this window cannot see it yet). "
                    "Say \"set me up\" to install it. If you just installed it, close Claude and open it again.")


def _known_tool_paths(name):
    exe = name + (".exe" if os.name == "nt" else "")
    paths = []
    if os.name == "nt":
        la = Path(os.environ.get("LOCALAPPDATA", ""))
        paths += [la / "Microsoft" / "WinGet" / "Links" / exe]
        pk = la / "Microsoft" / "WinGet" / "Packages"
        if pk.exists():
            paths += sorted(pk.glob(f"Gyan.FFmpeg*/*/bin/{exe}"), reverse=True)
        paths += [Path("C:/ffmpeg/bin") / exe, la / "Programs" / "ffmpeg" / "bin" / exe]
    else:
        paths += [Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe]
    return paths


def ffmpeg_version():
    out = subprocess.run([tool("ffmpeg"), "-hide_banner", "-version"], capture_output=True, text=True, **NO_WINDOW).stdout
    m = re.search(r"version\s+n?(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (7, 0)


def has_filter(name):
    out = subprocess.run([tool("ffmpeg"), "-hide_banner", "-filters"], capture_output=True, text=True, **NO_WINDOW).stdout
    return re.search(rf"^\s*\S+\s+{re.escape(name)}\s", out, re.M) is not None


def filter_script_args(path):
    """Pass a filter graph from a file (avoids every quoting problem on Windows)."""
    p = rel(path)
    return ["-/filter_complex", p] if ffmpeg_version() >= (7, 0) else ["-filter_complex_script", p]


FFMPEG_HINTS = [
    (r"No space left on device", "The disk is full. Free some space and try again."),
    (r"Permission denied", "A file is locked. Close any video player showing it, then try again."),
    (r"Invalid data found when processing input|moov atom not found", "The video file looks damaged or unfinished. Try copying it again."),
    (r"does not contain any stream|Output file .* does not contain", "The video has no picture or no sound that FFmpeg can read."),
    (r"Unknown encoder|Encoder not found", "This FFmpeg is missing a needed part. Say \"set me up\" to reinstall it."),
    (r"No such filter: '(\w+)'", "This FFmpeg is missing the {0} feature. Say \"set me up\" to reinstall it."),
    (r"No such file or directory", "A file it needed was missing."),
    (r"Cannot allocate memory|out of memory", "The computer ran out of memory. Close other apps (like Chrome) and try again."),
]


def plain_reason(text):
    for pat, msg in FFMPEG_HINTS:
        m = re.search(pat, text or "", re.I)
        if m:
            return msg.format(*m.groups())
    return "FFmpeg stopped with an error."


def run(cmd, log=None, what="FFmpeg", cwd=ROOT, check=True):
    """Run a command with an argument list (never a shell string). Full output goes to the log."""
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=cwd, **NO_WINDOW)
    if log:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write("$ " + " ".join(str(c) for c in cmd) + "\n" + (r.stdout or "") + (r.stderr or "") +
                    f"\n[exit code {r.returncode}]\n\n")
    if check and r.returncode != 0:
        where = f" Full log: {rel(log)}" if log else ""
        raise UserError(f"{what} failed. {plain_reason(r.stderr)}{where}")
    return r


def probe(path):
    r = run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            what="Reading the video")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise UserError(f"{Path(path).name} has no picture that FFmpeg can read.")
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
    if not rot and v.get("tags", {}).get("rotate"):
        rot = int(v["tags"]["rotate"])
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    if abs(rot) % 180 == 90:
        w, h = h, w

    def rate(s):
        try:
            n, dd = s.split("/")
            return float(n) / float(dd) if float(dd) else 0.0
        except Exception:
            return 0.0
    r_fps, a_fps = rate(v.get("r_frame_rate", "0/1")), rate(v.get("avg_frame_rate", "0/1"))
    trc = (v.get("color_transfer") or "").lower()
    pix = v.get("pix_fmt") or ""
    dur = float(d.get("format", {}).get("duration") or v.get("duration") or 0)
    return {
        "duration": dur, "width": w, "height": h, "rotation": rot,
        "fps": round(a_fps or r_fps, 3), "vfr": bool(r_fps and a_fps and abs(r_fps - a_fps) / r_fps > 0.01),
        "hdr": trc in ("smpte2084", "arib-std-b67"), "ten_bit": "10" in pix or "12" in pix,
        "pix_fmt": pix, "has_audio": a is not None,
        "audio_duration": float(a.get("duration") or 0) if a else 0.0,
        "video_duration": float(v.get("duration") or 0),
        "codec": v.get("codec_name"),
    }


def clip_warnings(info):
    warn = []
    if info["duration"] > 180:
        warn.append(f"This clip is {fmt_t(info['duration'])} long. Over 3 minutes takes a long time on a laptop. "
                    "Short clips (under 2 minutes) work best.")
    if info["hdr"]:
        warn.append("This clip is HDR (common on iPhones). It will be converted to normal colour.")
    if not info["has_audio"]:
        warn.append("This clip has no sound, so there is nothing to cut or caption.")
    return warn


# ---------------------------------------------------------------- audio
def extract_wav(src, out, log=None, sr=SR, stream="0:a:0"):
    out = Path(out)
    if out.exists() and out.stat().st_mtime >= Path(src).stat().st_mtime:
        return out
    tmp = out.with_suffix(".part.wav")
    run([tool("ffmpeg"), "-v", "error", "-y", "-i", str(src), "-map", stream, "-vn", "-ac", "1", "-ar", str(sr),
         "-c:a", "pcm_s16le", str(tmp)], log=log, what="Reading the sound")
    os.replace(tmp, out)
    return out


def read_wav(path):
    import numpy as np
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise UserError("Unexpected audio format.")
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
        return data, w.getframerate()


def db_profile(samples, hop=HOP):
    """Loudness in dB for every 10 ms block."""
    import numpy as np
    a = samples.astype(np.float64) / 32768.0
    n = len(a) // hop
    if n == 0:
        return np.array([-120.0])
    blocks = a[: n * hop].reshape(n, hop)
    return 20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)) + 1e-6)


def high_profile(samples, hop=HOP, sr=SR, hz=2000):
    """Loudness in dB of the high sounds only (above hz) for every 10 ms block. A fan, hum or generator
    is mostly low sound, so a soft "s", "f" or "h" at the edge of a word shows here when it is lost
    under the room in the full loudness (db_profile)."""
    import numpy as np
    a = samples.astype(np.float64) / 32768.0
    n = len(a) // hop
    if n == 0:
        return np.array([-120.0])
    out = np.empty(n)
    lo = int(round(hz * hop / sr))
    for k in range(0, n, 20000):                          # in pieces, so a long video needs little memory
        blocks = a[k * hop:min(n, k + 20000) * hop].reshape(-1, hop)
        power = (np.abs(np.fft.rfft(blocks, axis=1)[:, lo:]) ** 2).sum(axis=1) * 2 / hop ** 2
        out[k:k + len(blocks)] = 10 * np.log10(power + 1e-12)
    return out


def high_tail(hi):
    """How loud the high sounds must be, over the room's own high sounds, to count as part of a word.
    Never under -70 dB: quieter than that is not heard (a hum with no high sounds of its own)."""
    import numpy as np
    return round(max(float(np.percentile(hi, 10)) + 6, -70.0), 1)


def sound_levels(db):
    """The levels that separate the voice from the room, from a loudness profile (db_profile).
    floor: the room (10th percentile). speech: the voice (95th percentile).
    threshold: above it is sound that may be speech. It sits up to 10 dB over the room, or halfway
    when the voice is close to the room, and never more than 35 dB under the voice (so a noise gate's
    faint flicker, far under the voice, does not count). loud: clearly the voice.
    noisy: the voice is less than 25 dB over the room."""
    import numpy as np
    floor = float(np.percentile(db, 10))
    voice = float(np.percentile(db, 95))
    gap = voice - floor
    th = max(floor + min(10.0, gap / 2), voice - 35, -85.0)
    loud = th + min(15.0, max(3.0, (voice - th) / 2))
    return {"floor": round(floor, 1), "threshold": round(th, 1), "loud": round(loud, 1),
            "speech": round(voice, 1), "noisy": gap < 25,
            # a word's soft edges are followed down to this. In a noisy room they cannot be told from
            # the noise, so they are not followed there (the transcript times keep the words instead).
            "tail": round(th - 2 if gap < 25 else max(floor + 4, th - 12), 1)}


def finished_levels(cuts, db):
    """The levels of a finished sound. Its pauses are mostly cut, so its own quietest part is not the
    room any more: the raw clip's levels (saved in the cut plan) are moved by as much as the voice got
    louder or quieter (with "Even it out", for example)."""
    import numpy as np
    shift = float(np.percentile(db, 95)) - cuts["speech"]
    th = cuts["threshold"]
    out = {k: round(cuts[k] + shift, 1) for k in ("floor", "threshold", "loud", "speech")}
    noisy = cuts.get("noisy", False)
    out["tail"] = round(cuts.get("tail", th - 2 if noisy else max(cuts["floor"] + 4, th - 12)) + shift, 1)
    out["noisy"] = cuts.get("noisy", False)
    return out


def audio_key(samples, *extra):
    h = hashlib.md5(samples.tobytes())
    for e in extra:
        h.update(repr(e).encode())
    return h.hexdigest()


# ---------------------------------------------------------------- memory
def ram_gb():
    """(total, available) RAM in GB."""
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2**30, m.ullAvailPhys / 2**30
        if sys.platform == "darwin":
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
            page = int(re.search(r"page size of (\d+)", vm).group(1))
            free = sum(int(re.search(rf"{k}:\s+(\d+)", vm).group(1)) for k in ("Pages free", "Pages inactive", "Pages speculative"))
            return total / 2**30, free * page / 2**30
        with open("/proc/meminfo") as f:
            info = {l.split(":")[0]: int(l.split()[1]) for l in f}
        return info["MemTotal"] / 2**20, info.get("MemAvailable", info["MemFree"]) / 2**20
    except Exception:
        return 0.0, 0.0


def peak_ram_mb():
    """Peak memory this process has used, in MB."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            gpmi = ctypes.windll.psapi.GetProcessMemoryInfo
            gpmi.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            gpmi(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return c.PeakWorkingSetSize / 2**20
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / 2**20 if sys.platform == "darwin" else r / 1024
    except Exception:
        return 0.0


# ---------------------------------------------------------------- whisper models
MODELS = {  # download size in MB (int8 CTranslate2 conversions)
    "tiny": 75, "base": 145, "small": 484,
}
# Measured peak RAM of a whole transcribe.py run (Windows 11, 8 GB laptop, int8, CPU, 2026-11-20):
# base 323 MB, small 699 MB. "auto" picks by the computer's TOTAL memory and the accuracy setting
# only: small at 6 GB or more. How busy memory is at that moment never changes the model (the same
# computer always gets the same model). Busy memory only gives a warning.
SMALL_MIN_RAM_GB = 6.0
BUSY_FREE_GB = 1.0


def model_cache_dir():
    if os.environ.get("AYO_MODEL_DIR"):
        return Path(os.environ["AYO_MODEL_DIR"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ayo-on-code-editor" / "models"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ayo-on-code-editor" / "models"
    return Path.home() / ".cache" / "ayo-on-code-editor" / "models"


MEMORY_BUSY_NOTE = ("Your computer's memory was busy, so listening may have been slow. "
                    "Close other apps (like Chrome) before you start next time.")


def model_choice(style=None):
    """(model name, a plain note for the user or None). Never depends on free memory."""
    total, free = ram_gb()
    note = MEMORY_BUSY_NOTE if free and free < BUSY_FREE_GB else None
    if os.environ.get("AYO_MODEL"):
        return os.environ["AYO_MODEL"], note
    acc = (style or load_style()).get("accuracy", "auto")
    if acc == "fast":
        return "base", note
    if acc == "better":
        return "small", note
    if total and total < SMALL_MIN_RAM_GB:
        return "base", note
    return "small", note


def choose_model(style=None):
    return model_choice(style)[0]


def model_status(name):
    """Where the model is, or None if it still needs downloading."""
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        return None
    for root in (None, str(model_cache_dir())):
        try:
            return download_model(name, local_files_only=True, cache_dir=root)
        except Exception:
            continue
    return None


def load_model(name):
    path = model_status(name)
    if not path:
        raise UserError(f"The speech model \"{name}\" is not downloaded yet (about {MODELS.get(name, '?')} MB). "
                        "Say \"set me up\" to download it.")
    from faster_whisper import WhisperModel
    threads = max(1, min(8, (os.cpu_count() or 4) - 1))
    return WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=threads)


def whisper_hint(words_cfg, extra_names=()):
    names = list(dict.fromkeys(list(words_cfg["names"]) + list(extra_names)))
    prompt = "Um, uh, so. " + (", ".join(names) + "." if names else "")
    hot = " ".join(names) if names else None
    return prompt.strip(), hot


def silence_points(db, below, min_len=15):
    """Middle of each quiet stretch (at least min_len x 10 ms below `below` dB), in seconds."""
    pts, i, n = [], 0, len(db)
    while i < n:
        if db[i] <= below:
            j = i
            while j < n and db[j] <= below:
                j += 1
            if j - i >= min_len:
                pts.append((i + j) / 200)
            i = j
        else:
            i += 1
    return pts


def chunk_edges(db, below, total, min_chunk=3.0, max_chunk=24.0):
    """Split points in the middle of silences, so each chunk is short (Whisper times stay accurate)."""
    import numpy as np
    pts = silence_points(db, below)
    edges, last = [0.0], 0.0
    for p in pts:
        if p - last >= min_chunk and total - p >= 1.0:
            edges.append(p)
            last = p
    # no silence for too long: split at the quietest moment
    out = [edges[0]]
    for b in edges[1:] + [total]:
        while b - out[-1] > max_chunk:
            lo, hi = int((out[-1] + max_chunk * 0.6) * 100), int((out[-1] + max_chunk) * 100)
            seg = db[lo:hi]
            out.append((lo + int(np.argmin(seg))) / 100 if len(seg) else out[-1] + max_chunk)
        if b < total:
            out.append(b)
    out.append(total)
    return out


GHOST_P = 0.2        # a word with less confidence than this, and no voice under it, is likely invented


def transcribe_samples(model, samples, db, prompt, hotwords, below, log=None, beam=5, keep_ghosts=False):
    """Chunked word-level transcription in English. Returns [{text, start, end, p}] in the samples' time.

    With a name list as a hint, the model writes those names over silence and noise (measured on made-up
    names). So only the voiced part of each chunk is sent: a chunk with no sound over `below` is not
    sent at all, and silence around the voice is left out. A word with almost no sound over `below` under it
    AND a confidence under GHOST_P is likely invented: it gets "ghost": True (kept with keep_ghosts,
    so the user can see it and put it back; else left out)."""
    import numpy as np
    total = len(samples) / SR
    edges = chunk_edges(db, below, total)
    lead = np.zeros(int(0.2 * SR), dtype=np.float32)
    words, sent = [], 0

    def voiced(a, b, over=6):
        """The 10 ms steps between a and b clearly over the room (a blip of noise is not)."""
        i, j = max(0, int(a * 100)), min(len(db), int(b * 100) + 1)
        return np.where(db[i:j] > below + over)[0] + i

    for a, b in zip(edges, edges[1:]):
        if b - a < 0.15:
            continue
        on = voiced(a, b)
        if len(on) < 5:                              # under 50 ms of sound: nothing to hear
            continue
        a, b = max(a, on[0] / 100 - 0.3), min(b, (on[-1] + 1) / 100 + 0.3)
        piece = samples[int(a * SR): int(b * SR)].astype(np.float32) / 32768.0
        audio = np.concatenate([lead, piece])
        sent += 1
        segs, _ = model.transcribe(audio, language="en", task="transcribe", word_timestamps=True, beam_size=beam,
                                   vad_filter=False, condition_on_previous_text=False,
                                   initial_prompt=prompt or None, hotwords=hotwords or None)
        for s in segs:
            for w in s.words or []:
                t = w.word.strip()
                if not t:
                    continue
                st = max(a, a + w.start - 0.2)
                en = max(st + 0.02, a + w.end - 0.2)
                word = {"text": t, "start": round(st, 3), "end": round(min(en, b), 3), "p": round(float(w.probability), 3)}
                span = word["end"] - word["start"] + 0.2
                if word["p"] < GHOST_P and len(voiced(word["start"] - 0.1, word["end"] + 0.1)) < 0.2 * span * 100:
                    word["ghost"] = True
                words.append(word)
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"transcribed {sent} of {len(edges) - 1} chunks, {len(words)} words, "
                    f"{sum(1 for w in words if w.get('ghost'))} likely invented\n")
    return words if keep_ghosts else [w for w in words if not w.get("ghost")]


# ---------------------------------------------------------------- show a picture to the user
def open_for_user(path):
    """Open a file in the computer's default app (photo viewer, video player). Returns True if it was opened.
    Tests and CI set AYO_NO_OPEN=1 so nothing pops up there."""
    if os.environ.get("AYO_NO_OPEN") or os.environ.get("CI"):
        return False
    path = Path(path)
    path = (path if path.is_absolute() else ROOT / path).resolve()   # Windows needs a full path with \
    if not path.exists():
        return False
    try:
        if os.name == "nt":
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- keep the computer awake
@contextlib.contextmanager
def keep_awake():
    proc = None
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED
        elif sys.platform == "darwin" and shutil.which("caffeinate"):
            proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    except Exception:
        pass
    try:
        yield
    finally:
        try:
            if os.name == "nt":
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            elif proc:
                proc.terminate()
        except Exception:
            pass


# ---------------------------------------------------------------- run inside the project's own Python
def venv_python():
    p = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return p if p.exists() else None


MOVED_MSG = ("This folder was moved or renamed after setup, so its private Python folder (.venv) no longer "
             "works. Say \"set me up\" once to fix it.")


def venv_moved():
    """True when setup ran in a different place (a .venv cannot be moved)."""
    mark = ROOT / ".venv" / "ayo-root.txt"
    try:
        return Path(mark.read_text(encoding="utf-8").strip()).resolve() != ROOT.resolve()
    except OSError:
        return False


def need(*modules):
    """If this Python lacks the packages, re-run the script with the project's .venv Python."""
    import importlib.util
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if not missing:
        return
    vp = venv_python()
    if vp and venv_moved():
        raise UserError(MOVED_MSG)
    if vp and Path(sys.executable).resolve() != vp.resolve() and not os.environ.get("AYO_IN_VENV"):
        env = dict(os.environ, AYO_IN_VENV="1")
        sys.exit(subprocess.run([str(vp), *sys.argv], env=env).returncode)
    raise UserError("The editor's Python parts are not installed yet. Say \"set me up\" to install them.")


def is_tested_python():
    v = sys.version_info[:2]
    return TESTED_PY[0] <= v <= TESTED_PY[1]


def os_name():
    if os.name == "nt":
        return "Windows"
    return "Mac" if sys.platform == "darwin" else platform.system()
