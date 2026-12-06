# Our copy of Vibha's video effects

Original: https://github.com/Vibha-Ramprakash/claude-video-effects, commit a6c05c5.
MIT License, Copyright (c) 2026 Vibha Ramprakash (see LICENSE in this folder).
The fonts keep their own licences (fonts/*.txt). The models keep theirs (models/NOTICE.md).

Only these files were copied: scripts/fx.py, fonts/, models/, LICENSE.
The licence text for the Apache 2.0 model was added as models/LICENSE-Apache-2.0.txt.

## Every change to scripts/fx.py

Each one is marked "AYO CHANGE" and its number in the file. A notice was added at the top.

1. Person tracking runs the same model with OpenCV. mediapipe is not used, because it sends
   usage data to Google.
2. Video output: BT.709 colours, preset veryfast at CRF 14, sound copied. The original used
   preset medium at CRF 17, re-encoded the sound and set no colour tags.
3. headline-box: the headline stays in the upper third.
4. backdrop-word: the word stays in the upper third.
5. todo: bigger text, wider card, centred in the upper third. No built-in "TO DO" title and
   counter. A title shows only when one is given.
6. broll-split: the sticker shows only when text is given. The original always drew sample text.
7. comment-box: the small round picture shows the first letter of the user's own handle, not a
   fixed letter.
8. the-bill: about twice as large, a header in the user's brand colour (its first line, in white
   or black, whichever reads better), and every line shown: smaller text, then a wrap at a
   space. Never smaller than a quarter of the video's height. A wider printer slot.
9. crayon-write: the user's brand colour, a thick outline in white or black, a thicker
   underline, and the crayon in the same colour.

The effects still hold their original sample text as code defaults. The editor never lets them
show: scripts/effects/catalog.py requires the user's own text, and refuses effects that cannot
work without it.
