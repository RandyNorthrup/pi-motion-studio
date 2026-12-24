#!/usr/bin/env python3
"""Compose the music loops and synthesize the sound effects. Run on a workstation (needs scipy and ffmpeg).

Everything is computed here, so the project owns all of its sound. The Pi only
plays the finished files.
"""

from pathlib import Path
import subprocess
import sys
import tempfile
import wave

import numpy as np
from scipy import signal

RATE = 44100
OUT = Path(__file__).resolve().parent.parent / "motion_studio" / "assets" / "audio"
rng = np.random.default_rng(21)
NAMES = {name: i for i, name in enumerate(("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"))}


# -- building blocks ---------------------------------------------------------------
def hz(note):
    """Frequency of a MIDI number or of a name such as F#4."""
    if isinstance(note, str):
        note = NAMES[note[:-1]] + 12 * (int(note[-1]) + 1)
    return 440 * 2 ** ((note - 69) / 12)


def time(seconds):
    return np.arange(int(seconds * RATE)) / RATE


def noise(seconds):
    return rng.uniform(-1, 1, int(seconds * RATE))


def sweep(start, end, seconds, rate):
    """Sine that glides from one pitch to another."""
    t = time(seconds)
    return np.sin(2 * np.pi * np.cumsum(end + (start - end) * np.exp(-t * rate)) / RATE)


def band(x, low, high):
    if low and high:
        return signal.sosfilt(signal.butter(2, (low, high), "bandpass", fs=RATE, output="sos"), x)
    return signal.sosfilt(signal.butter(2, low or high, "highpass" if low else "lowpass", fs=RATE, output="sos"), x)


def fade(x, attack=0.003, release=0.01):
    a, r = int(attack * RATE), int(release * RATE)
    x = x.copy()
    x[:a] *= np.linspace(0, 1, a)
    x[-r:] *= np.linspace(1, 0, r)
    return x


def marimba(note, seconds=1.1, soft=1.0):
    f, t = hz(note), time(seconds)
    y = np.sin(2 * np.pi * f * t) * np.exp(-t * 4.5) + 0.32 * soft * np.sin(2 * np.pi * f * 3.93 * t) * np.exp(-t * 15) + 0.10 * soft * np.sin(2 * np.pi * f * 9.6 * t) * np.exp(-t * 40)
    return fade(y + 0.05 * band(noise(seconds), 800, 5000) * np.exp(-t * 180), 0.001)


def kalimba(note, seconds=2.2):
    f, t = hz(note), time(seconds)
    y = np.sin(2 * np.pi * f * t + 0.35 * np.sin(2 * np.pi * f * 2 * t) * np.exp(-t * 7)) * np.exp(-t * 2.4)
    return fade(y + 0.13 * np.sin(2 * np.pi * f * 5.4 * t) * np.exp(-t * 22), 0.002)


def bell(note, seconds=2.6):
    f, t = hz(note), time(seconds)
    parts = ((1, 1, 1.7), (2.0, 0.5, 2.4), (2.99, 0.28, 3.6), (4.2, 0.18, 5.5), (5.43, 0.10, 8))
    return fade(sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-t * d) for k, a, d in parts), 0.002) * 0.6


def pluck(note, seconds=1.4, bright=0.5):
    """Karplus-Strong string, as on a ukulele or a harp."""
    f = hz(note)
    period = RATE / f - 0.5  # the averaging below adds half a sample
    n = int(period)
    burst = np.zeros(int(seconds * RATE))
    burst[:n] = band(noise(n / RATE + 0.001), None, 900 + 7000 * bright)[:n]
    part = period - n
    keep = 0.996 ** (440 / f * 0.9)
    # y[k] = x[k] + keep * (mix of the samples one period ago)
    a = np.zeros(n + 3)
    a[0] = 1
    a[n], a[n + 1], a[n + 2] = -keep * 0.5 * (1 - part), -keep * 0.5, -keep * 0.5 * part
    y = signal.lfilter([1], a, burst)
    return fade(y / (np.abs(y).max() + 1e-9), 0.001, 0.05)


