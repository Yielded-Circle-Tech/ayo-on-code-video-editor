"""Health check. Plain English, one fix per problem.

Usage:
  python scripts/doctor.py                       check everything, write work/doctor.json
  python scripts/doctor.py --ffmpeg PATH --python PATH   (the bootstrap passes full paths it found)
  python scripts/doctor.py --download-model      download the speech model (after the user said yes)

Normally started by scripts/doctor.ps1 (Windows) or scripts/doctor.sh (Mac).
Stdlib only, so it runs even before anything is installed.
"""
import argparse
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from common import (MODELS, NO_WINDOW, ROOT, TESTED_PY, WORK, choose_model, entry, model_cache_dir, model_status, os_name,
                    ram_gb, save_json, say, venv_python, venv_moved, MOVED_MSG, _known_tool_paths)

PY_MB, FFMPEG_MB = {"Windows": 25, "Mac": 60}, {"Windows": 100, "Mac": 200}
PACKAGES_MB = 80
EFFECTS_SIZE = "about 50 MB to download, about 130 MB on disk"
PY_RANGE = f"{TESTED_PY[0][0]}.{TESTED_PY[0][1]} to {TESTED_PY[1][0]}.{TESTED_PY[1][1]}"


def pinned():
    pins = {}
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"([A-Za-z0-9_.-]+)==([\w.]+)", line.strip())
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


def package_report(py):
    code = ("import json,importlib.metadata as m\n"
            "out={}\n"
            "for p in ['faster-whisper','ctranslate2','numpy','av','onnxruntime','tokenizers','huggingface-hub','opencv-python-headless','opencv-python','pillow']:\n"
            "    try: out[p]=m.version(p)\n"
            "    except Exception: out[p]=None\n"
            "print(json.dumps(out))")
    try:
        r = subprocess.run([str(py), "-c", code], capture_output=True, text=True, timeout=60, **NO_WINDOW)
        import json
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {}


def find_ffmpeg(given):
    for cand in [given, shutil.which("ffmpeg"), *map(str, _known_tool_paths("ffmpeg"))]:
        if cand and Path(cand).exists():
            return str(Path(cand).resolve())
    return None


