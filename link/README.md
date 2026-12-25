# Motion Studio Link

Sends the sound of a computer to [Motion Studio](../README.md) over the network, so that the visuals move to it. It takes whatever the computer plays, in any program, or one of its audio inputs. The computer goes on playing as before.

The sound travels straight to the Raspberry Pi, uncompressed (44.1 kHz, 16 bit, stereo, about 1.5 Mbit/s), in pieces of 7 milliseconds.

## Install

Get the file for your system from the [latest release](https://github.com/RandyNorthrup/pi-motion-studio/releases/latest).

| System | How |
|---|---|
| **Windows** 10 or later | Start `Motion-Studio-Link-Windows.exe`. Windows does not know the app: choose *More info*, then *Run anyway*. Allow it in the firewall when it asks, for private **and** public networks, because Windows counts a direct cable as public. |
| **macOS** 14.6 or later | Unpack `Motion-Studio-Link-macOS.zip` and open the app. The first time, macOS refuses: allow it in *System Settings*, *Privacy & Security*, *Open Anyway*. Then allow it to record system audio and to find devices in the network. |
| **Linux** | Unpack `Motion-Studio-Link-Linux-x86_64.tar.gz`, or `arm64`, and start `motion-studio-link`. It needs `parec` (package `pulseaudio-utils`) or `pw-record` (`pipewire-bin`), which most desktops have. |

## Use

1. Connect the computer to the Raspberry Pi with a network cable, or bring both into the same network. The hotspot of the studio is fine as well.
2. Start the app and click **Connect**.
3. The first time, choose the computer as audio input in the controls of the studio.

*Beat to send* passes on the MIDI clock of a drum machine, a mixer or a program, so that the studio knows the exact beat. Choose the MIDI input it arrives at. For a program on the same computer, let it send its clock to a virtual cable: the *IAC Driver* of macOS, *loopMIDI* on Windows, or any ALSA port on Linux. On Windows, many MIDI devices can be used by only one program at a time.

The app remembers the studio and connects by itself the next time. *Sound to send* chooses between everything the computer plays and one of its inputs, such as an audio interface.

**It keeps looking for a studio?** The computer and the Raspberry Pi have to be in the same network. Guest networks and some hotels keep devices apart; a cable between the two always works. On Windows, look whether the firewall blocks the app.

**The level does not move?** On Windows and macOS the app follows the usual sound output. A program that has an audio interface for itself, such as a DJ program with ASIO, can bypass that. Then choose an input with that sound, or connect a cable from the mixer to the Raspberry Pi.

## Build

With [Rust](https://rustup.rs) 1.88 or later:

```bash
cargo build --release
```

On Linux this needs the headers of ALSA (`libasound2-dev`) for MIDI. The finished app needs `libasound2`, which every desktop has.

`motion-studio-link --no-window` connects to the first studio it finds and prints what happens. The messages between the app and the studio are explained in [`link.py`](../motion_studio/lightshow/link.py).
