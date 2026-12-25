# Contributing

## Checks

```bash
pip install -r requirements-dev.txt
ruff check motion_studio scripts tests
bandit -r motion_studio -c pyproject.toml -ll
python -m pytest
```

CI runs the same. The tests draw with the real renderer in a hidden window. Without OpenGL ES 2 those tests are skipped. On a Linux machine without a display, use `xvfb-run -a python -m pytest`.

For the app in [`link`](link), which needs Rust:

```bash
cargo clippy --all-targets -- -D warnings
cargo test
```

## Where things are

| | |
|---|---|
| [`app.py`](motion_studio/app.py) | The display loop and the start of everything else |
| [`studio.py`](motion_studio/studio.py) | What all parts share, and the table of everything that can be set |
| [`lightshow/show.py`](motion_studio/lightshow/show.py) | Chooses visuals, and leads from one to the next |
| [`lightshow/player.py`](motion_studio/lightshow/player.py), [`setlist.py`](motion_studio/lightshow/setlist.py) | What every stream of visuals can do, and one that follows a timeline |
| [`lightshow/mapping.py`](motion_studio/lightshow/mapping.py) | Layers, zones, setlists and their file: nothing but data that has been checked |
| [`lightshow/stage.py`](motion_studio/lightshow/stage.py), [`compose.py`](motion_studio/lightshow/compose.py) | Run the layers, measure what they cost, and draw them on the zones |
| [`lightshow/finder.py`](motion_studio/lightshow/finder.py) | Finds zones with a camera or a photo |
| [`lightshow/parameters.py`](motion_studio/lightshow/parameters.py) | Every control under a path such as `/layer/1/opacity`, for controllers and other programs |
| [`lightshow/canvas.py`](motion_studio/lightshow/canvas.py), [`engine.c`](motion_studio/lightshow/engine.c) | Draw a visual |
| [`lightshow/ears.py`](motion_studio/lightshow/ears.py) | Finds the audio inputs and listens to one of them |
| [`lightshow/desk.py`](motion_studio/lightshow/desk.py), [`mapdesk.py`](motion_studio/lightshow/mapdesk.py) | Game controller, keyboard, mouse, and the menus on the projection |
| [`web`](motion_studio/web) | The controls and their server |
| [`lightshow/sync`](motion_studio/lightshow/sync) | One steady beat for the show, and a module for everything that may give it. [docs/SYNC.md](docs/SYNC.md) names the protocols |
| [`lightshow/osc.py`](motion_studio/lightshow/osc.py), [`touchosc.py`](motion_studio/lightshow/touchosc.py) | Control over OSC, and the layout for TouchOSC |
| [`link`](link) | The app that sends the sound of a computer |

A new setting is one line in `SETTINGS` of `studio.py`. The server accepts it from there, and saves it.

## A new audio input

Write a class with `input`, `works`, `heard`, `listen(dt)` and `close()` in [`lightshow/sources.py`](motion_studio/lightshow/sources.py). `listen` returns the newest 1024 frames of 44.1 kHz stereo at once and never waits. Let `Ears` find it and open it.

## Keeping 60 frames per second

A Raspberry Pi 3 has about 16 ms for each frame, on one slow core and a small graphics chip.

- Reading textures is the bottleneck of the graphics chip. A full-screen picture costs almost 3 ms, one of half the size about half of that.
- Everything that may wait, such as the memory card, Bluetooth or the compiler of the shaders, belongs on another thread, or into small steps.
- Neighboring draws from one image are combined into one call, so what belongs together belongs into one image.
- Try it on the device: the controls display the frame rate and the temperature. `python3 scripts/bench_layers.py` measures there what layers, sizes and the parts of a frame cost, while the studio is stopped. `--only outlines` runs a single part of it in less than a minute.
