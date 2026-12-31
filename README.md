<p align="center">
  <img src="docs/banner.jpg" alt="Motion Studio: visuals that move to your music, on whatever you point a projector at">
</p>

<p align="center">
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/releases/latest"><img src="https://img.shields.io/github/v/release/RandyNorthrup/pi-motion-studio?color=ffab2e&label=release" alt="Latest release"></a>
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml"><img src="https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml"><img src="https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-ffab2e" alt="License: MIT"></a>
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki"><img src="https://img.shields.io/badge/guide-wiki-ffab2e" alt="Guide: wiki"></a>
</p>

<p align="center">
  <b><a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki/Getting-Started">Getting started</a></b> ·
  <a href="#installation">Installation</a> ·
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki/Controller">Controller</a> ·
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki/Mapping">Mapping</a> ·
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki/Sound">Sound</a> ·
  <a href="https://github.com/RandyNorthrup/pi-motion-studio/wiki/Troubleshooting">Troubleshooting</a>
</p>

Motion Studio turns a Raspberry Pi and a projector into a light show for performers. It listens to your music, from a cable, a phone, a computer or a microphone, and answers with moving pictures. You lead the show with a phone, a game controller, a keyboard, a mouse or a tablet, and your audience sees nothing but the visuals. It is free.

![A star and a heart travel around the letters D and J, each with a visual of its own](docs/screenshots/shapes-moving.webp)

## What it does

| Feature | What you get |
|---|---|
| **83,000 visuals** | Six come with the studio, the rest is one download. Each has a picture, a name and a number to jump to. Every visual grows out of the one before. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Library-and-Numbers) |
| **Ready shows** | 26 complete light shows for parties, celebrations and concerts, from a wedding to techno. Type the names, and start. [More](#ready-shows) |
| **Shapes, letters, numbers** | Add a star, a heart or a name, drag it where you want it, and give it a visual of its own. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Shapes-Letters-and-Numbers) |
| **Movement** | Let shapes travel along a path that you draw, in seconds or in bars of the music. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Movement) |
| **Mapping** | Put visuals on walls, screens, drums and boxes, with the right perspective. A camera or a photo finds the shapes in your room. Two fingers move, turn and size a shape, on a phone, on a tablet, in TouchOSC and at the projection itself. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Mapping) |
| **Layers and setlists** | Up to twelve layers at once: visuals, films, pictures, colors. Each can follow a timeline. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Layers) |
| **Effects** | 68 of them: blur, trails, mirrors, glitch and more, for one layer or for everything. Each knob can follow the beat or the bass. A crossfader leads from some layers to others. [More](#effects) |
| **Every kind of sound** | USB sound cards, Bluetooth from a phone, a computer over the network, a webcam, or other apps on the Raspberry Pi. It finds them by itself. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Sound) |
| **A sound mixer** | What comes in on the left, where it comes out on the right: faders, meters, solo, tone and gate for several inputs, and HDMI, the audio jack, USB and Bluetooth headphones together, each with its own volume. One choice says what the show follows. [More](#sound-mixer) |
| **In time with your set** | Follows the music by ear, or DJ players, Ableton Link, VirtualDJ, MIDI clock and your taps. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Beat-and-Tempo) |
| **Made for the stage** | **Live** keeps every menu off the projection. **Blackout** and **Fade out** are always one press away. [More](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Going-Live) |

![Nine of the visuals](docs/screenshots/visuals.jpg)

## On your phone

Join the hotspot of the studio, and the controls open by themselves. Nothing has to be installed.

![The controls on a phone: show, library, mapping and system](docs/screenshots/controls.jpg)

## At the projection

Everything for a show also works with a game controller, a keyboard or a mouse at the Raspberry Pi. **Press the Xbox or the PS button once, and the projection shows what every button does.**

![The bar, the path of a shape, the sound screen and the help, on the projection](docs/screenshots/projection.jpg)

