"""Start or pick up an edit: finds where this clip is and runs the next step that needs no answer.

Usage: python scripts/start.py [clip] [--status] [--as-new] [--mode 1|2]

The clip is remembered in work/current.json, so every later script works on the same video.

No clip given:
  an edit in progress     goes on, until its video is done
  a video in main folder  (top level only) it is new: one is moved into input/raw, several are listed
  otherwise               the newest video in input/raw with no finished edit in output. When every
                          one has an edit, it says so and asks for the new video
A clip given by a full path from outside this folder is copied into input/raw, after a disk space
check. The original is not touched. Nothing is moved or copied with --status, nothing is ever
overwritten, and no other place is searched for videos.
A main folder video whose name is already in input/raw is not moved: it asks whether to bring it in as
name-2 (or the next free number). After a yes, --as-new does that.

  a new video        which kind of edit? (1 clean edit, 2 clean edit + effects). Saved for that video
                      with --mode, so fix rounds are not asked again
  first time         the settings questions (clickable windows, with the A, B, C caption picture). A
                      new clip in input/style is studied first and shown above them
  new reference clip  (later videos, before the words are approved) one question: keep or skip
  words not approved  transcribes (or reuses the saved words) and lists the [?] words
  words approved      says when they were approved and shows them, to be asked about; prints the cut
                      plan (with effects: also what is chosen, or the question)
  plan approved       says "Next: render.py" (a render only starts when the user says so)
--status only prints the step. It never goes past a gate: the scripts refuse that.
"""
import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common import (INPUT, INPUT_RAW, MAIN, OUTPUT, VIDEO_EXT, WORK, UserError, video_files, clip_name, doctor_info, entry,
                    find_clip, load_json, load_style, output_video, rel, save_json, say, work_dir)
import learn_style
import modes
from effects import plan as effects_plan
from review import plan_current, words_path

HERE = Path(__file__).resolve().parent
GB = 1024 ** 3
SPARE_BYTES = GB        # disk space that must stay free after a copy, for the edit itself
PUT_IT_YOURSELF = "Please put your video in input/raw yourself, then type: edit my video"
MODE_STEP = "which kind of edit"


def step_of(clip):
    """(step, what runs next: a script name or None, the next command for Claude)."""
    wd = work_dir(clip)
    wj, ap_, cuts, ok = (load_json(wd / f) for f in ("words.json", "approved.json", "cuts.json", "plan_ok.json"))
    status = load_json(wd / "render_status.json", {}) or {}
    final = output_video(clip)
    mode = modes.of(clip)
    if mode is None:
        return MODE_STEP, None, "ask the window above, then start.py --mode <the number>"
    if not load_style().get("first_run_done"):
        return "settings card (first time only)", "choices.py", "choices.py set \"<the reply>\""
    if not wj or not ap_ or ap_.get("words_key") != wj.get("key"):
        if learn_style.new_reference():
            return ("new reference clip, keep or skip its rhythm", "learn_style.py",
                    "choices.py reference \"<the reply>\" --seen \"<what the stills seem to use>\"")
        return f"words review ({rel(words_path(clip))})", "transcribe.py", "review.py apply \"<the reply>\""
    if not plan_current(wd, cuts, ok):
        if mode == "effects" and effects_plan.load(wd, cuts) is None:
            return ("cut plan, then choose effects", "find_cuts.py",
                    "the user's cut answers, then the effects question it printed")
        import broll                                # B-ROLL (new): asked after the effects
        if mode == "effects" and broll.load(wd, cuts) is None:
            return ("cut plan, then choose b-roll", "find_cuts.py",
                    "the user's cut answers, then the b-roll question it printed")
        return "cut plan, waiting for the user's ok", "find_cuts.py", "the user's answers, then review.py plan-ok"
    if status.get("state") == "running":
        return "render running", None, "render.py --wait"
    if final.exists() and final.stat().st_mtime > (wd / "plan_ok.json").stat().st_mtime:
        return f"done: {rel(final)}", None, "fix rounds if the user asks (find_cuts.py --where TIME)"
    return "words and plan approved", None, "render.py (when the user says go)"