def pad(notes, seconds, bright=1100, swell=1.2):
    t, total = time(seconds), 0
    for note in notes:
        for cents in (-7, 0, 8):
            f = hz(note) * 2 ** (cents / 1200)
            phase = rng.uniform(0, 1)
            total = total + signal.sawtooth(2 * np.pi * (f * t + phase + 0.0009 * f * np.sin(2 * np.pi * 0.17 * t + phase * 6)))
    y = band(band(total, None, bright), None, bright * 1.6)
    return fade(y, swell, min(swell, seconds / 3)) / (3 * len(notes) ** 0.7)


def flute(note, seconds):
    f, t = hz(note), time(seconds)
    vibrato = 0.005 * np.sin(2 * np.pi * 5.1 * t) * np.clip(t * 3 - 0.6, 0, 1)
    phase = 2 * np.pi * np.cumsum(f * (1 + vibrato)) / RATE
    y = np.sin(phase) + 0.22 * np.sin(2 * phase) + 0.07 * np.sin(3 * phase) + 0.05 * band(noise(seconds), f, f * 4)[:len(t)]
    return fade(y, 0.05, 0.09)


def bass(note, seconds):
    f, t = hz(note), time(seconds)
    return fade(np.tanh(1.6 * (np.sin(2 * np.pi * f * t) + 0.28 * np.sin(4 * np.pi * f * t))) * np.exp(-t * 2.2), 0.004, 0.04)


def brass(note, seconds):
    t = time(seconds)
    y = sum(signal.sawtooth(2 * np.pi * hz(note) * 2 ** (c / 1200) * t) for c in (-6, 5))
    return fade(band(y, None, 2600) * np.exp(-t * 3.4), 0.012, 0.05) * 0.5


def kick(power=1.0):
    return fade(sweep(165, 46, 0.26, 32) * np.exp(-time(0.26) * 14) * power + 0.2 * band(noise(0.26), 1500, 6000) * np.exp(-time(0.26) * 200), 0.001)


def snare():
    t = time(0.22)
    return fade(0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28) + 0.8 * band(noise(0.22), 1200, 9000) * np.exp(-t * 19), 0.001)


def clap():
    t = time(0.24)
    env = sum(np.exp(-np.clip(t - d, 0, None) * 90) * (t >= d) for d in (0, 0.011, 0.023)) * 0.5 + np.exp(-t * 20) * 0.6
    return fade(band(noise(0.24), 900, 5200) * env, 0.001)


def hat(seconds=0.06):
    return fade(band(noise(seconds), 7000, None) * np.exp(-time(seconds) * (3 / seconds)), 0.001)


def shaker(seconds=0.09):
    return band(noise(seconds), 4500, 11000) * np.sin(np.pi * time(seconds) / seconds) ** 2


def conga(f=210, seconds=0.32):
    return fade(sweep(f * 1.35, f, seconds, 55) * np.exp(-time(seconds) * 13) + 0.18 * band(noise(seconds), 700, 3800) * np.exp(-time(seconds) * 90), 0.001)


