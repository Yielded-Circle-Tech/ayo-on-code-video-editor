---
name: ayo-edit
description: Edit a talking-to-camera video from input/raw into a captioned 1080x1920 short. Words review, then cut plan, then render. Use when the user types /ayo-edit or asks to edit, cut, caption or render their video.
model: sonnet
disable-model-invocation: false
argument-hint: "[video file name]"
---

# Edit a video

Scripts do the work and print what you need. You show their output, ask the user, and pass on
their answers. PY = `.venv/Scripts/python.exe` (Windows) or `.venv/bin/python` (Mac). Commands
already run in this folder, so no `cd`. Speak plain, short English. Never use a long dash (em dash
or en dash) as punctuation: use a full stop or a comma.

Order, always: kind of edit > settings (first time) > words review > cut plan (with effects: choose
them) > render. If a script refuses (a gate), do what it says. Never work around it.

## Few steps (each step re-reads the whole chat)
- One script call per user reply. Join steps the user already approved with `&&`.
- Give every script call a 10 minute timeout (600000 ms). Never run one in the background:
  listening to the video and rendering take minutes.
- Never read scripts, videos, words.json, transcript.txt, cuts.json or logs. Never use ls, grep,
  sed or cat to check something: the scripts print it. If they cannot do what the user asks, say
  so plainly ("not in this version yet").
- No to-do or plan lists. Read pictures only when a script prints their paths, all in one step.
- In every reply: no em dashes and no en dashes. Use a full stop or a comma.

## Buttons
Every question to the user is an AskUserQuestion window, never a request to type in the chat. Use
the labels below exactly. The user cannot see script output: first write the transcript, plan or
list into your reply, all of it, then open the window. Keep the question short, add no
options or "Recommended" marks of your own, and put at most 4 questions in one window. Typed
answers go under Other. A closed window is not a yes: do nothing and wait. Only without the tool,
ask in the chat.

## 1. Start
`bash scripts/start.sh $ARGUMENTS`. It runs the next step that needs no answer and prints "Next:".
Always start with this command, also later: it works before setup too. It remembers the clip, so
later scripts need no clip name. If it says setup is not finished, run /ayo-setup.
If the user attached a video in the chat, pass its full path to start.sh. Never read the video itself.
Its questions, as windows:
- Duplicate name: "Yes, bring it in" or "No".
- Several videos: one option per name (4 at most, others under Other).
- No video, or all finished: "I added the video" (run start.sh again) or "Not now".

## 2. Kind of edit (asked for each new video)
start.py prints one window: ask it exactly as printed, then `bash scripts/start.sh --mode <number>`.
Never pick it yourself. Typed under Other: say only these two are ready for now, and ask again. It is saved for that video, so fix rounds do not ask again. If effects are
not set up, ask "Set up effects" (run /ayo-setup, then the same --mode call) or "Clean edit".

