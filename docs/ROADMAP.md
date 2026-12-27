# Roadmap

What the studio is to learn next, in the order in which it is planned. Nothing here has a date, and the order may change. If you miss something, please [open an issue](https://github.com/RandyNorthrup/pi-motion-studio/issues).

Four rules hold for every stage:

- A Raspberry Pi 3 Model B+ keeps showing 60 frames per second. What is not used costs nothing.
- Everything can be done from a phone, with a game controller at the projection, and over OSC.
- No menu appears on the projection while the show is live.
- **Defaults** also resets what is new, and Undo takes it back.

## 1. Effects and the crossfader: done

- 68 effects in eight groups: color, blur and light, bend, mirror and repeat, retro, trails, beat, and cut out. Up to six for each layer, and six for everything.
- Each knob can move by itself: with the beat, in time, or with the bass, the mids, the treble or the volume.
- A crossfader between the layers of side A and those of side B, by hand or by itself.
- Eight ways to mix a layer with those below it.
- The page **Effects** of the controls, a column at the projection, and a page in the layouts for TouchOSC.

`python3 scripts/bench_effects.py` tells what each effect costs on a device.

Also done: 26 [ready shows](../README.md#ready-shows) for parties, celebrations and concerts. More of them are welcome, and [CONTRIBUTING.md](../CONTRIBUTING.md#a-new-ready-show) tells how one is made.

## 2. A grid of clips, and scenes in time

- A grid with a column for each layer: touch a field, and the layer plays that visual, film, picture or setlist.
- Scenes: a whole row, or a saved mapping, starts with one touch.
- Changes wait for the next beat, bar or four bars if you want that, and the field that waits blinks.
- Scenes keep their effects, the sides of the crossfader and what moves the knobs.
- The grid on game controllers, on TouchOSC and on the page.

## 3. More to show

- Patterns that need no file: stripes, gradients, noise, tunnels, particles, each with knobs like an effect. Also those in the open ISF format, as far as the graphics chip can run them.
- Text that runs, blinks or counts down, in the fonts of the studio.
- A webcam as a layer, with all effects.
- Films: start, stop, speed, a loop between two points, and jumps with the beat.

## 4. More to play with

- **Learn** for MIDI controllers and keyboards: choose a control on the page, move a fader or press a key, and the two belong together. Lamps of the controller follow the studio.
- Ready assignments for some common controllers.
- DMX as an input, over Art-Net or sACN, so that a light desk moves the show like any other lamp.

## 5. More ways out

- Pixels: strips and panels of LEDs get their colors from places in the picture, over Art-Net or sACN.
- Curved walls: a grid of points for each zone in place of its four corners.
- Two projectors side by side, with soft edges that become one picture.
- A test card for focus, corners and colors.
- Recording of a show, at a size that the Raspberry Pi can keep up with.
- An autopilot that changes visuals, effects and scenes by itself, as wild or as calm as you set it.
