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
| **OS2L**: VirtualDJ and others | Bring the computer and the Raspberry Pi into the same network. VirtualDJ finds the studio by itself. If it does not, switch on its option `os2l` and set `os2lDirectIp` to the address of the studio with port 9996, such as `192.168.4.1:9996`. | Tempo, beat and bar. |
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

OSC has no passwords, so it is off at first.

1. In the controls, open **System**, **TouchOSC and other OSC**, and choose **Chosen devices**.
2. In [TouchOSC](https://hexler.net/touchosc), open **Connections**, **OSC**, switch on a connection with **UDP**, and enter the **Host** that the controls show, **Send Port** 8000 and **Receive Port** 9000. The app also lists the studio when it browses the network.
3. Download the layout for a tablet or a phone from the same place, open it in TouchOSC and press play.
4. Move anything. The device appears in the controls: tap **Let in**. From then on it is known.

**Everybody** leaves out step 4. Use it only in a network that nobody else is in.

The layout has pages for the show, the layers, the zones, the setlist and the beat. Faders and buttons follow the studio, whoever moves them.

### Addresses

Any program that sends OSC 1.0 over UDP can move the show. Each control of the studio has a path, and its value is the first argument. Patterns such as `/layer/*/on` work.

| Kind | Send | Examples |
|---|---|---|
| Fader | A number in its range, which is 0 to 1 if nothing else is said | `/show/brightness 0.8`, `/hand/zoom -0.5` (−1 to 1), `/sync/tempo 126.0` |
| Switch | 1 or 0, or True or False | `/show/blackout 1` |
| Choice | Its name, or press the address with the name | `/show/sequence loop`, `/show/sequence/loop 1` |
| Button | Anything but 0 | `/show/next 1`, `/sync/tap 1` |

Whoever has sent something gets every change back for the next minutes, on the port it sends from and on port 9000. `/feedback/port 9001` chooses another one. Beside the values there are `<path>/label` with the name of a control, `/sync/bpm`, `/sync/beat`, `/sync/beat/1` to `/sync/beat/4`, `/sync/now` and `/sync/track` for displays.

## Ports

| Port | For | When |
|---|---|---|
| UDP 5353 | mDNS, so that others find the studio | Always |
| TCP 9996 | OS2L | Always |
| UDP 20808 | Ableton Link, listening only | Always |
| UDP 50001 | Pro DJ Link, listening only | Always |
| UDP 51337 | StagelinQ | Always. Sends only after it has heard a device. |
| UDP 8000 | OSC | Only while it is switched on |

If a port is taken, only that source stays away. With OSC another port is used, and the controls show it.

## What has been tested, and how

Not every device was there to try. This is what each part has been tested against so far.

| Part | Tested against | Not tested yet |
|---|---|---|
| Audio | 120 made-up rhythms, straight and swung, from 70 to 180 BPM: 102 right, the others at half or twice the tempo | Records with a live drummer. The load on a Raspberry Pi 3. |
| Ableton Link | The test program of Ableton's own library, two at once: within 0.5 ms in the middle and 6.2 ms at worst | Several programs over Wi-Fi |
| mDNS | python-zeroconf | Beside avahi on the Raspberry Pi |
| OSC | python-osc, both ways | |
| TouchOSC layout | Descriptions of the format, and drawn from the file | The app itself |
| Pro DJ Link | Made-up packets only | Any player or mixer |
| StagelinQ | Made-up packets only | Any player or controller |
| OS2L | Made-up messages only | VirtualDJ |
| MIDI clock | Made-up messages only | Any MIDI device, on the Raspberry Pi and with Motion Studio Link |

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