def approved_before(clip):
    """What to say when this clip's words already have an approval: it is never reused silently."""
    wd = work_dir(clip)
    wj, ok = load_json(wd / "words.json"), load_json(wd / "approved.json")
    if not wj or not ok or ok.get("words_key") != wj.get("key"):
        return []
    said = " ".join(w["text"] for w in ok["words"] if w.get("text") and not w.get("hidden"))
    return [f"Words: approved earlier, on {ok.get('approved_at', 'an unknown day')}. Unless the user approved them in "
            "this chat, tell them this, show every line below and ask before going on: \"Keep these words\" or "
            "\"Check them again\" (their typed fixes: review.py apply, or review.py open).",
            *re.split(r"(?<=[.?!]) ", said)]


def in_progress():
    """The clip being edited, until its video is done. None when there is none."""
    cur = Path((load_json(WORK / "current.json") or {}).get("clip") or "")
    if cur.name and cur.is_file() and not step_of(cur)[0].startswith("done"):
        return cur
    return None


def in_raw(target):
    """input/raw already has this name: this file, or another file type that would share its output."""
    name = clip_name(target).lower()
    return target.exists() or any(clip_name(p).lower() == name for p in video_files(INPUT_RAW))


def free_name(target):
    """name-2, then -3 and so on: not in input/raw, and with no edit, draft or saved words of its own."""
    n = 2
    while True:
        new = target.with_name(f"{target.stem}-{n}{target.suffix}")
        used = (output_video(new), output_video(new, "draft"), WORK / clip_name(new) / "words.json")
        if not in_raw(new) and not any(p.exists() for p in used):
            return new
        n += 1