def ffmpeg_report(ff):
    out = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True, text=True, **NO_WINDOW).stdout
    m = re.search(r"version\s+n?(\d+)\.(\d+)", out)
    filt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, **NO_WINDOW).stdout
    has = lambda f: re.search(rf"^\s*\S+\s+{f}\s", filt, re.M) is not None
    return {"version": f"{m.group(1)}.{m.group(2)}" if m else "unknown",
            "major": int(m.group(1)) if m else 0,
            "captions": has("subtitles"), "rubberband": has("rubberband"), "hdr": has("zscale") and has("tonemap"),
            "libx264": "libx264" in subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True, **NO_WINDOW).stdout}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg")
    ap.add_argument("--python")
    ap.add_argument("--download-model", nargs="?", const="auto")
    ap.add_argument("--after-install", action="store_true", help="the check that ends an install: not ready is an error")
    a = ap.parse_args()

    if a.download_model:
        return download(a.download_model)

    problems, warnings = [], []
    osn = os_name()
    machine = platform.machine().lower()
    bits = struct.calcsize("P") * 8
    info = {"os": osn, "machine": machine}

    # ---- computer
    if osn == "Windows":
        build = sys.getwindowsversion().build
        info["windows_build"] = build
        if build < 10240:
            problems.append(("This Windows is too old.", "The editor needs Windows 10 or 11."))
        if machine in ("arm64", "aarch64"):
            problems.append(("This Python is for ARM Windows, and the speech part has no ARM version yet.",
                             "Install the normal 64-bit (x64) Python 3.11 from python.org. It runs fine on ARM laptops."))
    elif osn == "Mac":
        ver = tuple(int(x) for x in (platform.mac_ver()[0] or "0").split(".")[:2] if x.isdigit())
        arm = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True, **NO_WINDOW).stdout.strip() == "1"
        if not arm:
            problems.append(("This is an Intel Mac. Version 1 of the editor needs an Apple Silicon Mac (M1 or newer).",
                             "Use an M1 (or newer) Mac, or a Windows 10/11 laptop."))
        elif machine == "x86_64":
            problems.append(("This Python runs in Intel mode (Rosetta).", "Install Python 3.11 for Apple Silicon (Homebrew or python.org)."))
        if ver and ver < (11, 0):
            problems.append(("This macOS is too old.", "The editor needs macOS 11 (Big Sur) or newer."))
    else:
        warnings.append("This computer is not Windows or Mac. It may work, but it is not tested.")

    # ---- python
    v = sys.version_info[:2]
    info["python"] = a.python or sys.executable
    info["python_version"] = f"{v[0]}.{v[1]}"
    if bits != 64:
        problems.append(("This Python is 32-bit.", "Install the 64-bit Python 3.11."))
    if not (TESTED_PY[0] <= v <= TESTED_PY[1]):
        problems.append((f"Python {v[0]}.{v[1]} is not tested with the editor.",
                         f"Install Python 3.11 (tested: {PY_RANGE}). Setup can install it."))

    # ---- ffmpeg
    ff = find_ffmpeg(a.ffmpeg)
    tools = {}
    if not ff:
        problems.append(("FFmpeg (the video tool) is not installed, or this window cannot see it yet.",
                         "Setup installs it. If you just installed it, close Claude and open it again."))
    else:
        fp = Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
        tools = {"ffmpeg": ff, "ffprobe": str(fp) if fp.exists() else (shutil.which("ffprobe") or "")}
        rep = ffmpeg_report(ff)
        info["ffmpeg"] = rep
        if rep["major"] and rep["major"] < 6:
            problems.append((f"FFmpeg {rep['version']} is too old.", "Setup installs a new FFmpeg."))
        if not rep["captions"] or not rep["libx264"]:
            problems.append(("This FFmpeg is missing parts the editor needs (captions or H.264).",
                             "Setup installs the full FFmpeg."))
        if not rep["rubberband"]:
            warnings.append("FFmpeg has no rubberband. Speed changes will still work, slightly less smooth.")
        if not rep["hdr"]:
            warnings.append("FFmpeg cannot convert HDR (iPhone) colour. Those clips may look washed out.")
        if not tools["ffprobe"]:
            problems.append(("ffprobe (part of FFmpeg) is missing.", "Setup installs FFmpeg again."))

    # ---- python packages (in the project's own .venv if it exists)
    vp = venv_python()
    if vp and venv_moved():
        problems.append((MOVED_MSG.split(", so")[0] + ".", "Setup rebuilds the .venv folder here, once."))
        vp = None
    elif not vp and not os.environ.get("CI"):
        # Every script runs with the .venv's Python, so a Python elsewhere with the parts is not enough.
        problems.append(("The editor's private Python folder (.venv) is not made yet.",
                         "Setup makes it here and installs the Python parts (about 80 MB)."))
    pkg_py = vp or Path(a.python or sys.executable)
    pk = package_report(pkg_py)
    info["packages_in"] = str(pkg_py)
    info["packages"] = pk
    if not pk.get("faster-whisper") or not pk.get("numpy"):
        problems.append(("The speech-to-text part (faster-whisper) is not installed.", "Setup installs it."))
    else:
        wrong = [f"{k} {pk.get(k)} (tested {want})" for k, want in pinned().items() if pk.get(k) and pk.get(k) != want]
        if wrong:
            warnings.append("Some parts are a different version than tested: " + ", ".join(wrong))

    # ---- effects (optional: never a problem, setup asks for them separately)
    effects = bool((pk.get("opencv-python-headless") or pk.get("opencv-python")) and pk.get("pillow"))
    info["effects"] = effects

    # ---- memory, disk, folder
    total, free = ram_gb()
    info["ram_gb"], info["ram_free_gb"] = round(total, 1), round(free, 1)
    if total and total < 6:
        warnings.append(f"This computer has {total:.0f} GB of memory. The editor will use the faster, smaller speech model.")
    if free and free < 1.0:
        warnings.append("Memory is almost full right now. Close Chrome and other apps before editing.")
    disk = shutil.disk_usage(ROOT).free / 2**30
    info["disk_free_gb"] = round(disk, 1)
    if disk < 3:
        problems.append((f"Only {disk:.1f} GB of disk space is free.", "Free at least 3 GB (delete old videos or downloads)."))
    elif disk < 6:
        warnings.append(f"Disk space is low ({disk:.1f} GB free).")
    if " " in str(ROOT):
        warnings.append(f"The folder path has spaces ({ROOT}). It works, but a path without spaces, like C:\\ayo-editor, is safer.")
    if "onedrive" in str(ROOT).lower():
        warnings.append("The folder is inside OneDrive. Syncing big video files can slow things down or lock files. "
                        "Move the folder to a place like C:\\ayo-editor.")

    # ---- speech model
    model = choose_model() if pk.get("faster-whisper") else "small"
    where = model_status(model) if (pk.get("faster-whisper") and pkg_py == Path(sys.executable)) else None
    if where is None and vp and pk.get("faster-whisper"):
        r = subprocess.run([str(vp), str(ROOT / "scripts" / "doctor.py"), "--download-model", "check:" + model],
                           capture_output=True, text=True, **NO_WINDOW)
        where = r.stdout.strip() or None if r.returncode == 0 else None
    info["model"] = {"name": model, "ready": bool(where), "size_mb": MODELS.get(model),
                     "download_to": str(model_cache_dir())}
    if not where:
        problems.append((f"The speech model ({model}, about {MODELS.get(model)} MB) is not downloaded yet.",
                         "Setup downloads it."))

    # ---- what a setup would download
    dl = {}
    if any("Python" in p[0] and "not tested" in p[0] for p in problems) or not (TESTED_PY[0] <= v <= TESTED_PY[1]):
        dl["Python 3.11"] = PY_MB.get(osn, 30)
    if not ff:
        dl["FFmpeg"] = FFMPEG_MB.get(osn, 100)
    if not pk.get("faster-whisper"):
        dl["Python parts (faster-whisper)"] = PACKAGES_MB
    if not where:
        dl[f"Speech model ({model})"] = MODELS.get(model, 0)

    ok = not problems
    WORK.mkdir(exist_ok=True)
    save_json(WORK / "doctor.json", {
        "ok": ok, "tools": tools, "python": str(vp or a.python or sys.executable), "info": info,
        "problems": [{"what": w, "fix": f} for w, f in problems], "warnings": warnings,
        "downloads_mb": dl, "download_total_mb": sum(dl.values()), "effects": effects,
    })
    if ok:
        say(f"Ready. {osn}, Python {v[0]}.{v[1]}, FFmpeg {info.get('ffmpeg', {}).get('version', '?')}, "
            f"{info['ram_gb']} GB memory, speech model {model}.")
    else:
        say(f"{len(problems)} thing(s) to fix:")
        for i, (w, f) in enumerate(problems, 1):
            say(f"{i}. {w} Fix: {f}")
    for w in warnings[:4]:
        say("Note: " + w)
    if dl:
        say(f"Setup would download about {sum(dl.values())} MB: " + ", ".join(f"{k} {mb} MB" for k, mb in dl.items()) + ".")
    if effects:
        say("Effects: set up.")
    else:
        say(f"Effects (optional): not set up. They need {EFFECTS_SIZE}, in the .venv folder here. "
            "Setup asks before adding them.")
    # A check that finds things to set up has worked, so it is not an error (the app would show "Failed").
    return 1 if a.after_install and not ok else 0


def download(arg):
    """Download (or with check:NAME, just locate) the speech model into the per-user cache."""
    check = arg.startswith("check:")
    name = arg.split(":", 1)[1] if check else arg
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        say("Problem: the Python parts are not installed yet.")
        return 2
    if name == "auto":
        name = choose_model()
    found = model_status(name)
    if check:
        if found:
            print(found)
            return 0
        return 1
    if found:
        say(f"The speech model {name} is already downloaded ({found}).")
        return 0
    dest = model_cache_dir()
    dest.mkdir(parents=True, exist_ok=True)
    say(f"Downloading the speech model {name} (about {MODELS.get(name, '?')} MB) to {dest}. "
        "This happens once. On slow internet it can take a while.")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    from faster_whisper.utils import download_model
    try:
        path = download_model(name, cache_dir=str(dest))
    except Exception as e:
        say(f"Problem: the download did not finish ({type(e).__name__}). Check the internet and say \"set me up\" again. "
            "It continues where it stopped.")
        return 2
    say(f"Downloaded the speech model to {path}.")
    return 0


if __name__ == "__main__":
    entry(main)
