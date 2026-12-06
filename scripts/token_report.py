"""How many tokens this edit used, by stage. Reads Claude Code's own session log for this folder.

Usage: python scripts/token_report.py [--all] [--session FILE]

Counts from the last /ayo-edit in the newest chat of this folder (--all: the whole chat).
Prints one plain sentence and writes the full table by stage to output/usage.md.
render.py runs this by itself at the end. Only numbers: it never prints or sends what was said.
"""
import argparse
import json
import os
import re
from pathlib import Path

import time

from common import OUTPUT, ROOT, TEST_MODE, UserError, entry, load_style, rel, say

STAGES = [("choices", "settings"), ("preview_captions", "caption preview"), ("transcribe", "words review"),
          ("review", "words review"), ("find_cuts", "cut plan"), ("choose_effects", "cut plan"), ("speed_preview", "speed samples"),
          ("sounds", "cut plan"),
          ("render", "render and checks"), ("grab_frames", "render and checks"), ("learn_style", "style clip"),
          ("doctor", "setup"), ("token_report", "token report")]
ORDER = ["start", "token report", "setup", "style clip", "speed samples", "caption preview", "settings",
         "words review", "cut plan", "render and checks"]


def session_file():
    given = os.environ.get("CLAUDE_CONFIG_DIR")
    if TEST_MODE and not given:                      # a test never opens your saved chats
        raise UserError("Test mode: your saved chats are not read, so there is no token count.")
    base = Path(given or Path.home() / ".claude") / "projects"
    want = re.sub(r"[^A-Za-z0-9]", "-", str(ROOT)).lower()
    folders = [p for p in base.glob("*") if p.is_dir() and p.name.lower() == want] if base.exists() else []
    logs = sorted((f for d in folders for f in d.glob("*.jsonl")), key=lambda f: f.stat().st_mtime)
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    mine = [f for f in logs if sid and f.stem == sid]
    if mine:
        return mine[0]
    if not logs:
        raise UserError("I could not find this chat's log, so I cannot count tokens here.")
    return logs[-1]


def user_text(d):
    c = d.get("message", {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return None


# start.py runs other scripts itself: what it printed says which step it reached
MARKS = [("Ask with AskUserQuestion", "settings"), ("Your full transcript", "words review")]


def further(step, label):
    """A step is named after the furthest stage it reached."""
    if label and ORDER.index(label) > ORDER.index(step["label"] or "start"):
        step["label"] = label


def read(path, whole):
    """One entry per Claude reply. Button clicks are not new messages, so each reply is named on its own."""
    steps, by_id, starts = [], {}, {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("isSidechain"):
            continue
        if d.get("type") == "user":
            text = user_text(d)
            if text is None:                        # what a command printed
                for b in d.get("message", {}).get("content") or []:
                    step = starts.get(b.get("tool_use_id")) if isinstance(b, dict) else None
                    for mark, label in MARKS if step else []:
                        if mark in json.dumps(b.get("content")):
                            further(step, label)
            elif not whole and re.search(r"(^|<command-name>)/?ayo-edit\b", text.strip()):
                steps, by_id, starts = [], {}, {}
        elif d.get("type") == "assistant":
            m = d.get("message", {})
            u = m.get("usage")
            step = by_id.get(m.get("id"))
            if step is None:
                if not u:
                    continue
                step = by_id[m.get("id")] = {
                    "label": None, "steps": 1, "model": m.get("model"), "out": u.get("output_tokens", 0),
                    "sent": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                    + u.get("cache_read_input_tokens", 0), "cached": u.get("cache_read_input_tokens", 0)}
                steps.append(step)
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    cmd = json.dumps(b.get("input", {}))
                    for hit in re.finditer(r"scripts[/\\]+(\w+)\.(?:py|ps1|sh)", cmd):
                        name = "find_cuts" if hit.group(1) == "review" and "plan-ok" in cmd else hit.group(1)
                        further(step, dict(STAGES).get(name))
                        if name in ("start", "transcribe"):
                            starts[b.get("id")] = step
    return steps


def k(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1000:.1f}k" if n >= 1000 else str(n)


HEAVY_STEPS, HEAVY_TOKENS = 20, 3_000_000


def stages_of(turns):
    """Replies in a row of the same stage, added up. A reply that ran no script belongs to the one before."""
    stages = []
    for t in turns:
        label = t["label"] or (stages[-1]["label"] if stages else "start")
        if stages and stages[-1]["label"] == label:
            for key in ("sent", "cached", "out", "steps"):
                stages[-1][key] += t[key]
        else:
            stages.append(dict(t, label=label))
    return stages


def summary(session=None, whole=False, write=True):
    """One plain sentence for the chat. The full table goes to output/usage.md."""
    turns = read(Path(session) if session else session_file(), whole)
    if not turns:
        raise UserError("No Claude replies found yet for this edit.")
    stages = stages_of(turns)
    total = {key: sum(s[key] for s in stages) for key in ("sent", "cached", "out", "steps")}
    models = sorted({t["model"] for t in turns if t["model"] and not t["model"].startswith("<")})
    if write:
        L = [f"# Token use for this edit ({time.strftime('%Y-%m-%d %H:%M')})", "",
             f"Model: {', '.join(models) or 'unknown'}. Read by Claude: {k(total['sent'])} "
             f"({k(total['cached'])} of it re-read from cache, which costs much less). "
             f"Written: {k(total['out'])}. Steps: {total['steps']}.", "",
             "| Stage | Read | Written | Steps |", "|---|---|---|---|"]
        L += [f"| {s['label']} | {k(s['sent'])} | {k(s['out'])} | {s['steps']} |" for s in stages]
        L += ["", "Counted up to this point: the last replies after the render are not in it.",
              "Each step re-reads the whole chat so far, so fewer steps and a new chat per video use less of your plan.",
              "The count starts with everything the app loads, your plugins and connectors included."]
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / "usage.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    tips = []
    if any("opus" in m for m in models):
        tips.append("pick Sonnet in the model menu before you start")
    if total["steps"] > HEAVY_STEPS or total["sent"] > HEAVY_TOKENS:
        tips.append("turn off plugins and connectors you do not need")
        if load_style().get("draft_first"):
            tips.append("turn off the quick draft")
    where = f" (full table in {rel(OUTPUT / 'usage.md')})" if write else ""
    if not tips:
        return f"This edit used {total['steps']} steps{where}."
    return (f"This edit used {total['steps']} steps{where}, so to use less of your plan next time, "
            + " and ".join(tips) + ".")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?", help="ignored: the count is for the whole edit")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--session")
    a = ap.parse_args()
    say(summary(a.session, a.all))


if __name__ == "__main__":
    entry(main)