def bring_in(clip, full_path, as_new=False):
    """Put the video the user means into input/raw: moved from the main folder, or copied from a full
    path outside this folder. Any other video is used where it is. Returns the path to edit, or None
    when input/raw already has that name and nothing was touched. For a main folder video that is a
    question to the user; as_new (they said yes) moves it in under the next free number."""
    from_main = clip.parent == MAIN.resolve()
    outside = full_path and not any(d.resolve() in clip.parents for d in (MAIN, INPUT, OUTPUT, WORK))
    if clip.suffix.lower() not in VIDEO_EXT or not (from_main or outside):
        return clip
    verb = "move" if from_main else "copy"
    target = INPUT_RAW / clip.name
    if from_main and in_raw(target):
        new = free_name(target)
        if not as_new:
            say(f"A video named {clip.stem} is already in input/raw. Bring this new one in as {new.stem}?",
                f"Next: ask the user that one question. On yes: start.py \"{clip.name}\" --as-new. "
                "On no: change nothing.")
            return None
        target = new
    elif target.exists():
        say(f"A video named {clip.name} is already in input/raw. I did not {verb} it, and nothing was overwritten.",
            f"Next: ask the user. To edit the one already there: start.py \"{rel(target)}\". "
            "To edit the new one: give it another name, then try again.")
        return None
    failed = f"I could not {verb} your video {clip.name}."
    part = target.with_name(target.name + ".part")       # a copy gets its real name only when complete
    try:
        INPUT_RAW.mkdir(parents=True, exist_ok=True)
        if from_main:
            os.rename(clip, target)                      # the same file in a new place, never rewritten
        else:
            needed, free = clip.stat().st_size + SPARE_BYTES, shutil.disk_usage(INPUT_RAW).free
            if free < needed:
                raise UserError(f"{failed} There is not enough free disk space ({free / GB:.1f} GB free, "
                                f"{needed / GB:.1f} GB needed).\n{PUT_IT_YOURSELF}")
            shutil.copyfile(clip, part)
            os.rename(part, target)
    except OSError as e:
        reason = (e.strerror or type(e).__name__).rstrip(".")
        raise UserError(f"{failed} {reason}.\n{PUT_IT_YOURSELF}")
    finally:
        with contextlib.suppress(OSError):
            part.unlink()
    if from_main:
        renamed = f" as {target.name}" if target.name != clip.name else ""
        say(f"I moved your video {clip.name} into input/raw{renamed}.")
    else:
        say(f"I copied your video {clip.name} into input/raw. Your original is untouched.")
    return target.resolve()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--status", action="store_true", help="only say where the edit is")
    ap.add_argument("--as-new", action="store_true", help="the user said yes: bring a duplicate name in as name-2")
    ap.add_argument("--mode", help="the user's answer: 1 (clean edit) or 2 (clean edit + effects)")
    a = ap.parse_args()
    if not doctor_info().get("ok"):
        say("Step: setup is not finished.", "Next: /ayo-setup")
        return 0
    mode = modes.parse(a.mode) if a.mode else None
    if a.mode and not mode:
        raise UserError(f"{modes.ONLY_TWO} Ask again with the same two buttons.")
    current = Path((load_json(WORK / "current.json") or {}).get("clip") or "")
    if a.clip:
        clip = find_clip(a.clip)
        if not a.status:
            clip = bring_in(clip, Path(a.clip).is_absolute(), a.as_new)
    elif mode and current.name and current.is_file():
        clip = current                      # the answer is for the video that was asked about
    else:
        clip = in_progress()
        if clip is None:
            # a video at the top of the main folder is new. No other place is searched.
            found = [] if a.status else [p for p in video_files(MAIN) if p.is_file()]
            if len(found) > 1:
                say(f"Step: {len(found)} videos are in the main folder. Nothing was moved.",
                    *[f"  {p.name}" for p in found],
                    "Next: ask which one to edit, then run start.py \"<its name>\"")
                return 0
            if found:
                clip = bring_in(found[0].resolve(), False, a.as_new)
            else:
                originals = video_files(INPUT_RAW)       # newest first; a finished one is never picked
                clip = next((p for p in originals if not output_video(p).exists()), None)
                if clip is None and originals:
                    say("Step: every video in input/raw already has a finished edit.",
                        "Next: ask for the new video (in input/raw or the main folder), then say go. "
                        "To fix a finished one instead: start.py \"<its name>\"")
                    return 0
                if clip is None:
                    if (load_json(WORK / "current.json") or {}).get("clip"):
                        raise UserError(f"No video found in {rel(INPUT_RAW)}. Put your video in that folder, then try again.")
                    say("Step: no video yet.", f"Next: put the video in {rel(INPUT_RAW)}, then say go.")
                    return 0
    if clip is None:
        return 0
    clips = video_files(INPUT_RAW)
    save_json(WORK / "current.json", {"clip": str(clip)})      # the other scripts use this clip from now on
    others = [p.name for p in clips if p != clip][:5]
    newest = " (newest)" if clips and clip == clips[0] else ""
    say(f"Clip: {clip.name}" + (f"{newest}. Others: {', '.join(others)}" if others and not a.clip else ""))
    if mode and not a.status:
        if mode == "effects" and not modes.effects_ready():
            say("Effects are not set up on this computer yet.",
                "Next: ask: \"Set up effects\" (then /ayo-setup) or \"Clean edit\" (then start.py --mode 1).")
            return 0
        modes.save(clip, mode)
        say(f"Edit: {modes.MODES[mode][1]}.")
    step, script, nxt = step_of(clip)
    say(f"Step: {step}")
    if step != MODE_STEP:
        say(*approved_before(clip))
    if step == MODE_STEP and not a.status:
        say("", modes.window_text())
    if a.status or not script:
        say(f"Next: {nxt}")
        return 0
    say("")
    sys.stdout.flush()
    if script == "choices.py" and learn_style.new_reference():
        # study the reference first, so what it measured is shown above the settings questions
        if subprocess.run([sys.executable, str(HERE / "learn_style.py"), "--card"]).returncode:
            say("(The reference clip could not be studied, so there is nothing to keep.)")
        say("")
        sys.stdout.flush()
        nxt = "choices.py set \"<the reply>\" --seen \"<what the stills seem to use>\""
    args = {"choices.py": ["ask", "--clip", str(clip)], "learn_style.py": ["--ask"]}.get(script, [str(clip)])
    code = subprocess.run([sys.executable, str(HERE / script), *args]).returncode
    if code == 0:
        say("", f"Next: {nxt}")
    return code


if __name__ == "__main__":
    entry(main)
