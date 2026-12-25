# Motion Studio

[![CI](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml)
[![CodeQL](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)](LICENSE)

Visuals for performers. A Raspberry Pi listens to your music, from a cable, a phone, a computer or a microphone, and turns it into moving pictures on a projector. You lead the show with a phone, a game controller, a keyboard or a mouse, and your audience sees nothing but the visuals.

![Visuals of Motion Studio](docs/screenshots/visuals.jpg)

The interactive games that were part of version 3 have a home of their own: [Motion Games](https://github.com/RandyNorthrup/pi-motion-games). Both can be installed on the same Raspberry Pi: `sudo systemctl start motion-games` or `motion-studio` switches between them.

## The show

| | |
|---|---|
| **Hold** | One visual stays on for good, also after a restart, until you choose another. |
| **Loop** | The visuals follow each other in the order of the library, each for 5 seconds to 10 minutes. |
| **Shuffle** | The same in random order. Every visual comes once before any comes twice. |

Loop and Shuffle take all visuals, only the best, or only your favorites. Every visual grows out of the picture of the one before, so nothing jumps. Or choose another transition: a fade, a cut, or through black. Visuals with strobing light are left out unless you allow them, because flashes can cause seizures.

**Live** keeps the projection clean: no notes and no pointer, and menus only open after their button has been held for a second. **Blackout** fades to black and back, while the show goes on behind it. **Fade out** does the same slowly, for the end of a set.

![The controls on a phone](docs/screenshots/controls.jpg)

## Mapping

Put visuals on the things in your room: a wall seen from the side, a screen, a drum, the front of a DJ table. Open **Mapping** in the controls, or press <kbd>M</kbd> on a keyboard at the Pi, and choose **Zones**.

![The Mapping page with zones on a picture of the room](docs/screenshots/mapping.jpg)

- **Zones** are places on your stage: rectangles, ellipses and polygons. Drag their corners until they fit, with the light on the wall as your guide. A rectangle keeps the right perspective, as a poster does that you see from the side. A zone can have a soft edge, turn or mirror its picture, or cover everything around it instead.
- **Layers** are the pictures that play at the same time. Each shows the show, one visual, a setlist, a picture, a film, a color or a black mask, with its own opacity and way of mixing. A zone can show several layers, and a layer can be on several zones, either whole on each of them or as one large picture behind all windows.
- **Setlists** are timelines. Every part is a visual that you choose, or a shuffle of all, the best, your favorites or your own selection. Each lasts for a time, for a number of bars, or until you press Next, and begins with a melt, a fade, a cut or through black. Every layer can have its own setlist.

Everything can be undone, and a mapping can be saved for each place where you play.

**Find shapes** does the first part of the work. With a camera at the Raspberry Pi the projector shows stripes for half a minute, and the studio works out what stands where. It measures how far away things are, so it finds a white box in front of a white wall too. Without a camera, take a photo of the projection with your phone: that is enough for a flat wall and what hangs on it. The studio then proposes zones on a picture of your room, and you choose.

**How many layers?** That depends on the visuals, so the studio measures it all the time and shows it as **Load**. If it gets close to the limit, layers get fewer points, and then take turns to move, before any frame is late. One layer too many is refused with the reason. A Raspberry Pi 3B+ shows three hard visuals at once with 55 frames in a second. Pictures, colors and masks cost very little, and so does one layer on many zones.

At the projection, the same can be done with a controller, a keyboard or a mouse:

| | Controller (Xbox / PlayStation) | Keyboard | Mouse |
|---|---|---|---|
| Move the zone or the corner | Left stick | W A S D | Drag |
| Turn and scale the zone | Right stick | Q, E and +, − | |
| Next corner, next zone | X, Y / Square, Triangle | C, V | Click |
| What the strip shows | Cross pad and A / Cross | Arrows and Enter | Click, wheel |
| Zones, Layers, Mapping | LB, RB / L1, R1 | Tab | Click |
| Undo, redo | In the strip | Z, Y | In the strip |
| New, delete | In the strip | N, Delete | In the strip |
| Close | B / Circle | Esc | Right click |

The lines and handles never appear while the show is live.

## Audio inputs

The studio finds everything that can give it music and takes the best by itself. Choose another one in the controls, or in the bar on the projection. It also finds out how loud the music is, so there is no level to set.

| Input | What to do |
|---|---|
| **Line**, from a mixer, a player or an instrument | Plug a USB audio interface or a recorder with a USB port into the Raspberry Pi, and the cable into that. The round jack of the Raspberry Pi itself is an output only. |
| **Phone**, with Bluetooth | Tap **Connect a phone** in the controls, under **System**, and choose the studio in the Bluetooth settings of the phone. Whatever it plays moves the visuals and comes out of the headphone jack or HDMI of the Raspberry Pi, or stays silent. |
| **Computer**, over the network | Start [Motion Studio Link](#motion-studio-link) on it. |
| **Microphone** | The one of any webcam is enough. A better microphone takes its place as soon as it is plugged in. |

Without any of them the visuals move to a tune of their own.

### Motion Studio Link

A small app for Windows, macOS and Linux that sends the sound of a computer to the studio, whatever plays it. The sound goes straight from the computer to the Raspberry Pi, uncompressed, and nothing has to be set up: no address, no virtual sound card.

1. Get it from the [latest release](https://github.com/RandyNorthrup/pi-motion-studio/releases/latest) and start it.
2. Connect the computer to the Raspberry Pi with a network cable, or join the same network or the hotspot of the studio.
3. The app shows the studio. Click **Connect**. The first time, choose the computer as audio input in the controls of the studio. From then on it is known.

A cable gives the shortest way. [link/README.md](link/README.md) has details for each system.

## In time with your set

The studio hears the tempo in the music and changes visuals on the first beat of a bar. It gets even closer if something in your set tells it the beat:

- **DJ players and mixers** with Pro DJ Link (Pioneer DJ, AlphaTheta) or StagelinQ (Denon DJ, Numark), over their network
- **VirtualDJ**, and other programs with OS2L
- **Ableton Link**, which most music programs have
- **MIDI clock**, from a cable or from a computer with Motion Studio Link
- **You**: tap **Tap** in the controls, or <kbd>T</kbd> on a keyboard at the Pi

It takes the best of them by itself. The panel **Beat** shows the tempo and where it comes from.

[docs/SYNC.md](docs/SYNC.md) explains each of them, and which gear has been tested. Players, controllers and MIDI devices have not been yet, so please tell how it went.

## TouchOSC

![The TouchOSC layout on a tablet](docs/screenshots/touchosc-tablet.jpg)

A finished control surface for the app [TouchOSC](https://hexler.net/touchosc), with everything for the show: visuals, favorites, layers, zones, setlists, scenes, beat, fade and blackout. It shows what the studio really does, on as many devices as you like.

1. Open the layout in TouchOSC: [for a tablet](docs/touchosc/Motion-Studio-tablet.tosc) or [for a phone](docs/touchosc/Motion-Studio-phone.tosc).
2. In the controls of the studio, open **System**, **TouchOSC and other OSC**, and choose **Chosen devices**.
3. In TouchOSC, open **Connections**, **OSC**, and switch on connection 1 with **UDP**. Tap **Browse**, choose the studio, set **Receive Port** to 9000, and press play.
4. Tap **Let in** in the controls.

[More about the layouts](docs/SYNC.md#touchosc-and-other-osc), and the addresses for other programs with OSC.

## Controller, keyboard and mouse

Plug an Xbox or PlayStation controller, a keyboard or a mouse into a USB port of the Raspberry Pi and play the visuals like an instrument. Nothing has to be set up, and all of them work at the same time as the phones.

| | Controller (Xbox / PlayStation) | Keyboard | Mouse |
|---|---|---|---|
| Next visual | A / Cross | Space or → | Wheel button |
| Previous visual | B / Circle | Backspace or ← | Side button |
| Blackout | View / Create | Period or 0 | |
| Splash | X / Square | B | Click |
| Favorite | Y / Triangle | F | |
| Sensitivity | LB, RB / L1, R1 | ↑, ↓ | |
| Push the picture | Left stick | W A S D | Drag |
| Turn and zoom | Right stick | Q, E and +, − | Wheel |
| Swirl | LT, RT / L2, R2 | Z, X | |
| Bar with everything | Menu / Options, or the cross pad | Enter | Right click |
| The same while live | Hold Menu / Options | Hold Enter | Hold the right button |
| Library | In the bar | L, then type a name | In the bar |
| Tap the tempo, move the beat | In the bar | T, and [ or ] | In the bar |
| Hold, Loop, Shuffle | In the bar | O | In the bar |
| [Mapping](#mapping) | In the bar | M | In the bar |
| Show this list | In the bar | H | In the bar |

## Thousands of visuals

Six visuals come with the studio. To get tens of thousands more:

1. Connect the Raspberry Pi to the internet, by cable or Wi-Fi.
2. Open the controls and choose **System**.
3. Tap **Download**.

The studio downloads the collection (about 1.1 GB) by itself and shows it as soon as it is there. The show goes on in the meantime. If the download is interrupted, tap the button again, and it goes on where it was. Favorites and hidden visuals are kept.

<details>
<summary>Use visuals of your own</summary>

The studio plays presets for [MilkDrop](https://en.wikipedia.org/wiki/MilkDrop), the visualizer of Winamp, including those with shaders. A PC with Python and a C compiler (`gcc` or `clang`) turns ZIP files and folders full of `.milk` files, with the images they use, into a collection and sends it to the Raspberry Pi. Put your user name there in the place of `pi`:

```bash
pip install -r requirements-dev.txt
python scripts/import_presets.py presets.zip more/presets --pi pi@motionstudio.local
```

The PC plays every preset for ten seconds, takes its picture, and grades it, which takes about an hour for ten thousand presets. It leaves out copies, presets with mistakes, those that stay dark, white or still, and the few whose shaders are too much for a Raspberry Pi 3. If it is stopped, the same command goes on where it was. The new collection replaces the old one.

</details>

## What you need

- A Raspberry Pi 3 Model B+, the model it is tuned and tested on, or a newer one, with Raspberry Pi OS Lite. Give the board a heatsink or a small fan: without one it reaches its temperature limit and slows down for moments.
- A projector or a screen.
- Something that gives it music, see [Audio inputs](#audio-inputs).

## Installation

The easy way is the [Pi Store](https://github.com/RandyNorthrup/pi-store), which is a part of [Pi Home](https://github.com/RandyNorthrup/pi-home), a home screen for the Raspberry Pi. [Install Pi Home](https://github.com/RandyNorthrup/pi-home#installation), open the orange bag on the display, pick **Motion Studio** and choose **Get**. Updates come the same way.

Without Pi Home:

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends git \
  python3-pygame python3-numpy python3-pil python3-qrcode python3-opencv gcc \
  alsa-utils bluez-alsa-utils libasound2-plugin-bluez \
  hostapd dnsmasq iptables rfkill
git clone https://github.com/RandyNorthrup/pi-motion-studio.git
sudo pi-motion-studio/scripts/setup_pi_ap.sh
```

The script turns the Wi-Fi chip of the Pi into a hotspot, lets phones find it as a loudspeaker, and starts the studio with every boot. The wired network stays as it is. The script can be run again at any time and keeps the Wi-Fi password. `MS_WIFI_SSID` and `MS_WIFI_PASS` choose a name and a password.

With [Pi Home](https://github.com/RandyNorthrup/pi-home), the hotspot belongs to the home screen: it can be on together with a Wi-Fi or a cable, or be off. The script then leaves the network alone, and the codes on the picture show the way that works at the moment.

At its first start the studio shows two codes to scan and the password of the controls:

1. Join the Wi-Fi **MotionStudio** with the first code.
2. The controls open by themselves, as the login page of a hotel does. If they do not, scan the second code or open <http://192.168.4.1>.
3. Sign in. The card with the codes disappears. The controls, or <kbd>i</kbd> on a keyboard at the Pi, bring it back, without the password.

To replace a lost password, delete `~/.motion_studio_auth.json` on the Pi and restart the studio with `sudo systemctl restart motion-studio`. The settings stay as they were.

## How it works

```mermaid
flowchart LR
  subgraph Sound
    Line["USB audio interface<br>or microphone"]
    Bluetooth["Phone<br>Bluetooth"]
    Link["Computer<br>Motion Studio Link"]
  end
  subgraph Pi[Raspberry Pi]
    Ears["Audio inputs"] --> Engine["Engine<br>C, built at the first start"] --> Show["Show<br>OpenGL ES 2, 60 frames per second"] --> Stage["Mapping<br>layers on zones"]
    Web["Controls<br>port 8080"] <--> Show
  end
  Line --> Ears
  Bluetooth --> Ears
  Link -- "UDP, uncompressed" --> Ears
  Stage --> Projector
  Phone <-- "Wi-Fi hotspot" --> Web
```

A MilkDrop preset is a small program. [`lightshow/eel.py`](motion_studio/lightshow/eel.py) translates its formulas into steps for the engine in [`engine.c`](motion_studio/lightshow/engine.c), and [`lightshow/shaders.py`](motion_studio/lightshow/shaders.py) translates its shaders from HLSL to GLSL ES 1.00. The picture has 1024 × 576 points, or fewer for visuals that the graphics chip cannot draw in time.

## Development

The studio also runs on a Windows or Linux workstation with OpenGL ES 2 and a C compiler:

```bash
pip install -r requirements-dev.txt
python -m motion_studio.app --demo      # plays to made-up music
python -m pytest
```

The controls are then at <http://localhost:8080>. See [CONTRIBUTING.md](CONTRIBUTING.md) for how the parts fit together. [view_pi.ps1](view_pi.ps1) shows the picture of a Pi on a Windows PC with an HDMI capture card.

## License

The code is under the [MIT license](LICENSE). See [docs/ARTWORK.md](docs/ARTWORK.md) for the visuals and the font, and [SECURITY.md](SECURITY.md) for how the controls are protected.
