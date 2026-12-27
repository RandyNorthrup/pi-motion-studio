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
| [`lightshow/forms.py`](motion_studio/lightshow/forms.py), [`paths.py`](motion_studio/lightshow/paths.py) | Ready shapes and letters as outlines, and the paths of zones that move |
| [`lightshow/shows`](motion_studio/lightshow/shows) | The ready shows, and what they are made with |
| [`lightshow/stage.py`](motion_studio/lightshow/stage.py), [`compose.py`](motion_studio/lightshow/compose.py) | Run the layers, measure what they cost, and draw them on the zones |
| [`lightshow/effects.py`](motion_studio/lightshow/effects.py), [`rack.py`](motion_studio/lightshow/rack.py) | All effects as pieces of a shader, and how they are joined into few passes |
| [`lightshow/drive.py`](motion_studio/lightshow/drive.py), [`mixer.py`](motion_studio/lightshow/mixer.py) | What moves a knob by itself, and the crossfader |
| [`lightshow/finder.py`](motion_studio/lightshow/finder.py) | Finds zones with a camera or a photo |
| [`lightshow/parameters.py`](motion_studio/lightshow/parameters.py) | Every control under a path such as `/layer/1/opacity`, for controllers and other programs |
| [`lightshow/canvas.py`](motion_studio/lightshow/canvas.py), [`engine.c`](motion_studio/lightshow/engine.c) | Draw a visual |
| [`lightshow/ears.py`](motion_studio/lightshow/ears.py) | Finds the audio inputs and listens to one of them |
| [`lightshow/desk.py`](motion_studio/lightshow/desk.py), [`mapdesk.py`](motion_studio/lightshow/mapdesk.py) | Game controller, keyboard, mouse, and the menus on the projection |
| [`lightshow/sounddesk.py`](motion_studio/lightshow/sounddesk.py), [`effectdesk.py`](motion_studio/lightshow/effectdesk.py), [`showdesk.py`](motion_studio/lightshow/showdesk.py), [`shapepicker.py`](motion_studio/lightshow/shapepicker.py), [`keypad.py`](motion_studio/lightshow/keypad.py), [`helpsheet.py`](motion_studio/lightshow/helpsheet.py) | The larger screens there: sound, effects, ready shows, shapes, typing, and what every button does |
| [`web`](motion_studio/web) | The controls and their server |
| [`lightshow/sync`](motion_studio/lightshow/sync) | One steady beat for the show, and a module for everything that may give it. [docs/SYNC.md](docs/SYNC.md) names the protocols |
| [`lightshow/osc.py`](motion_studio/lightshow/osc.py), [`touchosc.py`](motion_studio/lightshow/touchosc.py) | Control over OSC, and the layout for TouchOSC |
| [`link`](link) | The app that sends the sound of a computer |

A new setting is one line in `SETTINGS` of `studio.py`. The server accepts it from there, saves it, and knows its default.

A new button of the controller or the keyboard, or a new gesture of a finger, also gets its line in `helpsheet.py`, so that the help stays true. Hints on the projection come from `Inputs.say`, which knows what somebody has used last.

Names of visuals go through `polite.py` before anybody sees them. Its two lists are the only place for rude words.

## Screens and pictures

`tests/test_layout.py` measures every screen on the projection: no text may be cut off, run over another or be too small to read from the back of a room.

`python scripts/screenshots.py` takes the pictures of the [guide](https://github.com/RandyNorthrup/pi-motion-studio/wiki) and of the README from the real screens, with invented names. It needs a PC with OpenGL ES 2, Microsoft Edge or Chrome, and `pip install playwright`. The guide is a repository of its own:

```bash
git clone https://github.com/RandyNorthrup/pi-motion-studio.wiki.git ../pi-motion-studio.wiki
python scripts/screenshots.py projection ../pi-motion-studio.wiki/images
python scripts/screenshots.py page ../pi-motion-studio.wiki/images
python scripts/screenshots.py art docs
python scripts/screenshots.py readme ../pi-motion-studio.wiki/images
```

## A new audio input

Write a class with `input`, `works`, `heard`, `listen(dt)` and `close()` in [`lightshow/sources.py`](motion_studio/lightshow/sources.py). `listen` returns the newest 1024 frames of 44.1 kHz stereo at once and never waits. Let `Ears` find it and open it.

## Keeping 60 frames per second

A Raspberry Pi 3 has about 16 ms for each frame, on one slow core and a small graphics chip.

- Reading textures is the bottleneck of the graphics chip. A full-screen picture costs almost 3 ms, one of half the size about half of that.
- Everything that may wait, such as the memory card, Bluetooth or the compiler of the shaders, belongs on another thread, or into small steps.
- Another thread is not enough for a long calculation in Python, because only one thread runs at a time. It pauses by itself with [`pace.easy()`](motion_studio/pace.py). `python scripts/bench_studio.py` measures what the Python of a frame, of OSC, of the page and of everything that happens now and then costs, without a display and in less than a minute. A fast PC needs about a twelfth of the time of a Raspberry Pi 3. With the folder of another version behind it, it measures that one, so that you can compare the two.
- Neighboring draws from one image are combined into one call, so what belongs together belongs into one image.
- Try it on the device: the controls display the frame rate and the temperature. `python3 scripts/bench_layers.py` measures there what layers, sizes and the parts of a frame cost, while the studio is stopped. `--only outlines` runs a single part of it in less than a minute. `python3 scripts/bench_effects.py` does the same for effects, `--quick` in about a minute, and `--hidden` without a display. `python3 scripts/bench_shows.py` plays every ready show for some seconds and tells how smoothly it runs, `--only wedding techno` only those two.

[docs/ROADMAP.md](docs/ROADMAP.md) tells what is planned.

## A new effect

An effect is one entry in `KINDS` of [`lightshow/effects.py`](motion_studio/lightshow/effects.py): a name, a group, a sentence about it, up to four knobs from 0 to 1, and a few lines of GLSL. The page, the projection and OSC find it by themselves. The beginning of the file explains the four ways to work. Prefer `color` and `place`, which share a pass with their neighbors, and look at as few places of the picture as possible.

## A new ready show

A ready show is one function in [`lightshow/shows/occasions.py`](motion_studio/lightshow/shows/occasions.py) or [`stages.py`](motion_studio/lightshow/shows/stages.py). `@show(key, title, about, ...)` above it gives the show its name and the words that it asks for. The function gets a `Draft` ([`parts.py`](motion_studio/lightshow/shows/parts.py)) and those words, and draws on a stage of 16 × 9: layers of color or visuals, then shapes, letters and lines, each with its movement in bars or seconds, then effects. `scene` adds the parts of the evening, each with a family of visuals from [`visuals.py`](motion_studio/lightshow/shows/visuals.py). What comes out passes through the same checks as everything that a phone sends. Add the key at the end of `ORDER` in [`__init__.py`](motion_studio/lightshow/shows/__init__.py), because the numbers of the shows are also their OSC numbers. Then `python scripts/capture_shows.py key` takes its picture. The menu, the page and OSC find the show by themselves. `tests/test_shows.py` checks each show: that a Raspberry Pi 3 can play it, that nothing flashes more than three times in a second, that long names fit, and that it does not look like another one. Give a show one idea that people recognize from across a room, and look at it with nothing typed, with a long name and with accents.
