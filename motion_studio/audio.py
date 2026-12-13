"""Procedural sound synthesizer for Pi 2 Motion Studio.
Generates crisp, low-overhead 16-bit PCM sound effects with NumPy at startup
so every game, sport, pet toy, and zen scene has tactile audio feedback over
HDMI or Bluetooth without shipping external audio assets.
"""

import math
import os
import numpy as np
import pygame


class SoundEngine:
    SAMPLE_RATE = 22050

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.available = False
        self.sounds = {}
        self.chimes = []
        self._init_mixer()

    def _init_mixer(self):
        # Try real ALSA/HDMI audio first, fall back silently if unavailable
        for drv in (None, "alsa", "pulseaudio", "pipewire"):
            try:
                if drv is not None:
                    os.environ["SDL_AUDIODRIVER"] = drv
                elif "SDL_AUDIODRIVER" in os.environ and os.environ["SDL_AUDIODRIVER"] == "dummy":
                    del os.environ["SDL_AUDIODRIVER"]
                pygame.mixer.quit()
                pygame.mixer.init(frequency=self.SAMPLE_RATE, size=-16, channels=2, buffer=1024)
                self.available = True
                break
            except Exception:
                continue

        if not self.available:
            return
        self._build_bank()

    def _to_sound(self, mono_float: np.ndarray, vol=0.55):
        clipped = np.clip(mono_float * vol, -1.0, 1.0)
        pcm = (clipped * 32767.0).astype(np.int16)
        stereo = np.column_stack((pcm, pcm))
        return pygame.sndarray.make_sound(stereo)

    def _build_bank(self):
        sr = self.SAMPLE_RATE

        # 1. Soccer kick (punchy low pitch-drop thump)
        t = np.linspace(0, 0.14, int(sr * 0.14), endpoint=False)
        freq = 165.0 * np.exp(-t * 24.0) + 42.0
        phase = 2.0 * math.pi * np.cumsum(freq) / sr
        kick = np.sin(phase) * np.exp(-t * 22.0) + np.random.uniform(-0.15, 0.15, len(t)) * np.exp(-t * 60.0)
        self.sounds["kick"] = self._to_sound(kick, 0.65)

        # 2. Air hockey puck clack (sharp woody/plastic transient)
        t = np.linspace(0, 0.065, int(sr * 0.065), endpoint=False)
        clack = (np.sin(2 * math.pi * 1180 * t) * 0.6 + np.sin(2 * math.pi * 2450 * t) * 0.4) * np.exp(-t * 85.0)
        self.sounds["clack"] = self._to_sound(clack, 0.55)

        # 3. Glass marble clink (bright crystalline ping)
        t = np.linspace(0, 0.12, int(sr * 0.12), endpoint=False)
        clink = (
            np.sin(2 * math.pi * 2850 * t) * 0.55
            + np.sin(2 * math.pi * 4310 * t) * 0.35
            + np.sin(2 * math.pi * 6120 * t) * 0.2
        ) * np.exp(-t * 42.0)
        self.sounds["marble"] = self._to_sound(clink, 0.48)

        # 4. Goal / fanfare chord
        t = np.linspace(0, 0.45, int(sr * 0.45), endpoint=False)
        env = np.minimum(1.0, t * 40.0) * np.exp(-t * 5.0)
        goal = (
            np.sin(2 * math.pi * 523.25 * t)
            + np.sin(2 * math.pi * 659.25 * t)
            + np.sin(2 * math.pi * 783.99 * t)
        ) / 3.0 * env
        self.sounds["goal"] = self._to_sound(goal, 0.55)

        # 5. Fruit slice swoosh + juicy pop
        t = np.linspace(0, 0.16, int(sr * 0.16), endpoint=False)
        noise = np.random.uniform(-1.0, 1.0, len(t))
        swoosh = np.convolve(noise, np.ones(6) / 6.0, mode="same") * np.sin(math.pi * t / 0.16) * 0.5
        f_pop = 420.0 + 950.0 * (t / 0.16)
        pop = np.sin(2 * math.pi * np.cumsum(f_pop) / sr) * np.exp(-t * 25.0) * 0.55
        self.sounds["slice"] = self._to_sound(swoosh + pop, 0.55)

        # 6. Bug splat (wet low squelch)
        t = np.linspace(0, 0.11, int(sr * 0.11), endpoint=False)
        f_sq = 320.0 * np.exp(-t * 30.0) + 75.0
        sq = np.sin(2 * math.pi * np.cumsum(f_sq) / sr) * np.exp(-t * 28.0)
        nz = np.random.uniform(-0.4, 0.4, len(t)) * np.exp(-t * 38.0)
        self.sounds["splat"] = self._to_sound(sq + nz, 0.55)

        # 7. Whack-a-mole cartoon bonk
        t = np.linspace(0, 0.16, int(sr * 0.16), endpoint=False)
        f_bnk = 520.0 * np.exp(-t * 16.0) + 160.0
        bnk = np.sin(2 * math.pi * np.cumsum(f_bnk) / sr) * np.exp(-t * 18.0)
        self.sounds["bonk"] = self._to_sound(bnk, 0.6)

        # 8. Bomb boom
        t = np.linspace(0, 0.35, int(sr * 0.35), endpoint=False)
        boom = (
            np.sin(2 * math.pi * np.cumsum(110.0 * np.exp(-t * 8.0) + 30.0) / sr) * 0.7
            + np.random.uniform(-0.6, 0.6, len(t)) * 0.5
        ) * np.exp(-t * 7.5)
        self.sounds["bomb"] = self._to_sound(boom, 0.65)

        # 9. Water plop (Koi Pond)
        t = np.linspace(0, 0.14, int(sr * 0.14), endpoint=False)
        f_plop = 320.0 + 420.0 * (1.0 - np.exp(-t * 28.0))
        plop = np.sin(2 * math.pi * np.cumsum(f_plop) / sr) * np.exp(-t * 24.0)
        self.sounds["plop"] = self._to_sound(plop, 0.36)

        # 10. Pet mouse squeak / bird chirp (cats & dogs LOVE high-pitched chirps!)
        t = np.linspace(0, 0.13, int(sr * 0.13), endpoint=False)
        f_sqk = 2100.0 + 1300.0 * np.sin(math.pi * t / 0.13)
        sqk = np.sin(2 * math.pi * np.cumsum(f_sqk) / sr) * np.sin(math.pi * t / 0.13)
        self.sounds["squeak"] = self._to_sound(sqk, 0.42)

        # 11. Dog toy boing / squeaky bounce
        t = np.linspace(0, 0.18, int(sr * 0.18), endpoint=False)
        f_bg = 650.0 + 480.0 * np.sin(2 * math.pi * 12.0 * t) * np.exp(-t * 10.0)
        bg = np.sin(2 * math.pi * np.cumsum(f_bg) / sr) * np.exp(-t * 14.0)
        self.sounds["boing"] = self._to_sound(bg, 0.52)

        # 11b. Heavy leather boxing punch thwack
        t = np.linspace(0, 0.14, int(sr * 0.14), endpoint=False)
        p_body = np.sin(2 * math.pi * np.cumsum(140.0 * np.exp(-t * 26.0) + 38.0) / sr) * np.exp(-t * 20.0)
        p_slap = np.random.uniform(-1.0, 1.0, len(t)) * np.exp(-t * 52.0) * 0.65
        self.sounds["punch"] = self._to_sound(p_body + p_slap, 0.7)

        # 11c. Bowling pin clatter / strike crash
        t = np.linspace(0, 0.34, int(sr * 0.34), endpoint=False)
        pins = np.zeros_like(t)
        for delay, hz in ((0.0, 920), (0.03, 1340), (0.07, 780), (0.11, 1520), (0.16, 1080)):
            mask = t >= delay
            tt = t[mask] - delay
            pins[mask] += np.sin(2 * math.pi * hz * tt) * np.exp(-tt * 28.0) * 0.45
        pins += np.random.uniform(-0.35, 0.35, len(t)) * np.exp(-t * 14.0)
        self.sounds["pins"] = self._to_sound(pins, 0.62)

        # 12. Pentatonic soothing zen chimes (C5, D5, E5, G5, A5, C6, D6, E6)
        notes = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50, 1174.66, 1318.51]
        t = np.linspace(0, 0.65, int(sr * 0.65), endpoint=False)
        for hz in notes:
            env = np.minimum(1.0, t * 80.0) * np.exp(-t * 5.2)
            tone = (np.sin(2 * math.pi * hz * t) * 0.72 + np.sin(2 * math.pi * hz * 2.0 * t) * 0.28) * env
            self.chimes.append(self._to_sound(tone, 0.30))

        # 13. Virtual Stage Drum Kit acoustics (Kick, Snare, Hi-Hat, Toms, Crash) + Dog Dig!
        t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
        dk = np.sin(2 * math.pi * np.cumsum(150.0 * np.exp(-t * 28.0) + 46.0) / sr) * np.exp(-t * 14.0)
        self.sounds["drum_kick"] = self._to_sound(dk, 0.78)

        t = np.linspace(0, 0.19, int(sr * 0.19), endpoint=False)
        sn_tone = np.sin(2 * math.pi * 195.0 * t) * np.exp(-t * 26.0) * 0.55
        sn_wire = np.random.uniform(-1.0, 1.0, len(t)) * np.exp(-t * 18.0) * 0.75
        self.sounds["drum_snare"] = self._to_sound(sn_tone + sn_wire, 0.68)

        t = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
        nz = np.random.uniform(-1.0, 1.0, len(t))
        hh = (nz - np.roll(nz, 1)) * 0.5 * np.exp(-t * 58.0)
        self.sounds["drum_hihat"] = self._to_sound(hh, 0.48)

        for key, f0, f1 in (("drum_tom_hi", 290.0, 130.0), ("drum_tom_lo", 185.0, 82.0)):
            t = np.linspace(0, 0.26, int(sr * 0.26), endpoint=False)
            tom = np.sin(2 * math.pi * np.cumsum((f0 - f1) * np.exp(-t * 16.0) + f1) / sr) * np.exp(-t * 11.0)
            self.sounds[key] = self._to_sound(tom, 0.68)

        t = np.linspace(0, 0.58, int(sr * 0.58), endpoint=False)
        nz = np.random.uniform(-1.0, 1.0, len(t))
        shimmer = (nz - np.roll(nz, 1)) * 0.45 + np.sin(2 * math.pi * 4120 * t) * 0.12
        self.sounds["drum_crash"] = self._to_sound(shimmer * np.exp(-t * 5.2), 0.50)

        t = np.linspace(0, 0.11, int(sr * 0.11), endpoint=False)
        dig = np.random.uniform(-0.7, 0.7, len(t)) * np.sin(math.pi * t / 0.11) * np.exp(-t * 14.0)
        self.sounds["dig"] = self._to_sound(dig, 0.52)

        # 14. Rock 'Em Sock 'Em Robots metallic punch clang + iconic spring-pop KO bell!
        t = np.linspace(0, 0.16, int(sr * 0.16), endpoint=False)
        clang = (
            np.sin(2 * math.pi * 680.0 * t) * 0.45
            + np.sin(2 * math.pi * 1490.0 * t) * 0.35
            + np.sin(2 * math.pi * 2380.0 * t) * 0.25
        ) * np.exp(-t * 28.0) + np.sin(2 * math.pi * np.cumsum(160.0 * np.exp(-t * 32.0) + 45.0) / sr) * np.exp(-t * 24.0) * 0.55
        self.sounds["robot_clang"] = self._to_sound(clang, 0.68)

        t = np.linspace(0, 0.65, int(sr * 0.65), endpoint=False)
        spring_hz = 290.0 + 360.0 * np.sin(2 * math.pi * 15.0 * t) * np.exp(-t * 3.8) + 280.0 * t
        spring = np.sin(2 * math.pi * np.cumsum(spring_hz) / sr) * np.exp(-t * 3.5) * 0.55
        bell = (np.sin(2 * math.pi * 1860.0 * t) + 0.5 * np.sin(2 * math.pi * 3720.0 * t)) * np.exp(-t * 6.0) * 0.45
        self.sounds["robot_ko"] = self._to_sound(spring + bell, 0.70)

    def play(self, name: str):
        if not self.enabled or not self.available:
            return
        snd = self.sounds.get(name)
        if snd is not None:
            try:
                snd.play()
            except Exception:
                pass

    def play_chime(self, idx: int):
        if not self.enabled or not self.available or not self.chimes:
            return
        try:
            self.chimes[idx % len(self.chimes)].play()
        except Exception:
            pass