class Song:
    """A stereo loop. What rings past its end is folded back onto the start."""

    def __init__(self, bpm, bars, room=0.25, length=1.8):
        self.beat = 60 / bpm
        self.size = int(round(bars * 4 * self.beat * RATE))
        self.dry, self.wet = np.zeros((2, self.size * 2 + RATE * 8)), np.zeros((2, self.size * 2 + RATE * 8))
        self.room, self.length = room, length

    def add(self, beat, sound, volume=1.0, pan=0.0, send=1.0):
        at = int(beat * self.beat * RATE)
        for channel, gain in enumerate((np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4))):
            self.dry[channel, at:at + len(sound)] += sound * volume * gain
            self.wet[channel, at:at + len(sound)] += sound * volume * gain * send

    def render(self, level=0.7):
        t = time(self.length)
        out = []
        for channel in (0, 1):
            tail = band(noise(self.length), 250, 6500) * np.exp(-t * 5.2 / self.length)
            tail /= np.sqrt((tail ** 2).sum())
            y = self.dry[channel] + self.room * signal.fftconvolve(self.wet[channel], tail)[:self.dry.shape[1]]
            loop = y[:self.size].copy()
            rest = y[self.size:]
            for start in range(0, len(rest), self.size):
                part = rest[start:start + self.size]
                loop[:len(part)] += part
            out.append(loop)
        y = np.array(out)
        y = np.tanh(y / np.percentile(np.abs(y), 99.7) * 0.9)
        return y / np.abs(y).max() * level


# -- music ----------------------------------------------------------------------------
def music_play():
    """Sunny ukulele and marimba for rounds."""
    s = Song(116, 16, 0.16, 1.1)
    chords = (("C4", "E4", "G4", "C5"), ("G3", "D4", "G4", "B4"), ("A3", "E4", "A4", "C5"), ("F3", "C4", "F4", "A4"))
    roots = ("C2", "G2", "A2", "F2")
    tune = ("E5:0 G5:1 E5:1.5 C5:2.5 D5:3", "D5:0 B4:1 D5:1.5 G5:2.5", "C5:0 E5:1 A5:1.5 G5:2.5 E5:3", "F5:0 E5:.5 D5:1 C5:1.5 A4:2.5",
            "G5:0 E5:.5 G5:1 C6:1.5 G5:2.5 E5:3", "D5:0 G5:1 F#5:1.5 G5:2 B5:3", "A5:0 G5:.5 E5:1 C5:1.5 E5:2.5", "F5:0 A5:1 G5:1.5 F5:2 D5:2.5 E5:3 D5:3.5")
    for bar in range(16):
        chord, b = chords[bar % 4], bar * 4
        for beat, strong in ((0, 1), (1, 0.6), (1.5, 0.8), (2.5, 0.8), (3, 0.6), (3.5, 0.5)):
            for k, note in enumerate(chord):
                s.add(b + beat + k * 0.018, pluck(note, 0.7, 0.45), 0.20 * strong, -0.35 + 0.08 * k)
        for beat in (0, 1.5, 2, 3.5):
            s.add(b + beat, bass(roots[bar % 4], 0.5), 0.42)
        for beat in range(4):
            s.add(b + beat, kick(), 0.42 * (beat % 2 == 0), send=0.2)
            s.add(b + beat, clap(), 0.20 * (beat % 2 == 1), 0.1)
            for q in range(4):
                s.add(b + beat + q / 4, shaker(), 0.07 + 0.05 * (q == 2), 0.45)
        if bar >= 4:
            for item in tune[bar % 8].split():
                note, at = item.split(":")
                s.add(b + float(at), marimba(note), 0.42, 0.22)
                if bar >= 12:
                    s.add(b + float(at), bell(hz_up(note), 1.2), 0.10, -0.2)
    return s.render()


def hz_up(note):
    return NAMES[note[:-1]] + 12 * (int(note[-1]) + 2)


