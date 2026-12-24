# Motion Studio

[![CI](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml)
[![CodeQL](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)](LICENSE)

Interactive projections for floors and walls, on a Raspberry Pi. A webcam watches the picture, and everything in it reacts to the people in front of it: leaves scatter under their feet, ice cracks, planets roll, balloons pop. Phones control the studio over its own Wi-Fi, without an app. When the party starts, the studio becomes a light show that dances to the music in the room.

| | | |
|---|---|---|
| ![Planet Earth](docs/screenshots/planet_earth.jpg) | ![World Explorer](docs/screenshots/world_explorer.jpg) | ![Whack-a-Mole](docs/screenshots/whack_a_mole.jpg) |
| ![Safari](docs/screenshots/safari.jpg) | ![Koi Pond](docs/screenshots/koi_pond.jpg) | ![Thin Ice](docs/screenshots/thin_ice.jpg) |
| ![Soccer](docs/screenshots/soccer.jpg) | ![The Floor Is Lava](docs/screenshots/lava_floor.jpg) | ![Crab Beach](docs/screenshots/crab_beach.jpg) |
| ![Above the Clouds](docs/screenshots/cloud_sweep.jpg) | ![Picnic Patrol](docs/screenshots/picnic_patrol.jpg) | ![Rainbow Piano](docs/screenshots/rainbow_piano.jpg) |

## How to play

**On the picture.** The studio starts with a menu of large pictures. Stand on one, or touch it on a wall, and the game starts. The small house in the corner leads back to the menu from everywhere. During a round it asks first.

**With a phone.** Scan the code in the menu and join the Wi-Fi. The games open by themselves, without an app or an account: tap a picture, and it plays. The phone then is the remote, with pause, teams, sound, and *Stop playing*.

![The menu](docs/screenshots/menu.jpg)

**Everybody gets a turn.** Whoever starts a game with a phone has the remote, and no other phone can disturb the game. The others tap *I am next!* and become an animal in the line. They can put their phone away: the picture calls them when it is their turn ("Lion, you are next!"), and they answer there or on the phone.

| What happens | What the studio does |
|---|---|
| The player walks away | The remote is free after a minute without anybody in the picture, and the menu comes back. |
| The phone stays connected, but nobody plays | The phone is asked "Are you still playing?" if somebody waits. Otherwise the remote is free after two minutes, or after five in scenes without rounds. |
| Somebody waits | A turn lasts five minutes, and the running round is always played to its end. |
| Somebody in the line has left | They do not answer the call, and the next one is called. The game goes on in the meantime. |
| Friends play without a phone | Nobody can interrupt their round. After it, the first in the line has a turn. |

The admin can always step in, change the length of a turn, or let every phone, or only their own, choose games.

## Light show

![Visuals of the light show](docs/screenshots/light_show.jpg)

The admin switches the whole studio between **Games** and **Light show** at the top of the controls. The show listens to the room and turns the music into moving pictures. The microphone of the webcam is enough. If you plug in a better one, for example a stereo recorder with a USB port, the show takes that by itself. It also finds out how loud the music is. Without a microphone it moves to a tune of its own.

| How the show runs | |
|---|---|
| **One visual** | The visual stays on for good, also after a restart, until somebody chooses another. |
| **Loop** | The visuals follow each other in the order of the list, each for 5 seconds to 10 minutes. |
| **Shuffle** | The same in random order. Every visual comes once before any comes twice. |

Loop and Shuffle take all visuals, only the best, or only your favorites. Tap a visual in the list to see it at once, mark favorites, and hide what you never want to see again. Visuals with strobing light are left out unless the admin allows them, because flashes can cause seizures.

### Controller, keyboard and mouse

Plug an Xbox or PlayStation controller, a keyboard or a mouse into a USB port of the Raspberry Pi and play the show like an instrument. Nothing has to be set up, and all of them work at the same time as the phones.

| | Controller (Xbox / PlayStation) | Keyboard | Mouse |
|---|---|---|---|
| Next visual | A / Cross | Space or → | Wheel button |
| The one before | B / Circle | Backspace or ← | Side button |
| Splash | X / Square | B | Click |
| Favorite | Y / Triangle | F | |
| Reaction to the music | LB, RB / L1, R1 | ↑, ↓ | |
| Push the picture | Left stick | W A S D | Drag |
| Turn and zoom | Right stick | Q, E and +, − | Wheel |
| Swirl | LT, RT / L2, R2 | Z, X | |
| Bar with everything | Menu / Options, or the cross pad | Enter | Right click |
| Pictures of all visuals | In the bar | L, then type a name | In the bar |
| One visual, Loop, Shuffle | In the bar | O | In the bar |
| Show this list | View / Create | H | |

### Thousands of visuals

Six visuals come with the studio. To get tens of thousands more:

1. Connect the Raspberry Pi to the internet with a network cable.
2. Open the controls as admin and choose **Light show** at the top.
3. Tap **Get them all**.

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

## What is in it

31 scenes, and a test picture for aiming the camera:

- **World:** Planet Earth (a globe to spin, with countries and postcards), World Explorer and Map Quest (a map of the world to discover and to be quizzed on), Above the Clouds.
- **Games:** Balloon Party, Sheep Roundup, Sweet Match, The Floor Is Lava, Picnic Patrol, Whack-a-Mole, Fruit Splash, Soccer, Air Hockey, Bowling, Cosmic Pinball, Robot Boxing. Games run in rounds with a countdown, a score and a result. Seven of them can be played by two teams, and in Soccer, Air Hockey and Robot Boxing the computer takes the place of a missing opponent.
- **Nature:** Safari, Autumn Leaves, Magic Garden, Crab Beach, Thin Ice, Frosty Window, Koi Pond, Coral Reef, Firefly Glade.
- **Music:** Drum Stage, Rainbow Piano, Light Trails, Galaxy Dance.
- **Pets:** Cat and Mouse, Puppy Park.

**Floor or wall:** the controls show for every scene where it looks best. Everything in a floor scene is drawn from directly above, so it looks right from every side. Wall scenes stand upright.

| Surface | Scenes |
|---|---|
| Floor or table | Sheep Roundup, Sweet Match, The Floor Is Lava, Picnic Patrol, Soccer, Air Hockey, Cosmic Pinball, Autumn Leaves, Magic Garden, Crab Beach, Thin Ice, Koi Pond, Cat and Mouse, Puppy Park |
| Wall or screen | Balloon Party, Whack-a-Mole, Fruit Splash, Bowling, Robot Boxing, Safari, Frosty Window, Coral Reef, Firefly Glade, Drum Stage, Planet Earth, Above the Clouds |
| Both | World Explorer, Map Quest, Rainbow Piano, Light Trails, Galaxy Dance |

The controls also offer a playlist that changes scenes by itself (on a floor it leaves out wall scenes unless you add them), opening hours, and a mirror view that shows the players in the picture.

## What you need

- A Raspberry Pi 3 Model B+, the model it is tuned and tested on, or a newer one, with Raspberry Pi OS Lite. With the camera tracking two simulated players, every scene averages 57 to 60 frames per second in 1280 × 720 there, most of them a steady 60. Give the board a heatsink or a small fan: without one it reaches its temperature limit and slows down for moments.
- A USB webcam that sees the whole picture. Its microphone is the ear of the light show, until you plug in a better one. A second webcam, facing the players, is optional and serves the mirror view. With several cameras the calibration finds the one that sees the picture, and the controls let you choose.
- A projector or a screen.

## Installation

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends git \
  python3-opencv python3-pygame python3-numpy python3-pil python3-qrcode \
  v4l-utils alsa-utils gcc hostapd dnsmasq iptables rfkill
git clone https://github.com/RandyNorthrup/pi-motion-studio.git
sudo pi-motion-studio/scripts/setup_pi_ap.sh
```

The script turns the Wi-Fi chip of the Pi into a hotspot and starts the studio with every boot. The wired network stays as it is. The script can be run again at any time and keeps the Wi-Fi password. `MS_WIFI_SSID` and `MS_WIFI_PASS` choose a name and a password.

## First steps

1. At its first start the studio shows two codes to scan and the first admin password. Join the Wi-Fi **MotionStudio** with the first code.
2. The controls open by themselves, as the login page of a hotel does. If they do not, scan the second code or open <http://192.168.4.1>.
3. Sign in as admin. The card with the codes disappears. The controls, or <kbd>i</kbd> on a keyboard at the Pi, bring it back, without the password.
4. Follow the setup: aim the camera so that all four edges of the picture are visible, then calibrate. The picture turns black and white a few times, shows nine dots, and then patches of color. Keep out of it until that is done, about fifteen seconds.

Calibrate again whenever the camera or the projector has moved, or when the room has become much brighter. The studio notices that and says so. Some projectors cover part of the picture with an information bar right after they start. Wait until it is gone.

Guests can choose scenes, pause, and change volume and speed while it is their turn. A PIN for guests is optional. Everything else needs the admin password. To replace a lost one, delete `~/.motion_studio_auth.json` on the Pi and restart it with `sudo systemctl restart motion-studio`. The first start begins again, with the settings and calibration as they were.

## How it works

```mermaid
flowchart LR
  Camera[USB camera] --> Vision
  subgraph Pi[Raspberry Pi]
    Vision["Vision process<br>finds people, 30 per second"] -- "interaction field" --> Show["Studio process<br>OpenGL ES 2, 60 frames per second"]
    Show -- "small copy of every second frame" --> Vision
    Lights["Light show engine<br>C, built at the first start"] --> Show
    Web["Controls<br>port 8080"] <--> Show
  end
  Microphone --> Lights
  Show --> Projector
  Phone <-- "Wi-Fi hotspot" --> Web
```

The camera sees the players and the projected picture at the same time. [`engine/projection.py`](motion_studio/engine/projection.py) therefore predicts what the camera should see of the current scene. The calibration has measured how each color looks to the camera and how much light arrives at each spot, and the camera keeps its exposure from then on. Whatever the prediction cannot explain is a person. Scenes receive the result as an *interaction field* ([`engine/field.py`](motion_studio/engine/field.py)) and ask it for hundreds of objects at once who touches them and in which direction they are pushed.

A MilkDrop preset is a small program. [`lightshow/eel.py`](motion_studio/lightshow/eel.py) translates its formulas into steps for the engine in [`engine.c`](motion_studio/lightshow/engine.c), and [`lightshow/shaders.py`](motion_studio/lightshow/shaders.py) translates its shaders from HLSL to GLSL ES 1.00. The picture has 1024 × 576 points, or fewer for visuals that the graphics chip cannot draw in time.

## Development

The studio also runs on a Windows or Linux workstation with OpenGL ES 2:

```bash
pip install -r requirements-dev.txt
python -m motion_studio.app --demo 2      # two simulated players instead of a camera
python -m pytest
```

The controls are then at <http://localhost:8080>. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to add a scene. [view_pi.ps1](view_pi.ps1) shows the picture of a Pi on a Windows PC with an HDMI capture card.

## License

The code is under the [MIT license](LICENSE). See [docs/ARTWORK.md](docs/ARTWORK.md) for images, maps, sound and the font, and [SECURITY.md](SECURITY.md) for how the controls are protected.
