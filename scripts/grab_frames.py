"""Save a few small stills of a video for a quick look (never more than 6, or 8 for a style clip).

Usage:
  python scripts/grab_frames.py [video] [--at 1.5,4,7] [--n 6] [--style]

Default video: the newest finished video in output/. Default times: on caption cards
(when a caption file exists), otherwise spread evenly. Stills are 360 px wide JPEGs in
work/<clip>/frames/. Prints one path per line.
"""
import argparse
import re
from pathlib import Path

from common import (OUTPUT, UserError, WORK, clip_name, entry, find_clip, load_json, output_video, probe, rel, run,
                    say, tool)

MAX_STILLS, MAX_STYLE = 6, 8


def in_output(video):
    """A finished video or draft is one in output/. A raw clip's own name may end in -edited too."""
    return Path(video).resolve().parent == OUTPUT.resolve()


def work_name(video):
    """The work folder name for a finished video or draft, or for a clip."""
    stem = re.sub(r"-(edited|draft)$", "", Path(video).stem)
    return stem if in_output(video) and stem != Path(video).stem else clip_name(video)


def caption_times(video, n):
    words = load_json(WORK / work_name(video) / "final_words.json")
    if not words:
        return None
    total = words[-1]["end"]
    picks = [total * (k + 0.5) / n for k in range(n)]
    return [min(words, key=lambda w: abs(w["start"] - p))["start"] + 0.12 for p in picks]


def finished_video(name=None):
    """The finished video to look at. Given the raw clip's name: its newest -edited or -draft video."""
    try:
        video = find_clip(name, folder=OUTPUT, what="finished video")
    except UserError:
        if not name:
            raise
        video = find_clip(name)              # the raw clip's name, from input/raw
    if not (in_output(video) and re.search(r"-(edited|draft)$", video.stem)):
        done = [p for p in (output_video(video), output_video(video, "draft")) if p.exists()]
        if done:
            video = max(done, key=lambda p: p.stat().st_mtime)
    return video


def grab(video, n=MAX_STILLS, at=None, cap=MAX_STILLS):
    """Save up to n stills (360 px wide). Returns their paths."""
    n = max(1, min(n, cap))
    dur = probe(video)["duration"]
    times = at[:cap] if at else (caption_times(video, n) or [dur * (k + 0.5) / n for k in range(n)])
    times = sorted({round(min(max(0.0, t), max(0.0, dur - 0.05)), 2) for t in times})[:cap]
    if not times:
        raise UserError("No times to grab.")
    out = WORK / work_name(video) / "frames"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.jpg"):
        old.unlink()
    log = out.parent / "logs" / "frames.log"
    paths = []
    for t in times:
        f = out / f"t{t:06.2f}.jpg"
        run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
             "-vf", "scale=360:-2", "-q:v", "5", str(f)], log=log, what="Saving a still")
        paths.append(f)
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?")
    ap.add_argument("--at")
    ap.add_argument("--n", type=int, default=MAX_STILLS)
    ap.add_argument("--style", action="store_true", help="a style clip: up to 8 stills")
    a = ap.parse_args()
    cap = MAX_STYLE if a.style else MAX_STILLS
    video = find_clip(a.video, folder=OUTPUT, what="finished video") if a.style else finished_video(a.video)
    at = [float(x) for x in a.at.split(",") if x.strip()] if a.at else None
    for f in grab(video, a.n, at, cap):
        say(rel(f))


if __name__ == "__main__":
    entry(main)
