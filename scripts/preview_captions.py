"""Caption preview on the user's own video, so they can choose. No AI needed.

Usage:
  python scripts/preview_captions.py [clip]            one picture: A bottom, B lower, C middle, side by side
  python scripts/preview_captions.py [clip] --final    one picture with the chosen settings, for approval
  add --no-open to only save the picture

The picture opens by itself in the computer's photo viewer, so the user never has to find a folder.
It is also saved in output/preview/.
"""
import argparse
import copy

from common import (FPS, H, OUTPUT, W, entry, filter_path, find_clip, load_json, load_style, open_for_user, probe, rel, run,
                    say, clip_name, tool, work_dir)
from render import MAX_LINE_W, ass_colour, ass_head, ass_time, caption_y, card_text, line_width, show_text

CHOICES = [("A", "bottom"), ("B", "lower"), ("C", "middle")]
SAMPLE = "This is how your captions will look".split()


def sample_words(wd, n):
    ap = load_json(wd / "approved.json") or load_json(wd / "words.json") or {}
    words = [w["text"] for w in ap.get("words", []) if not w.get("hidden")]
    words = [w for w in words if show_text(w, False)]
    return words[:n] if len(words) >= n else SAMPLE[:n]


def base_frame(clip, wd, style):
    info = probe(clip)
    t = max(0.0, min(info["duration"] * 0.35, info["duration"] - 0.5))
    out = wd / "preview_base.png"
    fit = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black"
           if style.get("fit") == "pad" else f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}")
    run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
         "-vf", f"{fit},setsar=1", str(out)], log=wd / "logs" / "preview.log", what="Taking a still from your video")
    return out


def still(base, wd, style, position, words, out, label=None):
    cap = style["captions"]
    size = int(cap["sizes"].get(cap["size"], 118))
    texts = [show_text(w, bool(cap.get("uppercase"))) for w in words]
    hi = cap.get("highlight_colour")
    body = card_text(texts, size, 1 if hi else None, ass_colour(cap["text_colour"]), ass_colour(hi) if hi else None)
    w = line_width(texts, size, cap["mode"] == "box")
    if w > MAX_LINE_W:                     # one line, always: shrink the sample to fit
        body = f"{{\\fs{int(size * MAX_LINE_W / w)}}}" + body
    head = ass_head(style)
    events = [f"Dialogue: 0,{ass_time(0)},{ass_time(5)},Cap,,0,0,0,,"
              f"{{\\pos({W // 2},{caption_y(style, position)})}}{body}"]
    if label:      # a big letter at the top so the user can say which one they like
        head.insert(head.index("[Events]") - 1,
                    "Style: Lab,Poppins,200,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,"
                    "3,30,0,8,0,0,60,1")
        events.append(f"Dialogue: 1,{ass_time(0)},{ass_time(5)},Lab,,0,0,0,,{label}")
    ass = wd / f"preview-{label or 'final'}.ass"
    ass.write_text("\n".join(head + events) + "\n", encoding="utf-8")
    run([tool("ffmpeg"), "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-i", rel(base),
         "-vf", f"subtitles=filename={filter_path(ass)}:fontsdir=assets/fonts,scale=540:-2", "-frames:v", "1", "-q:v", "3",
         rel(out)], log=wd / "logs" / "preview.log", what="Drawing the caption preview")


def show(path, open_it, wd, chat_width):
    """Open the full picture for the user and save a small copy for Claude to show in the chat (fewer tokens)."""
    chat = wd / f"{path.stem}-chat.jpg"
    run([tool("ffmpeg"), "-v", "error", "-y", "-i", rel(path), "-vf", f"scale={chat_width}:-2", "-q:v", "4", rel(chat)],
        log=wd / "logs" / "preview.log", what="Making a small copy for the chat")
    opened = open_it and open_for_user(path)
    say(("I opened the picture for you. " if opened else "") + f"It is saved here: {rel(path)}",
        f"For the chat: {rel(chat)}")


def make(clip, final=False, open_it=True):
    """Make the picture and print where it is. final: the chosen settings; else A, B, C side by side."""
    wd = work_dir(clip)
    style = load_style()
    folder = OUTPUT / "preview"
    folder.mkdir(parents=True, exist_ok=True)
    base = base_frame(clip, wd, style)
    words = sample_words(wd, int(style["captions"]["words_per_card"]))
    name = clip_name(clip)

    if final:
        if style["captions"]["mode"] == "off":
            say("Captions are off, so there is nothing to preview.")
            return 0
        out = folder / f"{name}-captions-final.jpg"
        still(base, wd, style, None, words, out)
        cap = style["captions"]
        say(f"Your captions: {cap['position']}, {cap['size']}. Look at the picture, then say ok, or say what to change.")
        show(out, open_it, wd, 360)
        return 0

    trial = copy.deepcopy(style)
    trial["captions"]["size"] = "medium"
    if trial["captions"]["mode"] == "off":
        trial["captions"]["mode"] = "on"
    parts = []
    for letter, pos in CHOICES:
        part = wd / f"preview-{letter}.jpg"
        still(base, wd, trial, pos, words, part, label=letter)
        parts.append(part)
    out = folder / f"{name}-captions-choose.jpg"
    inputs = [x for p in parts for x in ("-i", rel(p))]
    run([tool("ffmpeg"), "-v", "error", "-y", *inputs, "-filter_complex",
         "[0]pad=iw+16:ih:0:0:white[a];[1]pad=iw+16:ih:0:0:white[b];[a][b][2]hstack=3", "-q:v", "3", rel(out)],
        log=wd / "logs" / "preview.log", what="Putting the 3 previews side by side")
    say("Caption positions on your own video: A bottom, B lower, C middle.",
        "Pick the letter where the words do not cover your face, your microphone or anything important.")
    show(out, open_it, wd, 900)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    return make(find_clip(a.clip), a.final, not a.no_open)


if __name__ == "__main__":
    entry(main)