## 3. Settings (first time only; start.py prints the questions)
1. Before writing anything, read every picture start.py printed ("Reference picture" and "For the
   chat"), all in one step.
2. A clip in input/style: start.py studied it first (see "Reference clip" below). Show that in the
   chat before the first window. Never ask about it in a window. The rhythm is kept unless the user
   says "skip reference" (then add that as its own line in the reply).
3. Ask the windows with AskUserQuestion, exactly as printed: windows 1 and 2, then 3 and 4 only
   after "Change some". Only without the tool: `choices.py show` and paste its card as it is (a
   normal chat message, never a code block). Then their whole reply, untouched, is the reply.
4. One call: `PY scripts/choices.py set "<reply>"`, one answer per line. With a reference, add what
   its stills seem to use: `--seen "2 words, large"` (leave out what you could not see). It saves
   and makes the picture with the chosen settings. If it refuses, show its message, ask again only
   what it names, and send the whole reply again.
5. Captions off: there is no picture, so run `review.py captions keep && PY scripts/start.py` at once.
   Else read the new "For the chat" picture and ask: "Looks good" (run `review.py captions keep && PY
   scripts/start.py`), "Change position", "Change size" or "Change look or colours". For a change, ask only the matching questions printed in windows 1 and 2 (leave out
   "No captions"), then `choices.py set "5 A"` and ask again.
6. Items 1 to 6 (names, captions, colours, position, size) are always the user's answer. Never
   choose or suggest colours or a position. Colours never come from a reference.

## Reference clip (a clip in input/style)
1. Show the lines from "A reference sets the rhythm only" to "I can match its rhythm" as printed.
   They say plainly what it sets (pace, pauses, speed, words per caption, caption size) and what
   it does not (colours, footage, b-roll, titles, graphics, zooms, effects, box shapes).
2. From the reference picture you read, add only words per caption and caption size: "this
   reference seems to use 2 words per caption and large captions". No captions in it: say "I could
   not see captions in its stills" and leave --seen out. Never describe a picture you did not read.
   If it seems to show other things, say "this reference seems to use ...", never "this reference
   uses ...", and say they are not set by it.
3. Never say you copy its style. Say "I can match its rhythm." Its footage is never used.
4. Later videos: a new reference clip is studied before the words review, and start.py asks only
   "Keep these?". Window: "Keep" or "Skip". Then
   `choices.py reference "<reply>" --seen "2 words, large"`, then `start.py`.

## 4. Words review (gate 1)
1. start.py transcribes and prints the full transcript, with the hard words numbered. Write ALL of
   it in your reply as printed, never shortened or summed up (and a "Speed" line if it printed
   one). Only then ask: are the words above right? To fix any, type under Other, like
   "1 Zuri, wrong=right". Options: "All right as shown" (go to the approve call in step 4), "Open
   in text editor" (`review.py open`) or "Open in Word" (`review.py open --word`). After opening,
   ask "Done, I saved it" or "Open it again". On done: `review.py changes`, then the question in
   step 4.
2. Everything the user typed goes into ONE call:
   `review.py apply "7 Zuri, 9 ok; 0:16 Simple Steps=simple steps; kola=Kola"`.
   Fixes in plain words become wrong=right (a time first means that line). A missing word: include
   its neighbour ("breakdown=breakdown step by step"). It prints every change.
3. Never change a word yourself, not even an obvious one. No guesses, no grammar fixes. If you are
   not sure what the user means, ask.
4. Show the changes, then ask ok to them (more fixes go under Other): "Yes, approve", "Open in
   text editor" or "Open in Word". On yes: `review.py approve && PY scripts/find_cuts.py`.
   The "Yes, approve" option carries the whole transcript and every change in its preview, as
   printed, so the user sees them in the window itself. If they do not fit, stop and say so.
6. "Left out" (words the speech model wrote where there was no voice): show that list with the
   transcript, always. A number the user gives: `review.py restore N`, then show the changes.
5. Never reuse a words approval silently. When start.py prints "Words: approved earlier" and the user
   did not approve them in this chat: say so with the date, show every line it printed, and ask "Keep
   these words" or "Check them again". Go on only after the answer.

## 5. Cut plan (gate 2)
1. Show the plan as printed, every line. Mention what it says about the sound before the first
   word and any "Check by ear" line.
2. The plan prints "Questions: N": possible retakes and broken-off starts (R), sound with no words
   (U), and words the user deleted that still have sound (D). Ask EVERY one, texts exactly as
   printed, up to 4 per window, with the printed buttons ("Cut it" or "Keep it", "Cut sound" or
   "Keep sound"). Each question holds its own words, so the user sees them in the window. No
   recommendation, never answer one yourself.
3. All answers in ONE call: `find_cuts.py --remove R1 --keep-take R2,R3 --remove-unheard U1
   --keep-deleted D1` (also `--cut-deleted D1`, `--keep-unheard U1`, `--keep-filler 1:34.3`, `--cut
   0:12-0:13.5`, `--keep 0:20-0:21`; times are finished-video times). Cutting a retake listens
   again in the same call: report any lost words. review.py plan-ok refuses while any is open.
4. Captions and speed, every video: the plan prints "[Captions]" with a picture from this video, and
   "[Speed]", in one window. Read the picture, show it, then ask both as printed. Captions Keep:
   `review.py captions keep`. Change: ask only the matching settings questions, `choices.py set "5 A"`,
   then `find_cuts.py` and ask again. Speed: run the printed command (`review.py speed keep`, or
   `review.py speed 1.1`, or the number typed under Other). A new speed: run `find_cuts.py` again and
   show the new plan. Never choose the captions or the speed yourself. No ok and no render before both.
5. Clean edit: ask "Render it?" (other changes go under Other): "Yes, render" or "Not yet". The
   "Yes, render" option carries the whole plan in its preview, as printed. On yes:
   `review.py plan-ok && PY scripts/render.py`. With effects, do "Effects" first.

## Effects (only when the plan prints an Effects line)
1. After the cut questions, ask the printed window ("You choose", "I choose", "No effects"), then run
   its command. A screenshot the user attached goes first, in the same call:
   `choose_effects.py screenshot "<path>" && PY scripts/choose_effects.py you`.
2. Claude reads only what the script prints: the shortlist, or the numbered words and the index. Never
   read any other effects guide or code. Never write effect text of your own: on screen go only the
   speaker's words. Brand looks, swipe, uninstall, countdown-flip and timeline only when the user
   names them. reel-frame is not available.

### You choose
The user is a busy business owner who is not technical. Give one plan they can approve as it is.
1. Ask the printed "How many effects?" window, then `choose_effects.py you <answer>`. Few, some and
   many are guides, never a reason to add filler.
2. Read ALL the numbered words before any pick. Work out, from those words only: the main message, the
   likely audience, the structure and the call to action. Never invent facts about the speaker or the
   audience. Write "not clear" when the words do not show it.
3. Pick moments that help the viewer understand: the hook, the main benefits or points, proof if the
   speaker gives it, and the call to action if there is one. Do not mark a list number just because it
   is there: show the point, when the point matters.
4. For each moment compare at least two effects in the index and take the one whose look matches the
   meaning of what is said. No effect is better than a weak one.
5. One `choose_effects.py pick` call with the whole list, as printed. Each reason is one short plain
   sentence about how it helps the viewer, with no effect names or technical words.
6. Before showing anything, review the whole list with the printed "Check before showing": repeats,
   large gaps, changed meaning, weak reasons. Read every "not", "no", "never", "stop" or "don't" near
   a pick: the screen must never say the opposite of the speaker, and a crossed out word must be one
   they reject. Improve or drop weak rows and run pick again (at most two more times). The same effect
   at most twice, unless the user asks (only then --repeat-ok NAME). A word marked ~ is unsure: pick
   another one (--unsure only when no other word works, and the table says unsure).
7. Show, in this order: "What I understood" (the four lines), the table exactly as printed, one line on
   anything you left out on purpose, the line about render time. Then the b-roll windows (see B-roll),
   then the "[Sounds]" window (see Sounds). After the sounds, show the plan again, then window "Use this plan?": "ok"
   (Approve this plan and render) or "Not yet". Changes under Other. A closed window is not "ok".
8. On "ok" (the button or typed): `review.py plan-ok && PY scripts/render.py`. It covers the cuts and
   every row. A change: keep every other row and run pick again with the whole new list. The user's own
   words, or an effect they name: after pick, `choose_effects.py add NAME --at 0:12 --text "..."` (pick
   replaces the list). Shorter title words only when the user types or approves them. Any change is
   shown again and needs a new "ok".

### I choose
Show the shortlist as printed. For each effect the user names:
`choose_effects.py add NAME --at 0:12 --text "line one|line two"`, all joined with &&. Leave out --at
or --text when the user gave none: the script takes the words from the transcript or says what is
missing. Show the result and the render time, ask b-roll (see B-roll), choose the sounds (see Sounds), then
window "Use this plan?" as above. Changes:
`choose_effects.py change 2 --at 0:20 --text "..."`, `remove 1` or `none`. If the script skips an
effect or removes symbols, say so as printed.

### Brand colour (the-bill or crayon-write in the plan)
The plan prints a "[Colour]" window. With a saved colour it prints a picture: read it and show it, then
ask "Keep" or "Change". On keep: `choose_effects.py colour keep`. A colour the user types (under Other):
`choose_effects.py colour "<exactly what they typed>"`. Never suggest, pick or change a colour yourself.

### Sounds (after the effects are chosen)
1. The plan prints each row's sound and the files in input/sounds. With files and no suggestion yet,
   it asks for one: for every row pick one of the listed files by number, or none, going by the file
   names and what the effect shows. ONE call: `PY scripts/choose_effects.py suggest "1=2" "2=none"`.
   It chooses nothing. Never a file that is not listed, never a link, never download one.
2. Show the printed table, then ask the "[Sounds]" window as printed: "Use these", "Change some", "No
   sounds", "Hear them first". Run the part after ->. "Change some": ask the printed "[Sound N]"
   questions (up to 4 per window), then ONE call `choose_effects.py sound "1=2" "2=none"` with every
   answer. A sound is chosen only by the user's answer.
3. A page link the user pasted: `PY scripts/sounds.py link 2 <their link>`. No files yet: show the
   printed steps and the search words table exactly as printed, then its window as printed (its
   question repeats the words). Only those search words; never say "above" for something not shown.
   After "I added sounds" run `choose_effects.py`.
4. Every change prints the plan again: show it and ask "Use this plan?" again.
5. A script says a sound is missing or changed: show that line and ask what to do. Never swap it.

## B-roll (Mode 2, after the effects, before the sounds and the ok)
The user's own clips from input/broll, full screen over the speaker. Never open a clip or any video:
go only by the printed file names, lengths and the stills sheet ("Stills sheet (read it)").
1. Ask the printed "[B-roll]" window: "You choose", "I choose" or "No b-roll" (empty folder: "I added
   clips" or "No b-roll"). Run its command.
2. Then the printed window with two questions, as printed: "[Placement]" ("With a word" or "At a time")
   and "[Clip sound]" ("Mute" or "Keep, lowered"). Never answer them yourself. ONE call with both.
3. You choose: read the sheet and ALL the numbered words. Place a clip only where it shows what is said,
   so the viewer understands better. No filler, each clip at most once. One `broll.py pick` call with the
   whole list, each with one short plain reason. I choose: the user names the clip and where:
   `broll.py add 2 --say "their words"` (or `--at 0:12` when placed at a time), all joined with &&.
4. Show the table and read and show the printed picture (each moment with its caption). Changes:
   `broll.py add`, `remove 1`, `place time`, `sound keep`. Each change shows the plan again and needs a
   new ok. A clip that is missing or changed: show that line and ask. Never use another clip.
5. Then `choose_effects.py`: sounds and colour as printed, then "Use this plan?" as above.

## 6. Render
1. render.py waits up to 9 minutes (still running: `render.py --wait`). It prints the summary,
   "Stills to look at" and one sentence on token use.
2. When it prints stills, read them all in one step. Say only what you saw: "I looked at 6 stills and noticed ...".
   Then say plainly: face and microphone overlap are not measured, so please check them when you
   watch. Never say a visual check passed, or that the face or microphone is clear or not covered.
   Only the summary's measured checks can pass. The position is the user's choice: never move it.
3. Show the summary and the token sentence as printed. Tell the user to open the video in their
   normal video player.
4. If it was a quick draft (the user's setting): ask "Yes, full video" or "Not yet". On yes:
   `render.py --full`. It prints no new stills: say you looked at the draft, not the full video.

## Fix rounds
The user sends all fixes in one message, with times from the finished video.
`find_cuts.py --where 0:12` shows what is there. Word fixes go back through gate 1, cut and
effect fixes through gate 2. Render once.

## Always
- Captions are one line (scripts fit them). Plain-word setting changes: `choices.py set "N value"`.
- config/style.json holds only the user's choices. Never write numbers or presets into it.
- Never invent results or proof. Never use a reference clip's footage. Ask about b-roll only with the
  printed window (Mode 2), and only the user's own clips from input/broll.
