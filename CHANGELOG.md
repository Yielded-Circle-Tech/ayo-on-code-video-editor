# Changelog

## Next version (not released)

- Each new video asks the kind of edit: clean edit, or clean edit + effects.
- Effects by Vibha Ramprakash (MIT). At the cut plan: the editor chooses (few, some or many, by
  what you say), you name them, or none. You see one plan and say ok or change rows. Your ok covers
  every effect, its words and its time.
- On-screen words are your own words, with matching numbers. A title keeps your whole sentence.
- Each effect starts just before its key word. After a render, the real starts are measured.
- Words you approved earlier are shown again and asked about before they are reused.
- No sample text. Emoji and symbols are removed from effect text, and shown to you.
- Your own sounds: put downloaded sound effects in input/sounds. Claude suggests one of your files
  per effect in a table; one window: Use these, Change some (one question per effect), No sounds, or
  Hear them first. Nothing is chosen before your answer. Each change needs a new ok. A missing or changed file stops the edit. Sounds
  play under your voice. The editor ships no sound files and makes no sounds.
- Captions move to the seam during a split screen.
- Setup asks before adding effects (about 50 MB). mediapipe is not used.
- The question is now "What kind of edit do you want?". Anything else typed: only these two are ready.
- A soft first or last word is no longer cut, and a word's fading end is no longer cut at a join.
  Noise (fans, hum, a noise gate's flicker) is no longer taken for speech. A word under the noise is
  kept from its transcript time, and the plan asks you to listen.
- Your name list no longer makes the speech model write names over silence. Words it still writes
  where there is no voice, with an unsure guess, are left out and listed. Any of them can be put back.
- A word you delete in the words review is asked again at the cut plan: cut its sound, or keep it.
  Broken-off starts ("sh- shoes") are asked like retakes.
- The cut plan shows every question and every line, never cut short. Each question carries its own
  words. No ok while any question is unanswered. Every word change is shown, however many.
- the-bill is about twice as large, with a header in your brand colour, and shows every line (smaller
  text, then a wrap at a space, never a cut word). crayon-write writes in your brand colour with a
  thick outline. You choose the colour once (it is saved); each video shows it and asks keep or change.
  Text on it is white or black, whichever reads better (at least 4.5 to 1).
- Each video shows your saved caption position and look on a still from that video, and asks keep or
  change. In the same window it asks the speed: keep yours, or pick another. No ok and no render before
  both answers. A later change to the captions or the speed needs a new ok.
- Joins no longer clip a soft start or a fading end ("sees") under a fan, hum or generator: the high
  sounds are measured too, where those rooms are quiet. A word's two sound pieces are never split.
- A long pause is shortened even when the transcript's word time runs into it or a breath sits in it.
  A pause kept whole because a protected word follows is named in the plan, with its time.
- The checks after a render read the finished sound itself, so a lost word or a long pause is still
  caught with "Even it out" on. Long pauses are measured the way the plan measures them.

## v1.0.0 (2026-11-23)

First release. Windows first, Apple Silicon Macs in BETA.

- Edits a talking-to-camera video into a vertical 1080x1920 short.
- Cuts long pauses and the retakes you agree to cut, never inside a word.
- One-line captions in your own colours, position and size.
- You check names and unclear words first, then approve the cut plan, before any render.
- Settings asked once, as clickable questions (or one typed message). Change them later in plain words.
- Transcription runs on your computer. Setup asks before installing anything.
- Ayo on Code Free Licence. Shared as a zip, not open source.
