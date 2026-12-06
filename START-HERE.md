# Start here

This folder turns a video of you talking to the camera into a short vertical video
with captions, and effects if you want them. Claude does the work with you, step by
step, in plain English.

## Before you start

- You need a paid Claude plan (Pro or higher). Free accounts cannot use it.
- It works on Windows computers.
- It also works on Apple Silicon Macs (BETA, less tested). If something breaks on a
  Mac, please say so, and tell us what the message said.
- Intel Macs and Linux are not supported yet.

## Download

Get the zip from the official link below. It opens straight into the editor's folder.

If you use GitHub's green Code button, then Download ZIP, you get a folder inside a folder.
Open the INNER folder, the one that has CLAUDE.md in it, in Claude. If CLAUDE.md is not
directly inside the folder you opened, the skills will not work.

## First time

1. Download the zip and extract all (right-click the zip, then Extract All).
   Official link only: <https://drive.google.com/file/d/1YzG9tVrDMlI1sZ8CEyKFmzm1THvfle8i/view>. Copies from anywhere else may be changed or unsafe.
2. Open the Claude desktop app. Click the Code tab, then choose the extracted folder.
3. Claude asks if you trust this folder. Say yes ("Trust this folder").
4. Click the model name under the message box and pick Sonnet.
5. Claude checks your computer and asks before it installs anything. Say yes if you agree.
6. Claude also asks about effects. Say yes to add them (about 50 MB to download).

## Each video

1. Put your video in the folder input/raw.
2. Type: edit my video
3. Pick the kind of edit: "Clean edit" (cuts and captions) or "Clean edit + effects".
4. Answer Claude's questions. Your finished video goes into the output folder.
   Open it in your normal video player.

With effects, you choose before the render: let the editor propose a few, name your
own, or none. Nothing is added without your yes. The words on screen are only yours.
For a split screen, give Claude your own screenshot.

## Your own sounds (optional)

The editor has no sounds of its own. To use sounds with effects:

1. Open <https://pixabay.com/sound-effects/> in your browser and pick the sounds you like.
   If your folder is still empty when you choose effects, Claude shows what to search for
   for each effect (like "whoosh" or "camera shutter"). You listen and pick the download.
2. Download them and move the files into the folder input/sounds. Make the folder if it is
   not there yet. File types that work: .mp3 .wav .m4a .ogg .flac
3. Optional: keep each sound's page link. Tell Claude, for example: "sound 1 came from" and
   paste the link. It is saved in input/sounds/links.txt.
4. When you choose effects, Claude suggests one of your sounds for each effect, in a table.
   Click "Hear them first" to listen, then "Use these", "Change some" or "No sounds".

A sound starts with its effect, lasts at most 3 seconds, and is mixed under your voice. If a
chosen file is moved or changed, the edit stops and asks you. Check the licence on Pixabay
yourself: <https://pixabay.com/service/license-summary/>

## Your own b-roll clips (optional, with "Clean edit + effects")

B-roll is a short clip of your own that shows what you talk about (your shop, a product,
your hands at work). It covers the screen for a few seconds while your voice keeps playing.

1. Record the clips on your phone. Give each file a name that says what it shows, like
   packing-orders.mov. Claude never opens your videos: it goes by these names and a sheet
   of stills the editor makes.
2. Put the files in the folder input/broll. Make the folder if it is not there yet.
3. At the cut plan, choose "You choose", "I choose" or "No b-roll". Then choose how clips are
   placed (with a word you say, or at a time) and their sound ("Mute", or "Keep, lowered" under
   your voice). You see a still of each moment, with its caption, before you say ok.

Captions always stay on top of a clip. A clip never plays during an effect.

A 2-minute video takes about 10 minutes. Effects add about 10 to 20 minutes, or more for
long videos. Keep the laptop plugged in, do not let it sleep, and close big apps like
Chrome.

Start one new chat for each video. It keeps things fast.

If you move or rename this folder, say: set up the editor

## How to update

1. Download the new zip from the same official link.
2. Unzip it into a NEW folder. Keep your old folder for now.
3. Copy these from the old folder into the same places in the new folder:
   - config/style.json and config/words.txt (your settings and name fixes), if they are there
   - everything in input/sounds (your sounds)
   - everything in input/broll (your b-roll clips)
4. Open the new folder in Claude and type: /ayo-setup
   Do this once. It checks the new folder.
5. Your finished videos stay in the old folder's output folder. Keep them, or move them.

Your video stays on your computer. Claude only sees short text and a few small pictures.

Need help, or want me to edit your videos for you? Message me on
https://wa.me/2349012800055?text=Hi%20Ayo%2C%20I%20got%20your%20video%20editor
The free editor does not include one-to-one support.