def music_calm():
    """Slow kalimba over warm pads."""
    s = Song(68, 16, 0.5, 3.6)
    chords = (("C3", "G3", "B3", "E4"), ("A2", "G3", "C4", "E4"), ("F2", "A3", "C4", "E4"), ("G2", "B3", "D4", "A4"))
    scale = ("C5", "D5", "E5", "G5", "A5", "C6", "D6", "E6")
    walk = 3
    for bar in range(16):
        chord, b = chords[bar // 1 % 4], bar * 4
        s.add(b, pad(chord, 4 * s.beat + 1.4), 0.34, 0.0)
        s.add(b, bass(chord[0], 2.2), 0.26)
        for k, note in enumerate((chord[1], chord[2], chord[3], chord[2])):
            s.add(b + k + 0.02, pluck(note, 2.0, 0.2), 0.17, -0.4 + 0.2 * k)
        for beat in np.arange(0, 4, 0.5):
            if rng.random() < (0.62 if beat % 1 == 0 else 0.34):
                walk = int(np.clip(walk + rng.integers(-2, 3), 0, 7))
                s.add(b + beat, kalimba(scale[walk]), 0.24 * rng.uniform(0.6, 1), rng.uniform(-0.5, 0.5))
    return s.render(0.62)


def music_water():
    """Harp ripples and drops."""
    s = Song(63, 16, 0.55, 4.0)
    chords = (("D3", "A3", "C#4", "F#4", "A4", "D5"), ("B2", "A3", "D4", "F#4", "A4", "C#5"), ("G2", "B3", "D4", "F#4", "A4", "B4"), ("A2", "B3", "C#4", "E4", "A4", "C#5"))
    for bar in range(16):
        chord, b = chords[bar % 4], bar * 4
        s.add(b, pad(chord[:4], 4 * s.beat + 1.8, 800), 0.30)
        up = [*chord, *reversed(chord[1:-1])]
        for k in range(16):
            note = up[k % len(up)] if bar % 2 == 0 else up[-(k % len(up)) - 1]
            s.add(b + k / 4 + rng.uniform(0, 0.02), pluck(note, 2.2, 0.32), 0.13 + 0.05 * (k % 4 == 0), -0.6 + 1.2 * k / 16)
        for _ in range(3):
            f = rng.uniform(500, 1300)
            t = time(0.12)
            drop = np.sin(2 * np.pi * np.cumsum(f * (1 + 6 * t)) / RATE) * np.exp(-t * 34)
            s.add(b + rng.uniform(0, 4), fade(drop), 0.10, rng.uniform(-0.8, 0.8))
        if bar % 4 == 3:
            s.add(b + 2, bell("A5", 3), 0.12, 0.4)
    t = np.arange(s.size) / RATE
    waves = band(rng.normal(0, 1, s.size), 200, 1400) * (0.5 + 0.5 * np.sin(2 * np.pi * t * 4 / t[-1])) ** 2
    s.add(0, waves, 0.035, send=0)
    return s.render(0.6)


def music_space():
    """Wide slow chords with distant bells."""
    s = Song(56, 16, 0.75, 5.5)
    chords = (("A2", "E3", "B3", "C4", "E4"), ("F2", "C3", "A3", "E4", "G4"), ("C3", "G3", "D4", "E4", "B4"), ("G2", "D3", "A3", "B3", "D4"))
    bells = ("E5", "G5", "A5", "B5", "D6", "E6")
    for bar in range(16):
        chord, b = chords[bar // 2 % 4], bar * 4
        if bar % 2 == 0:
            s.add(b, pad(chord, 8 * s.beat + 3, 950, 2.6), 0.42)
            t = time(8 * s.beat)
            s.add(b, fade(np.sin(2 * np.pi * hz(chord[0]) * t), 1.5, 2), 0.24)
        for beat in (0.5, 1.75, 3):
            if rng.random() < 0.6:
                s.add(b + beat, bell(bells[rng.integers(6)], 3.6), 0.13, rng.uniform(-0.7, 0.7), 1.6)
        for k in range(8):
            s.add(b + k / 2, kalimba(chord[1 + k * 3 % 4], 1.4), 0.07, 0.6 * (-1) ** k, 1.5)
    return s.render(0.6)


def music_sport():
    """Drums, bass and brass for matches."""
    s = Song(124, 16, 0.12, 0.9)
    chords = (("A3", "C4", "E4"), ("F3", "A3", "C4"), ("C4", "E4", "G4"), ("G3", "B3", "D4"))
    roots = ("A1", "F1", "C2", "G1")
    riff = ("A4:0 C5:.75 E5:1.5 D5:2 C5:2.5", "A4:0 C5:.75 F5:1.5 E5:2 C5:2.5", "G4:0 C5:.75 E5:1.5 G5:2 E5:2.5", "D5:0 B4:.75 D5:1.5 G5:2 D5:3")
    for bar in range(16):
        chord, b, i = chords[bar % 4], bar * 4, bar % 4
        for beat in range(4):
            s.add(b + beat, kick(), 0.6, send=0.1)
            if beat % 2:
                s.add(b + beat, snare(), 0.32)
                s.add(b + beat, clap(), 0.18)
            s.add(b + beat + 0.5, hat(0.12), 0.18, 0.3)
            s.add(b + beat + 0.25, hat(), 0.08, 0.3)
            s.add(b + beat + 0.75, hat(), 0.08, 0.3)
            for q in (0, 0.5, 0.75):
                s.add(b + beat + q, bass(roots[i], 0.26), 0.36)
        if bar % 8 >= 2:
            for beat in (0, 1.5, 3):
                for note in chord:
                    s.add(b + beat, brass(note, 0.34), 0.20, -0.25)
        if bar >= 4:
            for item in riff[i].split():
                note, at = item.split(":")
                s.add(b + float(at), pluck(note, 0.6, 0.9), 0.26, 0.35)
        if bar % 4 == 3:
            for q in range(4):
                s.add(b + 3 + q / 4, conga(260 - q * 30), 0.3, -0.3)
    return s.render(0.62)


def music_world():
    """Travelling music: hand drums, marimba and a flute."""
    s = Song(100, 16, 0.24, 1.7)
    chords = (("G3", "B3", "D4", "G4"), ("D3", "A3", "D4", "F#4"), ("E3", "B3", "E4", "G4"), ("C3", "G3", "C4", "E4"))
    roots = ("G2", "D2", "E2", "C2")
    tune = ("B4:0:1.5 D5:1.5:1 E5:2.5:1.5", "D5:0:1.5 A4:1.5:2.2", "B4:0:.5 D5:.5:.5 G5:1:1.5 F#5:2.5:.5 E5:3:1", "D5:0:1 E5:1:.5 D5:1.5:.5 B4:2:1.8",
            "G5:0:1.5 F#5:1.5:.5 E5:2:1 D5:3:1", "A5:0:1.5 F#5:1.5:2", "G5:0:.5 E5:.5:.5 D5:1:1 B4:2:1 D5:3:1", "E5:0:1 D5:1:.5 B4:1.5:.5 A4:2:.5 G4:2.5:1.4")
    for bar in range(16):
        chord, b, i = chords[bar % 4], bar * 4, bar % 4
        for k, at in enumerate((0, 0.5, 0.75, 1.5, 2, 2.5, 2.75, 3.5)):
            s.add(b + at, marimba(chord[(k * 2 + bar) % 4], 0.8, 0.6), 0.24, 0.3)
        for at, f, v in ((0, 170, 0.5), (0.75, 240, 0.3), (1.5, 240, 0.36), (2, 170, 0.42), (2.5, 300, 0.26), (3, 240, 0.34), (3.5, 300, 0.3), (3.75, 300, 0.2)):
            s.add(b + at, conga(f), v, -0.35)
        for q in range(8):
            s.add(b + q / 2, shaker(), 0.10 if q % 2 else 0.06, 0.5)
        s.add(b, bass(roots[i], 0.9), 0.4)
        s.add(b + 2.5, bass(roots[i], 0.5), 0.3)
        if bar % 8 >= 0 and bar >= 4:
            for item in tune[bar % 8].split():
                note, at, long = item.split(":")
                s.add(b + float(at), flute(note, float(long) * s.beat), 0.26, -0.1, 1.5)
    return s.render()


# -- effects --------------------------------------------------------------------------
def mix(*parts):
    """Overlay (delay, sound, volume) parts."""
    out = np.zeros(max(int(d * RATE) + len(x) for d, x, _ in parts))
    for delay, x, volume in parts:
        at = int(delay * RATE)
        out[at:at + len(x)] += x * volume
    return out


def decay(x, rate):
    return x * np.exp(-np.arange(len(x)) / RATE * rate)


def effects():
    def melody(notes, step, voice=bell, long=1.2):
        return mix(*((i * step, voice(n, long), 0.6) for i, n in enumerate(notes)))

    yield "win", mix((0, melody(("C5", "E5", "G5", "C6"), 0.11), 1), (0.44, melody(("E6", "G6"), 0.09), 0.6), (0.44, brass("C4", 0.7), 0.5), (0.44, brass("G4", 0.7), 0.5))
    yield "goal", mix((0, brass("G4", 0.22), 0.7), (0.16, brass("G4", 0.18), 0.7), (0.3, brass("C5", 0.8), 0.9), (0.3, brass("E5", 0.8), 0.7), (0.3, decay(band(noise(1.4), 500, 3000), 2.4), 0.5))
    yield "go", mix((0, brass("C5", 0.5), 0.8), (0, brass("G5", 0.5), 0.7), (0, bell("C6", 1), 0.5))
    yield "tick", mix((0, marimba("G5", 0.3), 1))
    yield "whoosh", fade(band(noise(0.42), 300, 2600) * np.sin(np.pi * time(0.42) / 0.42) ** 2, 0.02, 0.1)
    yield "swing", fade(band(noise(0.16), 500, 3600) * np.sin(np.pi * time(0.16) / 0.16) ** 2)
    yield "wipe", fade(band(noise(0.3), 1800, 6000) * np.sin(np.pi * time(0.3) / 0.3) * (1 + 0.6 * np.sin(2 * np.pi * 46 * time(0.3))))
    yield "pop", mix((0, decay(sweep(900, 180, 0.13, 40), 26), 1), (0, decay(band(noise(0.08), 1200, 8000), 70), 0.9))
    yield "clack", decay(np.sin(2 * np.pi * 1150 * time(0.09)) * 0.6 + np.sin(2 * np.pi * 2380 * time(0.09)) * 0.4 + 0.3 * band(noise(0.09), 2000, 7000), 62)
    yield "kick", mix((0, decay(sweep(210, 58, 0.2, 30), 18), 1), (0, decay(band(noise(0.06), 400, 3000), 80), 0.5))
    yield "bonk", mix((0, decay(sweep(620, 170, 0.24, 18), 15), 1), (0, decay(np.sin(2 * np.pi * 1240 * time(0.1)), 50), 0.3))
    yield "boing", decay(np.sin(2 * np.pi * np.cumsum(260 + 520 * time(0.42) + 90 * np.sin(2 * np.pi * 17 * time(0.42)) * np.exp(-time(0.42) * 6)) / RATE), 9)
    yield "squeak", mix(*((d, fade(np.sin(2 * np.pi * np.cumsum(1900 + 900 * np.sin(np.pi * time(0.1) / 0.1)) / RATE) * np.sin(np.pi * time(0.1) / 0.1), 0.004), 0.7) for d in (0, 0.13)))
    quack = np.tanh(3 * signal.sawtooth(2 * np.pi * np.cumsum(430 - 700 * time(0.17)) / RATE))
    yield "duck", mix(*((d, fade(band(quack, 700, 2400), 0.01, 0.05), 0.8) for d in (0, 0.22)))
    t = time(0.62)
    voice = signal.sawtooth(2 * np.pi * np.cumsum(330 - 60 * t + 26 * np.sin(2 * np.pi * 9 * t)) / RATE)
    yield "sheep", fade(band(voice, 500, 1500) + 0.7 * band(voice, 1700, 2700), 0.05, 0.16)
    t = time(0.95)
    call = 330 + 420 * np.clip(t / 0.22, 0, 1) - 190 * np.clip((t - 0.5) / 0.45, 0, 1) + 14 * np.sin(2 * np.pi * 27 * t)
    voice = np.tanh(2.2 * signal.sawtooth(2 * np.pi * np.cumsum(call) / RATE))
    yield "trumpet", fade(band(voice, 500, 3400) + 0.12 * band(noise(0.95), 1200, 5000), 0.05, 0.22)
    t = time(1.1)
    voice = signal.sawtooth(2 * np.pi * np.cumsum(98 + 42 * np.sin(np.pi * t / 1.1)) / RATE) * (0.7 + 0.3 * np.sin(2 * np.pi * 31 * t))
    yield "roar", fade((band(voice, 90, 900) + 0.5 * band(noise(1.1), 150, 1100)) * np.sin(np.pi * t / 1.1) ** 0.7, 0.08, 0.3)
    yield "gallop", mix(*((d, decay(sweep(240, 82, 0.1, 40), 40), v) for d, v in ((0, 0.8), (0.09, 0.6), (0.17, 1), (0.42, 0.7), (0.51, 0.5), (0.59, 0.8), (0.84, 0.5), (0.93, 0.35), (1.01, 0.5))))
    yield "munch", mix(*((d, decay(band(noise(0.09), 900, 4200), 44), 0.9) for d in (0, 0.13, 0.26)))
    yield "bomb", mix((0, decay(sweep(130, 32, 0.9, 7), 4.5), 1), (0, decay(band(noise(0.9), 60, 1800), 6), 0.9))
    yield "sizzle", fade(band(noise(0.5), 3500, 11000) * (0.6 + 0.4 * rng.random(int(0.5 * RATE)).cumsum() % 1) * np.exp(-time(0.5) * 5), 0.01, 0.1)
    yield "slice", mix((0, fade(band(noise(0.12), 2500, 9000) * np.sin(np.pi * time(0.12) / 0.12)), 0.8), (0.05, decay(sweep(300, 90, 0.16, 26), 20), 0.8), (0.05, decay(band(noise(0.12), 500, 2500), 34), 0.6))
    t = time(0.2)
    yield "plop", fade(np.sin(2 * np.pi * np.cumsum(260 + 720 * t / 0.2 * np.exp(-t * 3)) / RATE) * np.exp(-t * 18), 0.004)
    yield "bubble", mix(*((d, fade(np.sin(2 * np.pi * np.cumsum(f * (1 + 5 * time(0.07))) / RATE) * np.exp(-time(0.07) * 40), 0.003), 0.7) for d, f in ((0, 480), (0.07, 640), (0.12, 560))))
    crack = sum(np.roll(decay(band(noise(0.3), 1800, 9000), 120), int(d * RATE)) * v for d, v in ((0, 1), (0.02, 0.7), (0.05, 0.9), (0.09, 0.5), (0.15, 0.35)))
    yield "crack", mix((0, fade(crack), 1), (0, decay(sweep(500, 140, 0.2, 40), 30), 0.5))
    yield "bumper", mix((0, bell("E6", 0.5), 0.9), (0, decay(sweep(900, 300, 0.1, 40), 40), 0.7))
    yield "flip", mix((0, decay(band(noise(0.06), 500, 3500), 80), 0.9), (0, decay(sweep(240, 110, 0.08, 40), 46), 0.8))
    yield "roll", fade(band(noise(1.3), 70, 420) * (0.75 + 0.25 * np.sin(2 * np.pi * 11 * time(1.3))) * np.linspace(1, 0.5, len(time(1.3))), 0.05, 0.3)
    yield "pins", mix(*((d, decay(np.sin(2 * np.pi * f * time(0.16)) + 0.5 * band(noise(0.16), 1500, 6000), 32), 0.55)
                       for d, f in ((0, 900), (0.02, 1320), (0.05, 760), (0.08, 1500), (0.13, 1080), (0.19, 840), (0.27, 1240))))
    yield "punch", mix((0, decay(sweep(190, 48, 0.2, 30), 17), 1), (0, decay(band(noise(0.1), 700, 4500), 52), 0.9), (0, decay(np.sin(2 * np.pi * 710 * time(0.2)), 24), 0.25))
    t = time(1.1)
    yield "ko", mix((0, decay(np.sin(2 * np.pi * np.cumsum(300 + 380 * np.sin(2 * np.pi * 13 * t) * np.exp(-t * 3) + 260 * t) / RATE), 3.4), 0.6), (0, bell("A5", 1.1), 0.7), (0.22, bell("A5", 0.9), 0.7))
    t = time(0.5)
    yield "whistle", fade(np.sin(2 * np.pi * (2350 * t + 6 * np.sin(2 * np.pi * 30 * t))) * (0.75 + 0.25 * np.sin(2 * np.pi * 30 * t)), 0.01, 0.08)
    yield "drum_kick", mix((0, decay(sweep(170, 44, 0.42, 26), 9), 1), (0, decay(band(noise(0.05), 1500, 6000), 120), 0.3))
    yield "drum_snare", mix((0, decay(np.sin(2 * np.pi * 188 * time(0.26)), 22), 0.6), (0, decay(band(noise(0.3), 1100, 10000), 15), 0.9))
    metal = sum(signal.square(2 * np.pi * f * time(1.6)) for f in (3170, 4210, 5270, 6330, 7450, 8110)) / 6
    yield "drum_hihat", decay(band(metal[:int(0.14 * RATE)] + noise(0.14), 7000, None), 34)
    yield "drum_crash", fade(decay(band(metal * 0.5 + noise(1.6), 3200, None), 3.1), 0.002, 0.3)
    for name, f in (("drum_tom_hi", 178), ("drum_tom_lo", 122), ("drum_floor", 84)):
        yield name, mix((0, decay(sweep(f * 1.8, f, 0.5, 20), 7.5), 1), (0, decay(band(noise(0.05), 500, 4000), 90), 0.35))
    yield "bongo", mix((0, conga(330, 0.3), 0.9), (0.09, conga(420, 0.3), 0.7))
    yield "tambourine", mix(*((d, decay(band(noise(0.25), 5500, 14000), 15), v) for d, v in ((0, 1), (0.05, 0.5), (0.1, 0.35))))
    for i, note in enumerate(("C5", "D5", "E5", "G5", "A5", "C6", "D6", "E6")):
        yield f"chime_{i}", mix((0, kalimba(note, 1.5), 0.8), (0, bell(note, 1.5), 0.35))
    for i, note in enumerate(("C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5", "D5", "E5")):
        t, f = time(2.0), hz(note)
        tone = sum(np.sin(2 * np.pi * f * k * np.sqrt(1 + 0.0004 * k * k) * t) * np.exp(-t * (1.6 + 0.8 * k)) / k ** 1.25 for k in range(1, 9))
        yield f"note_{i}", fade(tone + 0.06 * decay(band(noise(2.0), 300, 3000), 60), 0.002, 0.2)


def save(name, y, quality):
    y = np.atleast_2d(y)
    with tempfile.TemporaryDirectory() as folder:
        raw = Path(folder) / "sound.wav"
        with wave.open(str(raw), "wb") as f:
            f.setnchannels(len(y))
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes((np.clip(y.T, -1, 1) * 32767).astype("<i2").tobytes())
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-c:a", "libvorbis", "-q:a", str(quality), str(OUT / f"{name}.ogg")], check=True)


def main(only):
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("play", "calm", "water", "space", "sport", "world"):
        if not only or f"music_{name}" in only:
            save(f"music_{name}", globals()[f"music_{name}"](), 3)
    for name, y in effects():
        if not only or name in only:
            save(name, y / np.abs(y).max() * 0.8, 4)
    print(sum(f.stat().st_size for f in OUT.glob("*.ogg")) // 1024, "KB")


if __name__ == "__main__":
    main(set(sys.argv[1:]))
