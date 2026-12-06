# ayo-on-code-editor

Version 1.0

If this editor helps you, please click the Star button at the top of this GitHub page.
It helps other people find it.

A free folder that edits talking-to-camera videos with Claude. You put in a video of
yourself talking. You get back a vertical 1080x1920 short with captions, and effects
if you want them, ready for TikTok, Reels or Shorts.

New here? Read [START-HERE.md](START-HERE.md).

## Download

Download the zip only from the official link: <https://drive.google.com/file/d/1YzG9tVrDMlI1sZ8CEyKFmzm1THvfle8i/view>.
Copies from anywhere else may be changed or unsafe. The zip from this link opens straight
into the editor's folder.

If you use GitHub's green Code button, then Download ZIP, you get a folder inside a folder.
Open the INNER folder, the one that has CLAUDE.md in it, in Claude. If CLAUDE.md is not
directly inside the folder you opened, the skills will not work.

## Where to put your video

Put the video you want to edit in one of these two places:

- the editor's folder itself (the folder you opened in Claude, the one with CLAUDE.md in it), or
- the input/raw folder inside it.

Then type: edit my video

A video you put in the editor's folder is moved into input/raw for you. If you put in more
than one, Claude asks which one to edit. Finish one video before you put in the next: an
edit that is not done yet comes first. Do not put it in the output or input/broll folders:
output is for finished videos, and input/broll is for your b-roll clips.

## What it does

- Cuts the long pauses, and the mistakes and retakes you agree to cut. It never cuts
  inside a word.
- Adds captions, one line at a time, in the colours and position you pick.
- Asks you to check names and unclear words before captions are made, and shows you
  the cut plan before it renders.

If you choose "Clean edit + effects":

- A few effects, such as a headline, a checklist, a zoom or a split screen with your
  screenshot. You approve each one, its words and its time before the render.
- A sound at the start of an effect, only if you want one. You download the sounds yourself.
  Claude suggests one of your files per effect; you hear them, then use them, change some, or
  choose No sounds. This editor ships no sound files.
- Your own b-roll clips, if you want them: short clips you recorded, shown full screen for a
  few seconds while your voice keeps playing.
- Words on screen come only from you. No sample text.
- Effects add about 10 to 20 minutes to the render, or more for long videos.

That is all it promises. It does not add music.
More features may come later as paid packs.

## What you need

- A paid Claude plan (Pro or higher) and the Claude desktop app. Free accounts cannot use it.
- Windows first: Windows 10 or 11 (tested on Windows 11). Apple Silicon Macs are in
  BETA (less tested).
- Intel Macs and Linux are not supported yet.
- On first use, Claude checks the computer and offers to install Python, FFmpeg and
  the speech model. Nothing is installed without your yes.

## Privacy

Your videos and settings stay on your computer.
Transcription and effects run on your computer. Your video is never uploaded. The effects
track you with OpenCV. Google's mediapipe is not used, because it sends usage data.
Claude sees only
short text from the scripts (for example the words it needs you to check and the cut
plan) and a few small still pictures from your video.

## Credits

- [claude-video-effects](https://github.com/Vibha-Ramprakash/claude-video-effects) by
  Vibha Ramprakash (MIT): all the effects. Our copy, her licence and the list of our changes
  are in scripts/effects/vibha. Her fonts keep their own licences (SIL Open Font License,
  Apache 2.0 for Permanent Marker).
- The YuNet face model from [OpenCV Zoo](https://github.com/opencv/opencv_zoo) (MIT) and
  the MediaPipe Selfie Segmenter model by Google (Apache 2.0).
- [OpenCV](https://opencv.org) (Apache 2.0) and [Pillow](https://python-pillow.org)
  (MIT-CMU), added by setup only for effects.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and
  [CTranslate2](https://github.com/OpenNMT/CTranslate2) (MIT) for transcription.
- [Whisper](https://github.com/openai/whisper) speech models by OpenAI (MIT), in the
  conversions by SYSTRAN.
- [FFmpeg](https://ffmpeg.org) for cutting and rendering. It is installed separately
  and is not part of this folder.
- [Poppins](https://github.com/itfoundry/Poppins) font (SIL Open Font License, see
  assets/fonts/OFL.txt).
- The other Python packages listed in requirements.txt (PyAV, NumPy, ONNX Runtime,
  tokenizers, Hugging Face Hub, tqdm), each under its own open licence.

## Licence

Free to use under the Ayo on Code Free Licence. See [LICENSE](LICENSE). The parts in
scripts/effects/vibha are not ours and keep their own licences.

Need help, or want me to edit your videos for you? Message me on
https://wa.me/2349012800055?text=Hi%20Ayo%2C%20I%20got%20your%20video%20editor
The free editor does not include one-to-one support.
