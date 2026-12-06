---
name: ayo-setup
description: Check this computer and install what the video editor needs (Python, FFmpeg, the speech model). Use on first use, when the user says setup or install, when the folder was moved or renamed, or when start.py says setup is not finished.
model: sonnet
disable-model-invocation: false
---

# Setup

The setup script checks and installs. You explain and ask. Never run winget, brew, pip or any
other installer yourself, and never install anything the script does not offer.

1. Check:
   - Windows: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/doctor.ps1`
   - Mac: `bash scripts/doctor.sh`
2. "Ready" means done (after an install, see step 5). Say: put your video in input/raw, then say:
   edit my video.
3. Problems: show its lines as printed (one plain fix each). If it lists downloads, show the one
   total size and where things go. Then ask with AskUserQuestion, never by asking them to type.
   Header "Setup". Question: "Set up the editor now?" plus the total download size and where it
   goes (Windows: add "Windows may show a permission popup. Click Yes."). Options: "Yes, set it up"
   (installs what is listed) and "Not now" (nothing is installed). Only that yes, or a typed yes,
   counts: after a closed window or any other answer, install nothing. No AskUserQuestion tool:
   ask yes or no in the chat.
4. On yes:
   - Windows: the same command with `-Install`. Say first: "Windows may show a permission popup.
     Click Yes."
   - Mac: `bash scripts/doctor.sh --install`. If it prints numbered Homebrew steps for Terminal,
     pass them on exactly, then ask with AskUserQuestion: "Done, continue" or "Stop here".
5. Run the check again. If it says to close and reopen Claude, tell the user that, in one line.
   If it is ready and the user came here to edit a video, say "Setup is done." and go straight on
   with /ayo-edit from its first step, without asking them to type anything.
6. Effects are optional. When the check says "Effects (optional): not set up", ask with
   AskUserQuestion once the rest is ready. Header "Effects". Question: "Add effects too? About 50 MB to
   download, about 130 MB on disk, inside this folder." Options: "Yes, add effects" or "Not now". Only
   on yes: Windows, the same command with `-Effects`. Mac, `bash scripts/doctor.sh --effects`.
7. Unsupported computer (Intel Mac, Windows on ARM, a phone): say so plainly. Do not try workarounds.

Mac support is BETA (Apple Silicon only). If the folder was moved or renamed, setup must run again.
