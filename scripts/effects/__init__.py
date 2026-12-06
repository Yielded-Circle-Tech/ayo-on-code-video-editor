"""Effects for "Clean edit + effects".

catalog.py   what each effect needs, so no sample text is ever shown
plan.py      which effects, when, with what words (part of the plan approval)
stage.py     the render steps: effects on the cut video, captions on the seam (sounds: ../sounds.py)
vibha/       our copy of Vibha's video effects (MIT), see vibha/CHANGES.md
Order of a render: cut, effects, sounds, captions.
"""