| | Controller (Xbox / PlayStation) | Keyboard | Mouse |
|---|---|---|---|
| Another visual | RT or A / R2 or Cross | Space or → | Wheel button |
| Visual before | LT or B / L2 or Circle | Backspace or ← | Side button |
| Visual by its number | In the bar | Type it, then Enter | In the bar |
| Blackout | View / Create | Period or 0 | |
| Favorite, splash of light | Y, X / Triangle, Square | F, B | Click for a splash |
| Sensitivity | LB, RB / L1, R1 | ↑, ↓ | |
| Push, turn and zoom the picture | Sticks | W A S D, Q, E and +, − | Drag, wheel |
| Bar with everything | Menu / Options, or the cross pad | Enter | Right click |
| Ready shows | In the bar | F5 | In the bar |
| The same while live | Hold Menu / Options | Hold Enter | Hold the right button |
| **Help** | Xbox / PS button | F1 or H | In the bar |
| A setting back to its default | Press the right stick, in a menu | Home, in a menu | |
| Back to [Pi Home](https://github.com/RandyNorthrup/pi-home) | Hold the Xbox / PS button | Hold the Windows key | In the bar |

On a touch screen, tap the lower edge for the bar, and **<** and **>** on a button for the value before and after. A quick stroke to the side brings another visual, or the one before. Tap the picture beside a menu to go back, and swipe through long lists. While the show is live, hold a finger at the lower edge for a second.

**On a phone, a tablet or a computer, with Pi Home:** open the address of the Raspberry Pi and tap *See the picture on this screen*. The projection appears there with its sound, your fingers work as on a touch screen, and the buttons beside it say what they do right now.

At the first start, a card with a code for your phone is on the projection. Any button or a tap on it begins without a phone. The hints on the projection follow what you have used last: a controller, a keyboard or a finger. The shoulders and the triggers do the same with the bar open, and turn the pages of everything larger.

The triggers follow the sequence: with Shuffle, another visual is a random one, and the one before is always the one that was really on. Quick presses count, and the number of what comes is there at once. Rude words in the names of visuals are shown as \*\*\*. [All buttons of the controller](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Controller) · [All keys](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Keyboard-and-Mouse)

## Ready shows

![Nine of the ready shows](docs/screenshots/shows.jpg)

A ready show is a complete light show: shapes, words, movement in time with the music, colors, visuals and effects. Each one has several parts, and changes over the evening by itself.

- **Occasions:** birthday, kids' birthday, sweet sixteen and quinceañera, wedding, anniversary, bar, bat and b'nai mitzvah, graduation, baby shower, New Year's Eve, Halloween, winter holidays, Hanukkah.
- **Festival and concert:** house, techno, trance, drum and bass, dubstep, hip-hop, rock, metal, pop, disco and funk, reggae, Latin, jazz and lounge, ambient.

![The ready shows at the projection and on a phone](docs/screenshots/ready.jpg)

1. **Choose** one by its picture: **Shows** in the bar at the projection, or **Ready shows** on the page.
2. **Type** the words if you want: a name, an age, a date, a short line, or the name of your act. Long names become smaller until they fit. With nothing typed, the show looks finished too.
3. **Start.** The show runs by itself. **Next part** goes on when you want it to.
4. **Make it yours.** The editor for the mapping opens with everything in it. Move, change or delete what you like, and save it under a name.

Nothing of yours is lost. **End this show** brings back what was there before, what you saved stays, and a setup that you had not saved is kept under a name of its own. The studio remembers the words for the next time.

Every ready show is made for a Raspberry Pi 3 Model B+: it plays one visual at a time and has few zones. `python3 scripts/bench_shows.py` measures all of them on your device.

## Mapping

![The Mapping page with zones on a picture of the room](docs/screenshots/mapping.jpg)

**Zones** are places on your stage, **layers** are the pictures that play there. Drag a zone onto a thing in your room, with the light on the wall as your guide. **Find shapes** does the first part of the work: with a camera at the Raspberry Pi, the projector shows stripes for half a minute, and the studio proposes the zones. **Camera** puts the live picture of the room behind the shapes on the page, so that you can draw on it. Everything can be undone, and a mapping can be saved for each place where you play.

A Raspberry Pi 3 Model B+ shows about three demanding visuals at once. The studio measures that all the time and draws layers with fewer points before any picture comes late.

[Mapping](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Mapping) · [Shapes, letters and numbers](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Shapes-Letters-and-Numbers) · [Movement](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Movement) · [Layers](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Layers) · [Setlists](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Setlists) · [Find shapes](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Find-Shapes)

## Sound mixer

![The sound mixer at the projection and on a phone](docs/screenshots/sound.jpg)

You do not need to know anything about mixers. Plug something in and play music: the show follows the best input that has music by itself. Open the mixer when you want to choose, to hear something from the speakers, or to find out why it is silent.

On the left is everything that comes in: phones with Bluetooth, computers in the network, a USB sound card, a webcam, and other apps on the Raspberry Pi. On the right is where it comes out. Several of each work at the same time.

- **One choice for the show.** **The show follows** the best input, one that you choose, or everything in the mix. What you hear does not change with it.
- **One button for your ears.** **Speakers** at an input: you hear it, or you do not. A phone and a computer are played from the start.
- **Only what does something.** A webcam listens to the room, so it has a meter and no fader. Solo comes with the second input that is played. No button is there that would do nothing.
- **A strip like on a real desk.** Fader, meter and **Solo**. Behind **Details**: gain, low cut, three bands of tone, balance, mono and swapped sides, a gate against the noise of a room, and **Even out** for music that is loud and soft by turns. A microphone can make the music softer while somebody speaks.
- **It says why it is silent.** A Solo, a fader at its lower end, or outputs that are off: one line names what it is, and one press ends it. It also tells you when an input is very quiet, when nothing arrives at all, and when a phone has turned its own volume down to 0.
- **Several outputs.** HDMI, the round audio jack and USB, together or alone, each with its own volume and a delay of up to half a second, so that near and far speakers play in time. An output rests while there is nothing to play. It then says **Waiting for sound**, and starts by itself. A limiter keeps the sum from distorting.
- **Headphones and speakers with Bluetooth.** Pair them in [Pi Home](https://github.com/RandyNorthrup/pi-home), and they are one more output here. They play everything a moment late. The other outputs and the show wait for them by themselves, so all of it stays together.
- **What nobody needs is asleep.** A webcam or a microphone that the show does not follow and that nobody hears is switched off. That saves power, and it listens to nobody. It wakes up when you open the mixer, or when it has to take the place of an input that is gone or silent.
- **From wherever you are.** The page **Sound** on a phone or a tablet, with several fingers at once, **Sound** in the bar at the projection (<kbd>F3</kbd>), and the page **Sound** in TouchOSC.

The round jack of a Raspberry Pi only plays sound. To bring music in with a cable, plug in a USB sound card with a line input.

[Every control, step by step](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Sound) · [When something is silent](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Troubleshooting#sound)

## Effects

![Effects at the projection and on a phone](docs/screenshots/effects.jpg)

Up to six effects for each layer, and six for everything together. The picture goes through them in their order, and you turn their knobs while the show is on.

- **Knobs that move by themselves.** Let the beat, the time, the bass or the volume turn a knob, between two ends that you set.
- **A crossfader.** Put layers on side A or B, and lead from one side to the other by hand, or let it go there by itself.
- **From wherever you are.** The page **Effects** on your phone, the column at the projection (<kbd>F4</kbd>, or **Effects** in the bar), and the layout for TouchOSC do the same.

An effect that is off costs nothing. With some on, watch the load on the page. **Blur** and **Glow** read the picture at nine places for every point, more than any other effect. `python3 scripts/bench_effects.py` measures what each one costs on your device.

## TouchOSC

A finished layout for the app [TouchOSC](https://hexler.net/touchosc) turns a tablet or a phone into a mixing desk for the show. It shows what the studio really does, on as many devices as you like. [Setting it up](https://github.com/RandyNorthrup/pi-motion-studio/wiki/TouchOSC) · [Tablet](docs/touchosc/Motion-Studio-tablet.tosc) · [Phone](docs/touchosc/Motion-Studio-phone.tosc) · [Addresses for other programs](docs/SYNC.md#touchosc-and-other-osc)

![The page Sound of the TouchOSC layout, with inputs on the left and outputs on the right](docs/screenshots/touchosc-tablet.jpg)

*Drawing of the layout: the page Sound on a tablet*

## What you need

- A **Raspberry Pi 3 Model B+**, the model it is tuned and tested on, or a newer one, with Raspberry Pi OS Lite, a good power supply and a heatsink.
- A **projector** or a screen.
- Something that gives it **music**. For a DJ mixer or a player that is a USB sound card with a line input, because the round jack of a Raspberry Pi is an output only. [Hardware](https://github.com/RandyNorthrup/pi-motion-studio/wiki/Hardware) has examples.

## Installation

The easy way is the [Pi Store](https://github.com/RandyNorthrup/pi-store), which is a part of [Pi Home](https://github.com/RandyNorthrup/pi-home), a home screen for the Raspberry Pi. [Install Pi Home](https://github.com/RandyNorthrup/pi-home#installation), open the orange bag on the display, pick **Motion Studio** and choose **Get**. Updates come the same way.

Without Pi Home:

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends git \
  python3-pygame python3-numpy python3-pil python3-qrcode python3-opencv gcc \
  alsa-utils bluez-alsa-utils libasound2-plugin-bluez usbmuxd \
  hostapd dnsmasq iptables rfkill
git clone https://github.com/RandyNorthrup/pi-motion-studio.git
sudo pi-motion-studio/scripts/setup_pi_ap.sh
```

The script turns the Wi-Fi chip of the Pi into a hotspot, lets phones find it as a loudspeaker, and starts the studio with every boot. The wired network stays as it is. The script can be run again at any time and keeps the Wi-Fi password. `MS_WIFI_SSID` and `MS_WIFI_PASS` choose a name and a password.

With [Pi Home](https://github.com/RandyNorthrup/pi-home), the hotspot belongs to the home screen: it can be on together with a Wi-Fi or a cable, or be off. The script then leaves the network alone, and the codes on the picture show the way that works at the moment.

At its first start the studio shows a card with a code for your phone:

1. Point the camera of the phone at it. If the phone is in the network that the card names, the controls open, and it is signed in.
2. If it is not, press right or tap the line below the code. The next code brings the phone into the hotspot **MotionStudio**, and the one after that opens the controls. Without another network, the card begins with these two.
3. Without a camera, type the address on the card, and sign in with the password beside it. In the hotspot, that is <http://192.168.4.1>.

The card disappears as soon as somebody is signed in. The controls, or <kbd>i</kbd> on a keyboard at the Pi, bring it back, without the password.

To replace a lost password, delete `~/.motion_studio_auth.json` on the Pi and restart the studio with `sudo systemctl restart motion-studio`. The settings stay as they were.

Then get the other 83,000 visuals: connect the Raspberry Pi to the internet, open **System** in the controls and tap **Download**.

## Safety

Fast flashes can cause seizures. The studio leaves out visuals that flash more than three times in a second, unless you allow them. The effects **Strobe** and **Flash**, and knobs that move in time, keep to the same limit. Moving patterns remain, so please tell your audience.

## Related projects

| Project | What it is |
|---|---|
| [Pi Home](https://github.com/RandyNorthrup/pi-home) | The home screen for the Raspberry Pi, with Wi-Fi, the store and updates |
| [Pi Store](https://github.com/RandyNorthrup/pi-store) | The list of apps for it |
| [Motion Games](https://github.com/RandyNorthrup/pi-motion-games) | Interactive games for a projector and a camera, once a part of this project |
| [Motion Studio Link](link/README.md) | Sends the sound of a computer to the studio. For Windows, macOS and Linux |

## How it works

```mermaid
flowchart LR
  subgraph Sound
    Line["USB audio interface<br>or microphone"]
    Bluetooth["Phone<br>Bluetooth"]
    Link["Computer<br>Motion Studio Link"]
  end
  subgraph Pi[Raspberry Pi]
    Ears["Sound mixer"] --> Engine["Engine<br>C, built at the first start"] --> Show["Show<br>OpenGL ES 2, 60 frames per second"] --> Stage["Mapping<br>layers on zones"]
    Web["Controls<br>port 8080"] <--> Show
  end
  Line --> Ears
  Bluetooth --> Ears
  Link -- "UDP, uncompressed" --> Ears
  Stage --> Projector
  Ears -- "HDMI, jack, USB" --> Speakers
  Phone <-- "Wi-Fi hotspot" --> Web
```

A MilkDrop preset is a small program. [`lightshow/eel.py`](motion_studio/lightshow/eel.py) translates its formulas into steps for the engine in [`engine.c`](motion_studio/lightshow/engine.c), and [`lightshow/shaders.py`](motion_studio/lightshow/shaders.py) translates its shaders from HLSL to GLSL ES 1.00. The picture has 1024 × 576 points, or fewer for visuals that the graphics chip cannot draw in time. [The wiki](https://github.com/RandyNorthrup/pi-motion-studio/wiki/How-It-Works) tells more.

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
