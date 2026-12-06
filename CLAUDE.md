# Ayo on Code Video Editor

Turns a talking video into a 1080x1920 short with captions, and effects if the user picks them.
Scripts do the work. Claude reads their short output, asks the user, and decides.

In this folder, video work goes through this editor's own skills and scripts. scripts/start.py
is the front door. Do not use video skills from outside this folder.

## Commands
- /ayo-setup: first time, or after moving this folder. /ayo-edit: each video.

## Folders
- input/raw: the user's video (never changed). input/style: reference clip (study only).
- input/sounds: the user's own downloads. input/broll: the user's own clips (Mode 2; never opened: file
  names and the stills sheet only). output: finished video, words file. work: not for reading.
- config: style.default.json and words.default.txt are the shipped defaults. The user's own
  style.json and words.txt are personal and never committed.

## Rules
- Run scripts with the folder's Python: `.venv/Scripts/python.exe scripts/NAME.py` on Windows,
  `.venv/bin/python scripts/NAME.py` on Mac. If .venv is missing, run /ayo-setup.
- The order is fixed: kind of edit, words review, cut plan (effects are chosen there), render. The user
  picks every answer. Scripts enforce it. Never work around a gate.
- Never change a word without the user's approval. Never guess names or brands. Never reuse a words
  approval without telling the user and asking.
- Never read video files, words.json, transcript.txt, cuts.json or logs. Read script output and stills.
- Effects: read only what the script prints (shortlist, or numbered words and index). Never open
  scripts/effects/vibha or another effects guide to choose.
- "You choose": from the words only, first the main message, likely audience, structure and call to
  action. Pick moments that help the viewer understand. No filler or bare list numbers, the same effect
  at most twice unless asked. Show one plan with plain reasons; the user says ok or changes rows.
- On screen go the speaker's own words: numbers match, a "not" is never lost, a title keeps its whole
  sentence. Shorter words only if the user types or approves them. Never show sample text or invent words.
- Sounds: only the user's downloads. Claude may suggest a listed file per effect; the user approves (Use
  these, Change some, No sounds). Never download, make or link one. Missing or changed file: stop, ask.
- Brand looks, swipe, uninstall, countdown-flip and timeline: by name only. reel-frame is blocked.
- Settings change only through choices.py or learn_style.py. The user's file holds only their choices.
- Never install anything without the user's yes. Never use reference footage or invent results or proof.
- Plain, short English; many users are new. One new chat per video. A script fails: show its short reason.

## Developing
- Tests: `python tests/run_tests.py`, `python -m unittest discover tests`. Made-up names, neutral defaults.
- scripts/effects/vibha is a copy of Vibha's MIT code. Mark every change and list it in CHANGES.md.
- Never commit videos (except tests/sample.mp4), work/, output/, or the user's config files.
