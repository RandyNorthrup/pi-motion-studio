# Visuals, font and pictures

| What | Where | Source and terms |
|---|---|---|
| The six visuals that come with the studio | `assets/lightshow` | Written for this project. `scripts/capture_visuals.py` takes their pictures |
| Noise, discs and plates | `lightshow/canvas.py`, `gfx.py` | Computed. Part of this project |
| Lettering | `assets/fonts`, on the projection and in the controls | [Barlow Semi Condensed](https://fonts.google.com/specimen/Barlow+Semi+Condensed) by Jeremy Tribby, [SIL Open Font License 1.1](../motion_studio/assets/fonts/OFL.txt). `scripts/build_letters.py` draws `letters.png` from it |
| Letters and numbers for the mapping | `assets/forms.json` | Outlines of [Barlow ExtraBold](https://fonts.google.com/specimen/Barlow), the same family and license. The Hebrew letters are those of [Heebo](https://fonts.google.com/specimen/Heebo) by the Heebo Project Authors, [SIL Open Font License 1.1](../motion_studio/assets/fonts/OFL-Heebo.txt). `scripts/build_forms.py` makes them |
| Ready shapes | `assets/forms.json` | Drawn for this project by `scripts/build_forms.py` and `scripts/festive_forms.py` |
| Pictures of the ready shows | `assets/shows` | Taken from the real shows by `scripts/capture_shows.py`, with invented names |
| Banner, social card and pictures of the screens | `docs`, and the wiki | Made for this project by `scripts/screenshots.py`, with real visuals and invented names |

The large collection that the controls download is made with `scripts/import_presets.py` from presets that people have written for MilkDrop. Every visual keeps the name its author has given it.

The number of a visual is its row in that collection. People write these numbers down and search for them, so a new version of the published collection must keep the numbers that there are, and only add new ones at the end.
