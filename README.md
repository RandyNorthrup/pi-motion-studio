# Motion Studio

[![CI](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml)
[![CodeQL](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)](LICENSE)

Interactive projections for floors and walls, on a Raspberry Pi. A webcam watches the picture, and everything in it reacts to the people in front of it: leaves scatter under their feet, ice cracks, planets roll, balloons pop. Phones control the studio over its own Wi-Fi, without an app.

| | | |
|---|---|---|
| ![Planet Earth](docs/screenshots/planet_earth.jpg) | ![World Explorer](docs/screenshots/world_explorer.jpg) | ![Whack-a-Mole](docs/screenshots/whack_a_mole.jpg) |
| ![Safari](docs/screenshots/safari.jpg) | ![Koi Pond](docs/screenshots/koi_pond.jpg) | ![Thin Ice](docs/screenshots/thin_ice.jpg) |
| ![Soccer](docs/screenshots/soccer.jpg) | ![The Floor Is Lava](docs/screenshots/lava_floor.jpg) | ![Crab Beach](docs/screenshots/crab_beach.jpg) |
| ![Above the Clouds](docs/screenshots/cloud_sweep.jpg) | ![Picnic Patrol](docs/screenshots/picnic_patrol.jpg) | ![Rainbow Piano](docs/screenshots/rainbow_piano.jpg) |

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
- A USB webcam that sees the whole picture. A second one, facing the players, is optional and serves the mirror view.
- A projector or a screen.

## Installation

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends git \
  python3-opencv python3-pygame python3-numpy python3-pil python3-qrcode \
  v4l-utils hostapd dnsmasq iptables rfkill
git clone https://github.com/RandyNorthrup/pi-motion-studio.git
sudo pi-motion-studio/scripts/setup_pi_ap.sh
```

The script turns the Wi-Fi chip of the Pi into a hotspot and starts the studio with every boot. The wired network stays as it is. The script can be run again at any time and keeps the Wi-Fi password. `MS_WIFI_SSID` and `MS_WIFI_PASS` choose a name and a password.

## First steps

1. At its first start the studio shows two codes to scan and the first admin password. Join the Wi-Fi **MotionStudio** with the first code.
2. The controls open by themselves, as the login page of a hotel does. If they do not, scan the second code or open <http://192.168.4.1>.
3. Sign in as admin. The card with the codes disappears. The controls, or <kbd>i</kbd> on a keyboard at the Pi, bring it back, without the password.
4. Follow the setup: aim the camera so that all four edges of the picture are visible, then calibrate. Nine dots appear one after the other. Keep out of the picture until they are done.

Calibrate again whenever the camera or the projector has moved. The studio notices that and says so.

Guests can choose scenes, pause, and change volume and speed. A PIN for guests is optional. Everything else needs the admin password. To replace a lost one, delete `~/.motion_studio_auth.json` on the Pi and restart it with `sudo systemctl restart motion-studio`. The first start begins again, with the settings and calibration as they were.

## How it works

```mermaid
flowchart LR
  Camera[USB camera] --> Vision
  subgraph Pi[Raspberry Pi]
    Vision["Vision process<br>finds people, 30 per second"] -- "interaction field" --> Show["Studio process<br>OpenGL ES 2, 60 frames per second"]
    Show -- "small copy of every second frame" --> Vision
    Web["Controls<br>port 8080"] <--> Show
  end
  Show --> Projector
  Phone <-- "Wi-Fi hotspot" --> Web
```

The camera sees the players and the projected picture at the same time. [`engine/projection.py`](motion_studio/engine/projection.py) therefore predicts what the camera should see of the current scene. Whatever the prediction cannot explain is a person. Scenes receive the result as an *interaction field* ([`engine/field.py`](motion_studio/engine/field.py)) and ask it for hundreds of objects at once who touches them and in which direction they are pushed.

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
