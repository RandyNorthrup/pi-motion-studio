# Beat sync and OSC

How the studio follows a set, and how faders and buttons of other programs move it.

## Where the beat comes from

The studio looks for all of these at the same time and takes the best one that is there. If it ends, the next one takes over without a jump. **System**, **Beat from** in the controls pins one of them.

| Source | What to do | What the studio gets |
|---|---|---|
| **Audio** | Nothing. It is always there while music plays. | Tempo and beat. The first beat of a bar is a guess: press **Beat 1 now** if it is wrong. |
| **Tapped** | Tap **Tap** or <kbd>T</kbd> along with the music, the first time on the first beat of a bar. | Tempo, beat and bar, until you choose another source. |
| **Pro DJ Link**: players and mixers of Pioneer DJ and AlphaTheta | Bring the Raspberry Pi into the wired network of the players, see [below](#a-network-with-players). | Tempo, beat and bar of the player that is on the air. No titles. |
| **StagelinQ**: players and controllers with Engine DJ, of Denon DJ and Numark | The same. | Tempo, beat, bar and title of the loudest deck. |
| **OS2L**: VirtualDJ and others | Bring the computer and the Raspberry Pi into the same network. In VirtualDJ, open **Settings**, **Options**, and set `os2l` to `yes`. It then finds the studio by itself. If it does not, set `os2lDirectIp` to the address of the studio with port 9996, such as `192.168.4.1:9996`. | Tempo, beat and bar. |
| **MIDI clock**: drum machines, mixers, music programs | Plug the USB MIDI cable or the device into the Raspberry Pi. Or let [Motion Studio Link](../link/README.md) pass on the clock of a computer. | Tempo and beat, and the bar if the device sends *Start*. |
| **Ableton Link**: Live, Traktor, Serato, rekordbox and many apps | Switch on Link in the program, in the same network. | Tempo, beat and bar of the session. |

**Show ahead of the music** makes up for a slow projector. **Earlier** and **Later** move the same setting by 10 milliseconds.

If a source has a tempo that does not fit the music for eight seconds, the studio leaves it, because it may be the session of somebody in the next room. A pinned source stays.

### What follows the beat

- Loop and Shuffle change on the first beat of a bar. A visual that you ask for comes at once.
- The bar on the projection and the controls show the beat and the tempo.

### A network with players

Players only talk to devices in their own network, by cable. Two ways work:

- **With a router** that gives out addresses: players and Raspberry Pi both get one from it.
- **Without one**, a plain switch: the players choose addresses that begin with `169.254`, and the Raspberry Pi needs one as well. On Raspberry Pi OS:

  ```bash
  nmcli connection                                   # shows the name of the wired connection
  sudo nmcli connection modify "Wired connection 1" ipv4.link-local enabled
  sudo nmcli connection up "Wired connection 1"
  ```

The studio does not disturb a set. With Pro DJ Link it only listens and never takes one of the few places for players, which is also why it knows no titles there. To players with Engine DJ it announces itself as lighting programs do, but only after it has heard one of them, and it sends no commands.

## TouchOSC and other OSC

1. On the tablet or phone itself, open the controls in the browser and sign in. Under **System**, **TouchOSC and other OSC**, download the layout **For a tablet** or **For a phone**. The same files are here: [tablet](touchosc/Motion-Studio-tablet.tosc), [phone](touchosc/Motion-Studio-phone.tosc).
2. Open the file with [TouchOSC](https://hexler.net/touchosc).
3. In TouchOSC, touch the chain, then **OSC**. Tick the box of connection 1 and choose **UDP**. Tap **Browse** and choose the studio, or enter the **Host** that the controls show and **Send Port** 8000. **Receive Port** is 9000 in both cases.
4. Touch the triangle to play. The faders jump to where the show is.

OSC has no passwords. So a device may move the show only if its browser is signed in to the controls, if it is paired by Bluetooth, if it is at the USB cable, or if somebody lets it in: a device that nobody knows shows up in the controls with the button **Let in**. A device that has been let in once stays known until you send it away.

**Everybody** opens the show to every device. Use it only in a network that nobody else is in. **Off** closes OSC altogether.

### Over Bluetooth, without any Wi-Fi

This needs [Pi Home](https://github.com/RandyNorthrup/pi-home) 1.2 or later. It works with the Bluetooth that is built into the Raspberry Pi, and with a tablet or phone that can use the internet of another device over Bluetooth.

1. In the controls, open **Sound**, **Phones, with Bluetooth**, and tap **Connect a phone**. At the projection, it is on the page of the sound.
2. On the tablet or phone, open the Bluetooth settings and choose **Motion Studio** within two minutes. On Android, also switch on **Internet access** for it.
3. In TouchOSC, use the **Host** `192.168.5.1`. The ports stay the same: 8000 and 9000.

The controls are at `http://192.168.5.1` for that device. Tablets and phones keep their own way into the internet. If a device pairs but does not reach the address, it does not support this kind of connection. Use the hotspot then.

### Over a USB cable, without any network

Nobody in the room can disturb this way, and it works where there is no Wi-Fi at all. A device at the cable does not need to be let in.

**iPad or iPhone:**

1. Plug it into the Raspberry Pi. It asks whether it may trust this computer. Tap **Trust**.
2. In TouchOSC, touch the chain, then **OSC**. Tick the box of connection 1 and choose **TCP Server** with **Receive Port** 9000. Either kind of **Framing** is fine.
3. Press play. After a few seconds, the controls show the device as connected.

**Android:** plug it in, and switch on **USB tethering** in the settings of the phone or tablet, under hotspot and tethering. The cable is a network now. In TouchOSC, choose **UDP** and tap **Browse**, as over Wi-Fi.

A tablet also charges at the cable. A Raspberry Pi with a weak power supply does not have enough for both. If the controls say that the power supply is too weak, use a USB hub with its own supply.

TouchOSC on a computer asks whether to save the layout when it is closed, because the names of the studio are in it by then. Choose **Don't Save**.

### The layouts

![The page Sound on a tablet, with inputs on the left and outputs on the right](screenshots/touchosc-tablet.jpg)

*Drawing of the layout: the page Sound on a tablet*

Nothing has to be made or changed. One file fits every studio, because the names of layers, zones, setlists, scenes and favorites come from the studio.

| Page | What is on it |
|---|---|
| On every page | What plays, for how long, the tempo and the beat, **Fade out** and **Blackout**. The amber line tells what the studio does and why it refuses something. |
| **Show** | Next, back, random, favorite, splash, live, brightness, sensitivity and the level of the music, the time for each visual, Hold, Loop and Shuffle, what to play from, the transition, and a field that pushes, turns, zooms and swirls the picture. On a phone the field has a page of its own, **Hands**. |
| **Visuals** | Choose where, then what: up to 72 favorites and 12 setlists, for the show or for a layer. The one that is on is lit. |
| **Layers** | A mixer with eight layers: opacity, on, blend, back and next |
| **Effects**, on a phone **FX** | Up to six effects of everything and of each layer: on, how much, and their knobs. A knob that moves by itself shows what moves it. Below is the crossfader between A and B, and how long it takes by itself. A page for each layer puts it on a side. On a phone, the crossfader and the sides are under **Mix**. |
| **Zones** | Opacity and on for sixteen zones, and which layers each of them shows. **Shapes** is a picture of the projection for many fingers: see below. |
| **Setlists**, on a phone **Sets** | What each layer plays, what follows, back, pause and go, and twelve scenes |
| **Beat**, on a phone in **Sound** | Tap, the first beat of the bar, half and double tempo, where the beat comes from, and how far the show is ahead of the music |
| **Sound** | The mixer: what the show follows, up to eight inputs with a meter, a fader and **Speakers** or **On**, and up to four outputs. A control is only there while it does something: the fader of an input while it is played, **Solo** from two of those on, and the choice at the top from two inputs on. On a phone, **Follow**, the inputs and the outputs are pages of their own. |

Colors mean something: amber is a level or a choice, green is on, red makes the projection dark or says that something is missing, blue is what a list is for, and gray happens once.

Faders and buttons follow the studio, whoever moves them. A fader moves with the finger and does not jump to it. If the studio is out of reach for a few seconds, the layout says so and what to do, and catches up by itself as soon as it is back. Several tablets and phones may take part at the same time.

On **Zones**, **Shapes**, tap a zone to choose it, or go through them with the arrows. One finger moves it, or one of its corners. Several fingers move several corners at once, and two fingers on a zone move, turn and size it. Each finger has something of its own, so two people can work on two zones. **Undo** takes back a whole gesture. If the mapping is off, the first change switches it on, unless you have switched it off on this device. The points follow when somebody moves the zone elsewhere.

Favorites come in the order in which you have chosen them, so each keeps its place. Setting up stays in the controls: new zones, layers, effects and setlists, files, phones with Bluetooth and the filter for strobes.

### Addresses

Any program that sends OSC 1.0 over UDP can move the show. Each control of the studio has a path, and its value is the first argument. Patterns such as `/layer/*/on` work.

| Kind | Send | Examples |
|---|---|---|
| Fader | A number in its range, which is 0 to 1 if nothing else is said | `/show/brightness 0.8`, `/hand/zoom -0.5` (−1 to 1), `/sync/tempo 126.0` |
| Switch | 1 or 0, or True or False | `/show/blackout 1` |
| Choice | Its name, or press the address with the name | `/show/sequence loop`, `/show/sequence/loop 1` |
| Button | Anything but 0 | `/show/next 1`, `/sync/tap 1` |

Whoever has sent something gets every change back for the next minutes, on the port it sends from and on port 9000. `/feedback/port 9001` chooses another one.

| Send | What it does |
|---|---|
| `/show/next`, `/back`, `/random`, `/splash` | Buttons of the show |
| `/show/number 5852` | The visual with this number, at once. Hears the number of what plays. |
| `/show/liked 1` | Makes the visual of the show a favorite |
| `/show/blackout`, `/show/fade` | Dark at once, or within five seconds. 0 brings the light back in the same way. |
| `/show/brightness`, `/live`, `/seconds`, `/sensitivity` | 0 to 1, a switch, 5 to 600 seconds, 25 to 400 percent |
| `/show/sequence`, `/show/pool`, `/show/change` | `one`, `loop`, `shuffle`; `all`, `best`, `liked`; `melt`, `fade`, `cut`, `black` |
| `/show/play 3` | The third favorite |
| `/ready/show 4`, `/ready/show wedding` | Starts a [ready show](../README.md#ready-shows), by its number or its name, with the words that were typed the last time |
| `/ready/undo` | Ends the ready show, and brings back what was there before |
| `/hand/push_x`, `/push_y`, `/turn`, `/zoom`, `/swirl` | −1 to 1 |
| `/layer/1/opacity`, `/on`, `/blend`, `/next`, `/back`, `/pause`, `/entry` | For layers 1 to 8. `/entry 4` goes to the fourth part of a setlist. |
| `/layer/1/play 3`, `/setlist 2`, `/show 1` | A favorite, a setlist or the show on this layer |
| `/zone/1/opacity`, `/on`, `/soft`, `/moves`, `/zone/1/layer/2` | For zones 1 to 16. `/moves` lets a zone travel along its path or rest. The last one switches a layer in a zone on or off. |
| `/effect/1/on`, `/amount`, `/knob/1` to `/knob/4` | The effects of everything that is shown, 1 to 6 in their order. The knobs go from 0 to 1. |
| `/layer/1/effect/1/on`, `/amount`, `/knob/1` to `/knob/4` | The same for the effects of a layer |
| `/mix/fader`, `/mix/to`, `/mix/seconds` | The crossfader, from 0 (A) to 1 (B). `/mix/to b` lets it go to that side by itself, and `/mix/seconds` is how long that takes, 0 to 60. |
| `/layer/1/side` | `a` or `b`: the side of the crossfader that a layer is on. `always`: it is there on both sides. |
| `/mapping/on`, `/undo`, `/redo`, `/load/1` | The mapping, and its scenes by their place in the alphabet |
| `/mapping/outlines` | Whether the projection marks the zone that somebody changes. It is off at first, so that nothing but light is on the wall. |
| `/map/chosen 2` | The zone with handles on this device, by its place. The projection marks it for a moment if `/mapping/outlines` is on. The studio sends the same when a finger has chosen another one. |
| `/map/fingers 17 2 0.03 1 0.25 0.5 2 0.75 0.5` | All fingers on a picture of the projection: a number that grows with each message, the chosen zone or 0, how much around a corner belongs to it as a part of the width, and for each finger its number and its place, from 0 to 1 across and down. Send it whenever a finger moves, and at least twice a second while one is down. Without fingers it lets go. |
| `/sync/tap`, `/downbeat`, `/half`, `/double`, `/earlier`, `/later`, `/source`, `/offset`, `/tempo` | The beat |
| `/sound/follow` | What the show follows: `auto` for the best input that has music, `1` to `8` for one of them by its place, or `mix` for everything that is played. `/sound/follow/2` with 1 chooses the second input. |
| `/sound/1/on`, `/level`, `/solo` | For inputs 1 to 8 of the sound mixer, by their places there. `/on` is its button: whether it is heard at the speakers, and for a webcam that only listens, whether it listens. The level is where the fader is: 0 is silent, 0.75 is 0 dB, 1 is +10 dB. |
| `/sound/1/gain`, `/low_cut`, `/bass`, `/middle`, `/middle_at`, `/treble`, `/pan`, `/side`, `/even`, `/gate`, `/voice` | The same inputs: −20 to 40 dB; 0 (off) to 400 Hz; three times −15 to 15 dB, and 200 to 6000 Hz for the middle; −100 (left) to 100; `both`, `mixed`, `left`, `right`, `swapped`; 0 to 100 percent; −80 (off) to −20 dB; a switch: the others get softer while somebody speaks |
| `/sound/out/1/on`, `/level`, `/side`, `/late` | For outputs 1 to 4. `/late` is a delay from 0 to 500 ms. |
| `/sound/out/level` | The volume of all outputs together |
| `/sound/1/speaker`, `/mute`, `/picture`, `/sound/out/1/mute`, `/sound/auto` | From the mixer before this one. They still work: `/speaker` and `/mute` say whether an input is heard at the speakers, and `/mute` 0 brings back what was there before `/mute` 1. A webcam that is muted hears nothing. `/picture` lets the show follow several inputs at once, and `/sound/auto` the best one. |

Beside the values there is something to show:

| Hear | What it is |
|---|---|
| `<path>/label`, `<path>/text` | The name of a control, and its value for people, such as `80%` |
| `/show/visual`, `/show/left`, `/studio/line`, `/sound/level`, `/sound/input` | What plays, for how long, what the studio does, and the music |
| `/sound/says`, `/sound/1/name`, `/state`, `/meter`, `/sound/out/1/name`, `/state`, `/meter` | What the show follows in a sentence, the inputs and outputs of the mixer, how they are, and how loud they are, from 0 to 1. The same with `/there` is 1 if there is one. `/sound/1/level/there`, `/on/there` and `/solo/there` say which of its controls do anything now. |
| `/sync/bpm`, `/sync/beat`, `/sync/beat/1` to `/4`, `/sync/now`, `/sync/track` | The beat |
| `/layer/1/name`, `/visual`, `/left`, `/content`, `/coming`, `/place`, `/passed` | A layer and its setlist |
| `/effect/1/name`, `/effect/1/knob/1/name`, `/layer/1/effect/1/name` and so on | The names of effects and of their knobs. The same with `/there` is 1 if there is one. |
| `/zone/1/name`, `/setlist/1/name`, `/mapping/load/1/name`, `/favorite/1/name` | What there is to choose from. The same with `/there` is 1 if this place is taken. |
| `/zone/1/points` | The corners of a zone, for zones 1 to 32: across and down for each, from 0 to 1. Nothing if there is no such zone. |

A program that wants to know whether the studio is there sends `/hello 1` to learn everything, and then `/hello 0` every two seconds. The studio answers with `/studio/alive`, also once a second without a question, or with `/studio/ask` if somebody has to let the device in.

## Ports

| Port | For | When |
|---|---|---|
| UDP 5353 | mDNS, so that others find the studio | Always |
| TCP 9996 | OS2L | Always |
| UDP 20808 | Ableton Link, listening only | Always |
| UDP 50001 | Pro DJ Link, listening only | Always |
| UDP 51337 | StagelinQ | Always. Sends only after it has heard a device. |
| UDP 8000 | OSC | Unless it is switched off |

If a port is taken, only that source stays away. With OSC another port is used, and the controls show it.

## What has been tested, and how

Not every device was there to try. This is what each part has been tested against so far.

| Part | Tested against | Not tested yet |
|---|---|---|
| Audio | 120 made-up rhythms, straight and swung, from 70 to 180 BPM: 102 right, the others at half or twice the tempo | Records with a live drummer. The load on a Raspberry Pi 3. |
| Ableton Link | The test program of Ableton's own library, two at once: within 0.5 ms in the middle and 6.2 ms at worst | Several programs over Wi-Fi |
| mDNS | python-zeroconf. TouchOSC and VirtualDJ for Windows found the studio on the same computer. | Beside avahi on the Raspberry Pi |
| OSC | python-osc, both ways | |
| TouchOSC layouts | TouchOSC 1.5.5 for Windows, on the same computer as the studio: every control of both layouts was moved and compared with what the studio received, except the places of favorites after the sixth. Also what comes back, reconnecting and browsing. And a Raspberry Pi 3 Model B+ over Wi-Fi, with a script in place of the app: 6 layers, 12 zones and 72 favorites, everything answered after a third of a second, most of which is on purpose. The page **Shapes** with its real scripts, but with a few lines of Lua in place of the app. | The app on a tablet or a phone, and several real fingers |
| Pro DJ Link | Made-up packets only | Any player or mixer |
| StagelinQ | Made-up packets only | Any player or controller |
| OS2L | VirtualDJ 2026 for Windows, on the same computer as the studio, at 128 and 200 BPM: tempo, beat up to 17 ms off in the middle, bar, pause, the next track, and finding the studio again after a restart | Between two computers, and other programs |
| MIDI clock | A clock at 124 BPM that TouchOSC made, through a virtual MIDI port and Motion Studio Link for Windows, over the network: tempo within 0.2 BPM, beat 10 ms off in the middle and 27 ms at worst, *Start* and *Stop* | Any MIDI device, and any clock at the Raspberry Pi itself |

If you have one of these, please open an issue and tell whether it works. This prints everything that gives a beat, for a minute, and without `--listen` what hearing the beat costs on that computer:

```bash
sudo systemctl stop motion-studio
python3 scripts/check_sync.py --listen 60
sudo systemctl start motion-studio
```

## Where the descriptions come from

Everything here was written from public descriptions, without code of others.

- Pro DJ Link: [DJ Link Ecosystem Analysis](https://djl-analysis.deepsymmetry.org) by Deep Symmetry
- StagelinQ: [chrisle/StageLinq](https://github.com/chrisle/StageLinq) and [icedream/go-stagelinq](https://github.com/icedream/go-stagelinq)
- OS2L: [os2l.org](http://os2l.org)
- Ableton Link: the [description of its messages](https://github.com/baylesj/tempo-sync) in tempo-sync. The library of Ableton is under the GPL or a license of its own and is not part of the studio.
- OSC: [the specification 1.0](https://opensoundcontrol.stanford.edu/spec-1_0.html)
- mDNS and service discovery: [RFC 6762](https://www.rfc-editor.org/rfc/rfc6762) and [RFC 6763](https://www.rfc-editor.org/rfc/rfc6763)
- TouchOSC files: [touch-osc-utilities-rs](https://github.com/rickprice/touch-osc-utilities-rs), [py2tosc](https://github.com/shakfu/py2tosc), and the [manual](https://hexler.net/touchosc/manual) of the app

The names of products and protocols belong to their owners, who have nothing to do with this project.
