# Visuals and font

| What | Where | Source and terms |
|---|---|---|
| The six visuals that come with the studio | `assets/lightshow` | Written for this project. `scripts/capture_visuals.py` takes their pictures |
| Noise, discs and plates | `lightshow/canvas.py`, `gfx.py` | Computed. Part of this project |
| Lettering | `assets/fonts`, on the projection and in the controls | [Barlow Semi Condensed](https://fonts.google.com/specimen/Barlow+Semi+Condensed) by Jeremy Tribby, [SIL Open Font License 1.1](../motion_studio/assets/fonts/OFL.txt). `scripts/build_letters.py` draws `letters.png` from it |

The large collection that the controls download is made with `scripts/import_presets.py` from presets that people have written for MilkDrop. Every visual keeps the name its author has given it.
